#!/usr/bin/env python3
"""把腾讯云真实询价结果追加为源工作簿的新 sheet（对应"在原 xlsx 生成另一个
sheet 补充数据"类需求）。与 build_quote.py（生成独立文件）互补。

解析策略：按**表头名称**定位列（环境/节点角色/数量/CPU/内存/系统盘（G）/
数据盘1（G）/存储/网络计费模式），对 CVM 行逐规格调用
cvm InquiryPriceRunInstances，在**同一工作簿**追加「真实询价」sheet。

用法：
  python3 add_quote_sheet.py --input 报价.xlsx [--sheet 报价] [--discount 1]
默认直接写回原文件（先备份原则由调用方负责）；也可用 --output 另存。
默认折扣系数 1（目录价），在「真实询价」sheet 追加 折扣系数 / 折单价折扣
/ 小计折扣 三列；设 --discount 1 可仅出目录价。
"""
import argparse
import sys
import math
import tempfile
import json
import os
import re
import shutil
import subprocess
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

REGION = "ap-guangzhou"
ZONE = "ap-guangzhou-6"
IMAGE = "img-6n21msk1"

SA5 = {
    (2, 2): "SA5.MEDIUM2", (2, 4): "SA5.MEDIUM4", (2, 8): "SA5.MEDIUM8",
    (4, 8): "SA5.LARGE8", (4, 16): "SA5.LARGE16",
    (8, 16): "SA5.2XLARGE16", (8, 32): "SA5.2XLARGE32",
    (16, 32): "SA5.4XLARGE32", (16, 64): "SA5.4XLARGE64",
    (32, 64): "SA5.8XLARGE64", (32, 128): "SA5.8XLARGE128",
    (48, 96): "SA5.12XLARGE96", (48, 192): "SA5.12XLARGE192",
    (64, 256): "SA5.16XLARGE256", (64, 288): "SA5.16XLARGE288",
    (128, 576): "SA5.32XLARGE576", (256, 1152): "SA5.64XLARGE1152",
    (512, 2304): "SA5.128XLARGE2304",
}
DISK_NAME = {"CLOUD_BSSD": "通用型SSD", "CLOUD_HSSD": "增强型SSD",
             "CLOUD_SSD": "SSD", "CLOUD_PREMIUM": "高性能云硬盘"}


def disk_type(storage):
    """存储列文本 → DiskType。

    默认盘型 = 高性能云硬盘 CLOUD_PREMIUM：
    文本为空 / 未写类型 / 无法识别时一律回退 CLOUD_PREMIUM；
    仅当文本显式写明「增强型SSD」「通用型SSD/SSD」时才切换类型。
    """
    s = (storage or "").strip()
    if "增强" in s:
        return "CLOUD_HSSD"
    if "通用" in s and "ssd" in s.lower():
        return "CLOUD_BSSD"
    if "ssd" in s.lower():
        return "CLOUD_SSD"
    if "高性能" in s:
        return "CLOUD_PREMIUM"
    return "CLOUD_PREMIUM"


def bandwidth_from(net):
    s = (net or "").strip()
    if "不要" in s or "无" in s or not s:
        return 0
    m = re.search(r"(\d+)", s)
    if not m: raise ValueError("网络计费模式未明确带宽，不能默认为0")
    return int(m.group(1))


def find_tccli():
    p = shutil.which("tccli")
    if p:
        return p
    raise RuntimeError("找不到 tccli，请先安装并 `tccli auth login`")


def positive_int(value, name, allow_zero=False):
    if isinstance(value,bool): raise ValueError(name+"不能为布尔值")
    n=float(value)
    if not math.isfinite(n) or not n.is_integer() or n < (0 if allow_zero else 1): raise ValueError(name+"须为有效整数")
    return int(n)


def price_value(value, name):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
        raise ValueError(name+"缺价或无效；不得按0元计")
    return float(value)


def inquiry(itype, sys_type, sys_size, data_type, data_size, bandwidth=0):
    cmd = [find_tccli(), "cvm", "InquiryPriceRunInstances",
           "--region", REGION, "--InstanceChargeType", "PREPAID",
           "--InstanceChargePrepaid", json.dumps({"Period": 1, "RenewFlag": "NOTIFY_AND_AUTO_RENEW"}),
           "--Placement", json.dumps({"Zone": ZONE}),
           "--InstanceType", itype, "--ImageId", IMAGE,
           "--SystemDisk", json.dumps({"DiskType": sys_type, "DiskSize": int(sys_size)}),
           "--DataDisks", json.dumps([{"DiskType": data_type, "DiskSize": int(data_size)}] if data_size else []),
           "--InstanceCount", "1"]
    if bandwidth and bandwidth > 0:
        cmd += ["--InternetAccessible", json.dumps({
            "InternetChargeType": "BANDWIDTH_PREPAID",
            "InternetMaxBandwidthOut": int(bandwidth), "PublicIpAssigned": True})]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"[{itype}] {out.stderr}")
    d = json.loads(out.stdout)
    if not isinstance(d,dict) or not isinstance(d.get("Price"),dict): raise ValueError("接口Price结构无效")
    inst_obj=d["Price"].get("InstancePrice")
    if not isinstance(inst_obj,dict): raise ValueError("InstancePrice缺失")
    inst = price_value(inst_obj.get("OriginalPrice"), "InstancePrice")
    bw = 0.0
    if bandwidth>0:
        bw_obj=d["Price"].get("BandwidthPrice")
        if not isinstance(bw_obj,dict): raise ValueError("所需BandwidthPrice缺失")
        bw=price_value(bw_obj.get("OriginalPrice"),"BandwidthPrice")
    return inst, bw


def find_col(header_row, *candidates):
    for i, h in enumerate(header_row):
        if h is None:
            continue
        hs = str(h).strip()
        for c in candidates:
            if c in hs:
                return i
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--sheet", default=None, help="源 sheet 名，默认第一个")
    ap.add_argument("--output", default=None, help="另存路径，默认写回原文件")
    ap.add_argument("--discount", type=float, default=1,
                    help="折扣系数，默认1（目录价）。设为1则仅出目录价")
    ap.add_argument("--region", required=True)
    ap.add_argument("--zone", required=True)
    ap.add_argument("--image", required=True)
    args = ap.parse_args()
    global REGION, ZONE, IMAGE
    REGION, ZONE, IMAGE = args.region, args.zone, args.image
    if not REGION or not IMAGE or not ZONE.startswith(REGION+"-"):
        raise ValueError("地域/可用区/镜像须明确且对应")
    if not math.isfinite(args.discount) or not 0<=args.discount<=1:
        raise ValueError("折扣须有限且在0至1内")

    wb = openpyxl.load_workbook(args.input)
    ws = wb[args.sheet] if args.sheet else wb.worksheets[0]

    # 定位表头
    header = None
    for header_row, row in enumerate(ws.iter_rows(min_row=1, values_only=True),1):
        if row and any(isinstance(v, str) and "节点角色" in v for v in row):
            header = list(row)
            break
    if header is None:
        sys.exit("未找到含 '节点角色' 的表头行")

    ci_env = find_col(header, "环境")
    ci_role = find_col(header, "节点角色")
    ci_count = find_col(header, "数量")
    ci_cpu = find_col(header, "CPU")
    ci_mem = find_col(header, "内存")
    ci_sys = find_col(header, "系统盘")
    ci_data = find_col(header, "数据盘")
    ci_storage = find_col(header, "存储")
    ci_net = find_col(header, "网络计费模式")

    if any(c is None for c in (ci_env,ci_role,ci_count,ci_cpu,ci_mem,ci_sys,ci_data)):
        raise ValueError("缺少环境/角色/数量/CPU/内存/系统盘/数据盘表头")
    rows, cur_env = [], None
    for r in ws.iter_rows(min_row=header_row+1, values_only=True):
        if ci_role is None or r[ci_role] is None:
            continue
        if isinstance(r[ci_role], str) and r[ci_role].strip() == "节点角色":
            continue
        env = r[ci_env] if ci_env is not None else None
        if env:
            cur_env = env
        cpu, mem = positive_int(r[ci_cpu],"CPU"), positive_int(r[ci_mem],"内存")
        itype = SA5.get((cpu, mem))
        if not itype: raise ValueError(f"SA5映射不支持{cpu}核/{mem}GB，不近似替换")
        if not cur_env: raise ValueError("环境缺失，不能默认生产")
        storage = r[ci_storage] if ci_storage is not None else ""
        dt = disk_type(storage)
        net = r[ci_net] if ci_net is not None else ""
        bw = bandwidth_from(net)
        rows.append(dict(env=cur_env, role=str(r[ci_role]).strip(),
                         count=positive_int(r[ci_count],"数量"), itype=itype, cpu=cpu, mem=mem,
                         sys_size=positive_int(r[ci_sys],"系统盘"), data_size=positive_int(r[ci_data],"数据盘",True),
                         dt=dt, bw=bw,
                         note=f"盘型{DISK_NAME.get(dt, dt)}；镜像{IMAGE}；授权费未自动核验"))

    if not rows: raise ValueError("没有可报价资源行")

    # 去重询价（key 顺序须与 inquiry 形参一致：itype, sys_type, sys_size,
    # data_type, data_size, bw；sys/data 盘类型相同均为 dt，故 dt 出现两次）
    seen = {}
    for row in rows:
        key = (row["itype"], row["dt"], row["sys_size"], row["dt"], row["data_size"], row["bw"])
        if key not in seen:
            inst, b = inquiry(*key)
            seen[key] = (inst, b)
        row["unit"] = round(seen[key][0] + seen[key][1], 2)

    disc = args.discount

    # 写新 sheet
    if "真实询价" in wb.sheetnames:
        del wb["真实询价"]
    ns = wb.create_sheet("真实询价")
    headers = ["环境", "节点角色", "数量", "配置(InstanceType)", "CPU", "内存",
               "系统盘", "数据盘", "单节点月费(元/月)", "小计月费(元/月)",
               "折扣系数", "折单价折扣(元/月)", "小计折扣(元/月)", "备注"]
    ns.append(headers)

    head_fill = PatternFill("solid", fgColor="1F4E78")
    head_font = Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c in range(1, len(headers) + 1):
        cell = ns.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = head_fill, head_font, border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    pf = "#,##0.00"
    env_totals, env_disc_totals, grand, grand_disc = {}, {}, 0.0, 0.0
    for row in rows:
        sys_lbl = f"{DISK_NAME.get(row['dt'], row['dt'])} {row['sys_size']}GB"
        data_lbl = f"{DISK_NAME.get(row['dt'], row['dt'])} {row['data_size']}GB"
        subtotal = round(row["unit"] * row["count"], 2)
        grand += subtotal
        env_totals[row["env"]] = env_totals.get(row["env"], 0.0) + subtotal
        unit_disc = round(row["unit"] * disc, 2)
        subtotal_disc = round(subtotal * disc, 2)
        grand_disc += subtotal_disc
        env_disc_totals[row["env"]] = env_disc_totals.get(row["env"], 0.0) + subtotal_disc
        line = [row["env"], row["role"], row["count"], row["itype"], row["cpu"],
                row["mem"], sys_lbl, data_lbl, row["unit"], subtotal,
                disc, unit_disc, subtotal_disc, row["note"]]
        ns.append(line)
        rr = ns.max_row
        for c in (9, 10, 12, 13):
            ns.cell(row=rr, column=c).number_format = pf
        ns.cell(row=rr, column=11).number_format = "0.00"
        for c in range(1, len(headers) + 1):
            ns.cell(row=rr, column=c).border = border

    for env in dict.fromkeys(env_totals):
        ns.append([env, "小计", "", "", "", "", "", "", "", round(env_totals[env], 2),
                   disc, "", round(env_disc_totals[env], 2), ""])
        rr = ns.max_row
        ns.cell(row=rr, column=10).number_format = pf
        ns.cell(row=rr, column=13).number_format = pf
        for c in range(1, len(headers) + 1):
            ns.cell(row=rr, column=c).font = Font(bold=True)
            ns.cell(row=rr, column=c).border = border
    ns.append(["", "合计", "", "", "", "", "", "", "", round(grand, 2),
               disc, "", round(grand_disc, 2), ""])
    rr = ns.max_row
    ns.cell(row=rr, column=10).number_format = pf
    ns.cell(row=rr, column=13).number_format = pf
    for c in range(1, len(headers) + 1):
        ns.cell(row=rr, column=c).font = Font(bold=True)
        ns.cell(row=rr, column=c).border = border

    widths = [12, 18, 8, 22, 6, 8, 18, 18, 18, 16, 10, 16, 16, 28]
    for i, w in enumerate(widths, start=1):
        ns.column_dimensions[chr(64 + i)].width = w
    ns.freeze_panes = "A2"

    out_path = args.output or args.input
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", dir=os.path.dirname(os.path.abspath(out_path)),delete=False) as tmp:
            temporary=tmp.name
        wb.save(temporary)
        os.replace(temporary,out_path)
    finally:
        wb.close()
        if temporary and os.path.exists(temporary):os.unlink(temporary)
    print(f"已写入「真实询价」sheet -> {out_path}")
    print(f"合计(目录价/月): ¥{round(grand, 2)}")


if __name__ == "__main__":
    try: main()
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        print(f"[FAIL] 本次询价未完成，源表/旧输出保留: {exc}",file=sys.stderr)
        raise SystemExit(2)
