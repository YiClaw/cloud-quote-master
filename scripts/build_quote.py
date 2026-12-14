#!/usr/bin/env python3
"""根据 parse_demand.py 输出的资源 JSON 批量询价，生成带折扣列的费用初步评估表 xlsx。

兼容 cloud-quote-master 的 config schema（多余字段忽略）。腾讯云官方询价：
cvm InquiryPriceRunInstances（PREPAID, Period=1），读 OriginalPrice。

用法：
  python3 build_quote.py --config 资源清单.json --output 费用初步评估表.xlsx

折扣：默认 1（目录价）；仅当配置显式给出 0-1 系数时才打折。逐行乘系数再求和（避免先总后乘的 0.01 浮点差）。
"""
import argparse
import json
import shutil
import subprocess
import sys
import math
from pathlib import Path
from datetime import datetime, timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

DISK_NAME = {
    "CLOUD_BSSD": "通用型SSD",
    "CLOUD_HSSD": "增强型SSD",
    "CLOUD_SSD": "SSD",
    "CLOUD_PREMIUM": "高性能云硬盘",
}


def find_tccli():
    p = shutil.which("tccli")
    if p:
        return p
    sys.exit("找不到 tccli，请先安装并 `tccli auth login`")


def inquiry(tccli, region, zone, instance_type, image_id, system_disk, data_disks, bandwidth, period=1):
    cmd = [
        tccli, "cvm", "InquiryPriceRunInstances",
        "--region", region,
        "--InstanceChargeType", "PREPAID",
        "--InstanceChargePrepaid", json.dumps({"Period": period, "RenewFlag": "NOTIFY_AND_AUTO_RENEW"}),
        "--Placement", json.dumps({"Zone": zone}),
        "--InstanceType", instance_type,
        "--ImageId", image_id,
        "--SystemDisk", json.dumps({"DiskType": system_disk["type"], "DiskSize": int(system_disk["size"])}),
        "--InstanceCount", "1",
    ]
    if data_disks:
        cmd += ["--DataDisks", json.dumps([{"DiskType": d["type"], "DiskSize": int(d["size"])} for d in data_disks])]
    if bandwidth and bandwidth > 0:
        cmd += ["--InternetAccessible", json.dumps({
            "InternetChargeType": "BANDWIDTH_PREPAID",
            "InternetMaxBandwidthOut": int(bandwidth),
            "PublicIpAssigned": True,
        })]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"tccli 询价失败 [{instance_type}]: {out.stderr}")
    data = json.loads(out.stdout)
    price = data.get("Price") if isinstance(data, dict) else None
    if not isinstance(price, dict):
        raise ValueError("Price缺失或无效，不能按0元处理")
    inst_record = price.get("InstancePrice")
    inst = inst_record.get("OriginalPrice") if isinstance(inst_record, dict) else None
    bandwidth_price = price.get("BandwidthPrice")
    bw = bandwidth_price.get("OriginalPrice") if isinstance(bandwidth_price, dict) else None
    if bw is None and not bandwidth:
        bw = 0.0
    import math
    for label, value in (("实例及磁盘", inst), ("带宽", bw)):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < 0):
            raise ValueError(f"{label}未报价：OriginalPrice缺失或无效，不能按0元处理")
    return inst, bw


def disk_label(d):
    name = DISK_NAME.get(d["type"], d["type"])
    return f"{name} {d['size']}GB"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)

    if not isinstance(cfg, dict):
        raise ValueError("配置必须是对象")
    for key in ("region", "zone", "image_id"):
        if not isinstance(cfg.get(key), str) or not cfg[key].strip():
            raise ValueError(f"缺少明确配置 {key}，不自动使用历史默认值")
    region, zone, image_id = (cfg[k] for k in ("region", "zone", "image_id"))
    if not zone.startswith(region + "-"):
        raise ValueError("地域与可用区不一致")
    period = cfg.get("period", 1)
    if (not isinstance(period, int) or isinstance(period, bool) or period != 1
            or cfg.get("instance_charge_type", "PREPAID") != "PREPAID"):
        raise ValueError("批量主脚本仅支持 PREPAID 1个月")
    raw_discount = cfg.get("discount", 1)
    if (not isinstance(raw_discount, (int, float)) or isinstance(raw_discount, bool)
            or not math.isfinite(raw_discount) or not 0 <= raw_discount <= 1):
        raise ValueError("discount须为0至1的有限数值；未确认折扣按目录价1")
    discount = float(raw_discount)
    if not isinstance(cfg.get("items"), list) or not cfg["items"]:
        raise ValueError("items须为非空资源列表")
    tccli = find_tccli()

    rows = []
    total_catalog = 0.0
    total_discounted = 0.0
    unpriced = []
    for index, it in enumerate(cfg["items"], start=1):
        try:
            if not isinstance(it, dict) or not isinstance(it.get("instance_type"), str) or not it["instance_type"].strip():
                raise ValueError("资源项缺少instance_type")
            if ('requested_vcpu' in it or 'requested_mem' in it):
                requested=(it.get('requested_vcpu'),it.get('requested_mem'))
                mapped=(it.get('vcpu'),it.get('mem'))
                if requested != mapped and it.get('mapping_confirmed') is not True:
                    raise ValueError('替代规格未明确确认，不询价')
            count = it.get("count", 1)
            if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
                raise ValueError("count须为正整数")
            bandwidth = it.get("bandwidth_mbps", 0)
            if not isinstance(bandwidth, int) or isinstance(bandwidth, bool) or bandwidth < 0:
                raise ValueError("bandwidth_mbps须为非负整数")
            disks = [it["system_disk"]] + it.get("data_disks", [])
            for disk in disks:
                if (not isinstance(disk, dict) or not isinstance(disk.get("type"), str)
                        or not disk["type"].strip() or not isinstance(disk.get("size"), int)
                        or isinstance(disk["size"], bool) or disk["size"] <= 0):
                    raise ValueError("每块磁盘须有明确类型和正整数容量")
            inst, bw = inquiry(tccli, region, zone, it["instance_type"], image_id,
                               it["system_disk"], it.get("data_disks", []), bandwidth)
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            unpriced.append({"input_index": index, "item": it,
                             "error_type": type(exc).__name__,
                             "reason": "配置/价格无效" if not isinstance(exc, RuntimeError) else "询价接口失败，需核对授权/配置/网络"})
            continue
        unit = inst + bw
        subtotal_catalog = round(unit * count, 2)
        subtotal_discounted = round(unit * discount * count, 2)
        total_catalog += subtotal_catalog
        total_discounted += subtotal_discounted
        rows.append({
            "input_index": index,
            "env": it.get("env", ""),
            "purpose": it.get("purpose", ""),
            "config": it["instance_type"],
            "sys": disk_label(it["system_disk"]),
            "data": "; ".join(disk_label(d) for d in it.get("data_disks", [])) or "—",
            "count": count,
            "unit": round(unit, 2),
            "subtotal_catalog": subtotal_catalog,
            "discount": discount,
            "unit_discounted": round(unit * discount, 2),
            "subtotal_discounted": subtotal_discounted,
            "note": it.get("note", ""),
        })

    if unpriced:
        partial_path = Path(args.output + ".partial.json")
        partial_path.write_text(json.dumps({
            "status": "partial", "quoted_at": datetime.now(timezone.utc).isoformat(),
            "pricing_basis": {"region": region, "zone": zone, "image_id": image_id,
                              "period_months": 1, "instance_charge_type": "PREPAID", "discount": discount},
            "input_items": len(cfg["items"]), "quoted_rows": rows, "unpriced": unpriced,
            "known_subtotal_catalog": round(total_catalog, 2),
            "known_subtotal_discounted": round(total_discounted, 2), "full_total": None,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"未完成全量报价：{len(unpriced)}项未报价；部分结果 {partial_path}", file=sys.stderr)
        return 2

    wb = Workbook()
    ws = wb.active
    ws.title = "费用清单"
    headers = ["环境", "用途", "配置(InstanceType)", "系统盘", "数据盘", "节点数",
               "单节点月费(目录价)", "小计月费", "折扣系数", "折单价折扣", "小计折扣", "备注"]
    ws.append(headers)

    head_fill = PatternFill("solid", fgColor="1F4E78")
    head_font = Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = head_fill
        cell.font = head_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    price_fmt = "#,##0.00"
    for r in rows:
        ws.append([r["env"], r["purpose"], r["config"], r["sys"], r["data"], r["count"],
                   r["unit"], r["subtotal_catalog"], r["discount"], r["unit_discounted"], r["subtotal_discounted"], r["note"]])
        rr = ws.max_row
        for c in (7, 8, 10, 11):
            ws.cell(row=rr, column=c).number_format = price_fmt
        for c in range(1, len(headers) + 1):
            ws.cell(row=rr, column=c).border = border

    ws.append(["", "", "", "", "", "合计", "", round(total_catalog, 2), "", "", round(total_discounted, 2), ""])
    rr = ws.max_row
    for c in (8, 11):
        ws.cell(row=rr, column=c).number_format = price_fmt
    for c in range(1, len(headers) + 1):
        ws.cell(row=rr, column=c).font = Font(bold=True)
        ws.cell(row=rr, column=c).border = border

    widths = [10, 16, 22, 16, 22, 8, 18, 14, 10, 14, 14, 20]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"

    wb.save(args.output)
    print(f"已生成 {args.output}")
    print(f"  目录价合计: ¥{round(total_catalog, 2)}")
    print(f"  折扣({discount})后合计: ¥{round(total_discounted, 2)}")


if __name__ == "__main__":
    sys.exit(main())
