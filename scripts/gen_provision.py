#!/usr/bin/env python3
"""根据 parse_demand.py 输出的资源 JSON 生成「开机器详细配置表」xlsx。

输出格式对齐真实样例 开机器清单_补充更新.xlsx 的 21 列，每台虚拟机一行展开，
交付运维直接开机用。不含价格（价格见 build_quote 输出）。

敏感/业务字段（登录密码、VPC、子网、安全组、项目、实例名称）用占位，
不写真实凭据——运维在开机前补全。

用法：
  python3 gen_provision.py --input 资源清单.json --output 开机器详细配置表.xlsx \
    [--image-name 用户提供的镜像名] [--billing "包年包月一个月自动续费"] \
    [--project "企业级知识库平台"] [--zone-name 广州六区]
"""
import argparse
import json
import re
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

DISK_NAME = {
    "CLOUD_BSSD": "通用型SSD",
    "CLOUD_HSSD": "增强型SSD",
    "CLOUD_SSD": "SSD云硬盘",
    "CLOUD_PREMIUM": "高性能云硬盘",
}
CITY = {
    "ap-guangzhou": "广州", "ap-shanghai": "上海", "ap-beijing": "北京",
    "ap-chengdu": "成都", "ap-chongqing": "重庆", "ap-nanjing": "南京",
    "ap-hongkong": "中国香港", "ap-singapore": "新加坡", "ap-tokyo": "东京",
    "ap-seoul": "首尔", "ap-bangkok": "曼谷", "ap-mumbai": "孟买",
}
CN_NUM = {"1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "七", "8": "八", "9": "九"}

HEADERS = ["序号", "实例名称", "机型", "vCPU(核)", "内存(GB)", "系统盘", "数据盘1", "数据盘2",
           "镜像名", "ImageId", "可用区", "计费模式", "公网IP", "登录方式", "VPC", "子网",
           "安全组", "项目", "标签", "备注", "业务角色"]


def disk_label(d):
    if not d:
        return ""
    return f"{d['size']}G {DISK_NAME.get(d['type'], d['type'])}"


def zone_cn(region, zone):
    city = CITY.get(region, region)
    m = re.search(r"-(\d+)$", zone or "")
    num = m.group(1) if m else ""
    num_cn = CN_NUM.get(num, num)
    return f"{city}{num_cn}区" if num else city


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--image-name", default=None)
    ap.add_argument("--billing", default=None)
    ap.add_argument("--project", default=None)
    ap.add_argument("--zone-name", default=None)
    args = ap.parse_args()

    with open(args.input, encoding="utf-8") as f:
        cfg = json.load(f)

    image_id = cfg.get("image_id", "img-6n21msk1")
    image_name = args.image_name or cfg.get("image_name") or "待填"
    billing = args.billing or cfg.get("billing_mode") or "包年包月"
    project = args.project or cfg.get("project") or "待填"
    region = cfg.get("region", "ap-guangzhou")
    zone = cfg.get("zone", "ap-guangzhou-6")
    zone_name = args.zone_name or cfg.get("zone_name") or zone_cn(region, zone)

    wb = Workbook()
    ws = wb.active
    ws.title = "虚拟机清单"
    ws.append(HEADERS)
    head_fill = PatternFill("solid", fgColor="1F4E78")
    head_font = Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c in range(1, len(HEADERS) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = head_fill
        cell.font = head_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    n = 0
    for it in cfg["items"]:
        count = int(it.get("count", 1))
        purpose = it.get("purpose", "")
        env = it.get("env", "")
        dds = it.get("data_disks", [])
        dd1 = disk_label(dds[0]) if len(dds) > 0 else ""
        dd2 = disk_label(dds[1]) if len(dds) > 1 else ""
        extra = "; ".join(disk_label(d) for d in dds[2:]) if len(dds) > 2 else ""
        note_parts = []
        if it.get("note"):
            note_parts.append(it["note"])
        if extra:
            note_parts.append("额外数据盘:" + extra)
        if not dd1 and not dd2:
            note_parts.append("无数据盘")
        note = "；".join(note_parts)
        for _ in range(1, count + 1):
            n += 1
            name = f"{env}{purpose}-{n:02d}" if (env or purpose) else f"VM-{n:02d}"
            ws.append([
                n, name, it.get("instance_family", "SA5"),
                f"{it.get('vcpu', '')}C", it.get("mem", ""),
                disk_label(it.get("system_disk")) or "—",
                dd1, dd2,
                image_name, image_id,
                zone_name, billing,
                "不需要" if not it.get("public_ip") else "需要",
                "密码登录<运维提供>",   # 占位，不写真实密码
                "待运维分配", "待运维分配", "待运维分配",
                project,
                purpose,
                note,
                purpose,
            ])
            rr = ws.max_row
            for c in range(1, len(HEADERS) + 1):
                cell = ws.cell(row=rr, column=c)
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    widths = [6, 18, 8, 9, 9, 16, 16, 16, 14, 16, 10, 24, 9, 18, 16, 16, 16, 14, 16, 28, 14]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

    wb.save(args.output)
    print(f"已生成 {args.output}（{n} 台虚拟机，{len(cfg['items'])} 类节点）")


if __name__ == "__main__":
    main()
