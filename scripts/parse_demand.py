#!/usr/bin/env python3
"""解析云资源需求表 xlsx → 标准资源 JSON（供 build_quote.py / gen_provision.py 使用）。

自动识别表头行与列（环境/用途/CPU/内存/系统盘/数据盘/节点数/备注），
映射 vCPU/内存 → SA5 InstanceType，磁盘中文标签 → DiskType 枚举，
支持多数据盘列与备注覆盖。输出 JSON 与 cloud-quote-master 的 build_quote config 兼容。

用法：
  python3 parse_demand.py --input 需求表.xlsx --output 资源清单.json \
    --platform tencent --region ap-guangzhou --zone ap-guangzhou-6 \
    --image img-6n21msk1 --discount 1
"""
import argparse
import json
import re
import sys
import math, os, tempfile
import openpyxl

DISK_MAP = {
    "高性能云硬盘": "CLOUD_PREMIUM",
    "高性能": "CLOUD_PREMIUM",
    "通用型ssd": "CLOUD_BSSD",
    "通用ssd": "CLOUD_BSSD",
    "增强型ssd": "CLOUD_HSSD",
    "增强ssd": "CLOUD_HSSD",
    "ssd": "CLOUD_SSD",
}
INSTANCE_MAP = {
    (4, 8): "SA5.LARGE8",
    (8, 16): "SA5.2XLARGE16",
    (16, 32): "SA5.4XLARGE32",
    (32, 64): "SA5.8XLARGE64",
}


def find_header_row(ws, max_scan=30):
    """扫描前若干行，找表头（含 >=4 个关键词）。"""
    keys = ["环境", "用途", "节点角色", "cpu", "核", "内存", "系统盘", "数据盘", "节点数", "数量"]
    best, best_row = 0, None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=max_scan, values_only=True), 1):
        if all(c is None for c in row):
            continue
        text = " ".join(str(c) for c in row if c is not None).lower()
        score = sum(1 for k in keys if k in text)
        if score > best:
            best, best_row = score, i
    if best_row is None:
        sys.exit("未找到表头行，请检查需求表格式")
    return best_row


def detect_columns(header):
    h = [str(c).strip() if c is not None else "" for c in header]
    low = [x.lower() for x in h]
    col = {}
    for i, name in enumerate(low):
        if "环境" in name and "环境" not in col:
            col["env"] = i
        if ("用途" in name or "节点角色" in name) and "purpose" not in col:
            col["purpose"] = i
        if ("cpu" in name or "核" in name) and "vcpu" not in col:
            col["vcpu"] = i
        if "内存" in name and "mem" not in col:
            col["mem"] = i
        if "系统盘" in name and "system" not in col:
            col["system"] = i
        if "节点数" in name or "数量" in name:
            col.setdefault("count", i)
        if "备注" in name and "note" not in col:
            col["note"] = i
    # 多数据盘列
    col["data"] = [i for i, name in enumerate(low) if "数据盘" in name and "系统盘" not in name]
    return col


def parse_disk(cell):
    """'200G 高性能' / '4700G SSD' / '无' → (DiskType, size) or None。"""
    if cell is None:
        return None
    s = str(cell).strip()
    if s in ("", "无", "0", "—", "-"):
        return None
    m = re.search(r"(\d+)\s*G", s, re.IGNORECASE)
    if not m:
        return None
    size = int(m.group(1))
    low = s.lower()
    dtype = "CLOUD_PREMIUM"  # 默认高性能
    for kw, dt in DISK_MAP.items():
        if kw in low:
            dtype = dt
            break
    return {"type": dtype, "size": size}


def map_instance(vcpu, mem, accepted=None):
    if (vcpu, mem) in INSTANCE_MAP:
        return INSTANCE_MAP[(vcpu, mem)], mem, ""
    target = (accepted or {}).get((vcpu, mem))
    if target not in INSTANCE_MAP:
        raise ValueError(f'非标准规格{vcpu}C{mem}G；须确认替代规格并传--accept-spec 原CPU,原内存=目标CPU,目标内存')
    return INSTANCE_MAP[target], target[1], f'已明确确认{vcpu}C{mem}G替代为{target[0]}C{target[1]}G'


def note_override(note, data_disks):
    """备注 '数据盘N 要求SSD' 覆盖对应盘类型。"""
    if not note or not data_disks:
        return
    for m in re.finditer(r"数据盘\s*(\d+)\s*[要求用为是]+\s*([\u4e00-\u9fa5a-z]+)", str(note)):
        idx = int(m.group(1)) - 1
        kw = m.group(2).lower()
        dt = None
        for k, v in DISK_MAP.items():
            if k in kw:
                dt = v
                break
        if dt and 0 <= idx < len(data_disks):
            data_disks[idx]["type"] = dt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--platform", default="tencent")
    ap.add_argument("--region", required=True)
    ap.add_argument("--zone", required=True)
    ap.add_argument("--image", required=True)
    ap.add_argument("--image-name", default="", help="镜像名（用户提供），写入配置表")
    ap.add_argument("--billing", default="包年包月", help="计费模式(如 包年包月一个月自动续费)")
    ap.add_argument("--project", default="", help="所属项目(写入配置表)")
    ap.add_argument("--zone-name", default="", help="可用区中文(如 广州六区)，缺省按 region/zone 推导")
    ap.add_argument("--discount", type=float, default=1)
    ap.add_argument("--accept-spec", action="append", default=[], help="本次已确认替代，格式16,64=16,32；可重复")
    args = ap.parse_args()

    if not args.zone.startswith(args.region + '-') or not args.image.strip(): raise ValueError('地域/区/镜像无效')
    if not math.isfinite(args.discount) or not 0 <= args.discount <= 1: raise ValueError('折扣须为0至1有限数值')
    accepted = {}
    for raw in args.accept_spec:
        match = re.fullmatch(r'(\d+),(\d+)=(\d+),(\d+)', raw.strip())
        if not match: raise ValueError('accept-spec格式须为16,64=16,32')
        a,b,c,d = map(int,match.groups()); source=(a,b);target=(c,d)
        if source in accepted or min(a,b,c,d)<=0 or target not in INSTANCE_MAP: raise ValueError('替代重复或目标规格不在明确映射表')
        accepted[source]=target
    wb = openpyxl.load_workbook(args.input, data_only=True)
    ws = wb.active
    hdr_row = find_header_row(ws)
    header = [c.value for c in ws[hdr_row]]
    col = detect_columns(header)
    if "vcpu" not in col or "mem" not in col:
        sys.exit("需求表缺少 CPU/内存 列，无法映射规格")

    items, t_vcpu, t_mem, t_nodes = [], 0, 0, 0
    requested_cpu, requested_mem = 0, 0
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        if all(c is None for c in row):
            continue
        def g(k):
            i = col.get(k)
            return row[i] if i is not None and i < len(row) else None
        vcpu = g("vcpu")
        mem = g("mem")
        def positive_int(value, field):
            if isinstance(value,bool): raise ValueError(f'{field}不得为布尔值')
            try: n=float(value)
            except (ValueError,TypeError): raise ValueError(f'{field}须为正整数')
            if not math.isfinite(n) or n<=0 or not n.is_integer(): raise ValueError(f'{field}须为正整数')
            return int(n)
        vcpu,mem = positive_int(vcpu,'CPU'),positive_int(mem,'内存')
        itype, mapped_mem, approx = map_instance(vcpu, mem, accepted)
        mapped_cpu = next(c for (c,m),name in INSTANCE_MAP.items() if name==itype)
        sys_d = parse_disk(g("system")) or {"type": "CLOUD_PREMIUM", "size": 100}
        data_disks = []
        for di in col.get("data", []):
            d = parse_disk(row[di] if di < len(row) else None)
            if d:
                data_disks.append(d)
        note = g("note")
        if note:
            note_override(note, data_disks)
        count = positive_int(g("count") if g("count") is not None else 1, "数量")
        notes = []
        if approx:
            notes.append(approx)
        if note:
            notes.append(str(note))
        items.append({
            "env": g("env") or "",
            "purpose": g("purpose") or "",
            "vcpu": mapped_cpu, "mem": mapped_mem,
            "requested_vcpu":vcpu, "requested_mem":mem,
            "mapping_confirmed":bool(approx),
            "instance_family": "SA5",
            "instance_type": itype,
            "system_disk": sys_d,
            "data_disks": data_disks,
            "bandwidth_mbps": 0,
            "public_ip": False,
            "count": count,
            "note": "; ".join(notes),
        })
        t_vcpu += mapped_cpu * count
        requested_cpu += vcpu * count; requested_mem += mem * count
        t_mem += mapped_mem * count
        t_nodes += count

    out = {
        "platform": args.platform,
        "region": args.region,
        "zone": args.zone,
        "image_id": args.image,
        "image_name": args.image_name,
        "billing_mode": args.billing,
        "project": args.project,
        "zone_name": args.zone_name,
        "discount": args.discount,
        "items": items,
        "totals": {"vcpu": t_vcpu, "mem": t_mem, "nodes": t_nodes},
        "requested_totals":{"vcpu":requested_cpu,"mem":requested_mem,"nodes":t_nodes},
    }
    wb.close()
    if not items: raise ValueError('未解析到有效需求，保留旧输出')
    target = os.path.abspath(args.output)
    fd,tmp=tempfile.mkstemp(prefix='.demand-',dir=os.path.dirname(target))
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(out,f,ensure_ascii=False,indent=2)
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(f"已解析 {len(items)} 类节点 → {args.output}")
    print(f"  合计: {t_nodes} 台, {t_vcpu}C / {t_mem}G")


if __name__ == "__main__":
    try: main()
    except (ValueError,TypeError,OSError) as exc:
        print(f"[需求阻断] {exc}",file=sys.stderr);raise SystemExit(2)
