#!/usr/bin/env python3
"""单规格 CVM 快速询价（对应"这个规格单价多少"类问题）。

所有参数走 CLI，调用 tccli cvm InquiryPriceRunInstances（PREPAID 1 个月），
打印解析后的价格明细。不依赖任何文件。

示例：
  # 默认盘型 = 高性能云硬盘 CLOUD_PREMIUM（--system-disk 缺省即为该类型）
  python3 inquiry_one.py --instance-type SA5.4XLARGE32 \
      --system-disk CLOUD_PREMIUM:100 --data-disk CLOUD_PREMIUM:100 --bandwidth 1
  python3 inquiry_one.py --instance-type SA5.8XLARGE64 \
      --system-disk 高性能云硬盘:100 --data-disk 高性能云硬盘:100
  # 需要其他盘型时显式指定（通用型SSD / 增强型SSD / SSD）
  python3 inquiry_one.py --instance-type SA5.8XLARGE64 \
      --system-disk CLOUD_PREMIUM:100 --data-disk CLOUD_BSSD:4700
"""
import argparse
import json
import shutil
import subprocess
import sys

DISK_ALIAS = {
    "bssd": "CLOUD_BSSD", "通用型ssd": "CLOUD_BSSD", "通用型": "CLOUD_BSSD",
    "hssd": "CLOUD_HSSD", "增强型ssd": "CLOUD_HSSD", "增强型": "CLOUD_HSSD",
    "ssd": "CLOUD_SSD", "高性能": "CLOUD_PREMIUM", "高性能云硬盘": "CLOUD_PREMIUM",
}


def resolve_disk(spec: str):
    if ":" in spec:
        dtype, size = spec.rsplit(":", 1)
    else:
        dtype, size = spec, "100"
    dtype = dtype.strip().upper()
    for k, v in DISK_ALIAS.items():
        if dtype == k.upper():
            dtype = v
            break
    if not dtype.startswith("CLOUD_"):
        sys.exit(f"无法识别磁盘类型: {spec}")
    size = int(size)
    if size <= 0:
        sys.exit(f"磁盘容量必须为正整数: {spec}")
    return {"DiskType": dtype, "DiskSize": size}


def find_tccli():
    p = shutil.which("tccli")
    if p:
        return p
    sys.exit("找不到 tccli，请先安装并 `tccli auth login`")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="ap-guangzhou")
    ap.add_argument("--zone", default="ap-guangzhou-6")
    ap.add_argument("--instance-type", required=True)
    ap.add_argument("--image-id", default="img-6n21msk1")
    ap.add_argument("--system-disk", default="CLOUD_PREMIUM:100",
                    help="默认高性能云硬盘 CLOUD_PREMIUM:100")
    ap.add_argument("--data-disk", action="append", default=[],
                    help="可重复，如 CLOUD_HSSD:100 或 增强型SSD:100")
    ap.add_argument("--bandwidth", type=int, default=0, help="Mbps，0=不分配公网IP")
    ap.add_argument("--period", type=int, default=1)
    args = ap.parse_args()

    if args.period <= 0:
        ap.error("--period 必须是正整数")
    if args.bandwidth < 0:
        ap.error("--bandwidth 不能为负数")
    sys_disk = resolve_disk(args.system_disk)
    data_disks = [resolve_disk(d) for d in args.data_disk]

    cmd = [
        find_tccli(), "cvm", "InquiryPriceRunInstances",
        "--region", args.region,
        "--InstanceChargeType", "PREPAID",
        "--InstanceChargePrepaid", json.dumps({"Period": args.period, "RenewFlag": "NOTIFY_AND_AUTO_RENEW"}),
        "--Placement", json.dumps({"Zone": args.zone}),
        "--InstanceType", args.instance_type,
        "--ImageId", args.image_id,
        "--SystemDisk", json.dumps(sys_disk),
        "--DataDisks", json.dumps(data_disks) if data_disks else "[]",
        "--InstanceCount", "1",
    ]
    if args.bandwidth and args.bandwidth > 0:
        cmd += ["--InternetAccessible", json.dumps({
            "InternetChargeType": "BANDWIDTH_PREPAID",
            "InternetMaxBandwidthOut": args.bandwidth,
            "PublicIpAssigned": True,
        })]

    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        print("tccli 报错:\n", out.stderr, file=sys.stderr)
        sys.exit(1)

    data = json.loads(out.stdout)
    price = data.get("Price") if isinstance(data, dict) else None
    if not isinstance(price, dict):
        print("Price缺失或无效，不能按0元处理", file=sys.stderr)
        return 2
    inst_record = price.get("InstancePrice")
    inst = inst_record.get("OriginalPrice") if isinstance(inst_record, dict) else None
    bw_record = price.get("BandwidthPrice")
    bw = bw_record.get("OriginalPrice") if isinstance(bw_record, dict) else None
    if bw is None and args.bandwidth == 0:
        bw = 0.0
    import math
    for label, value in (("实例及磁盘", inst), ("带宽", bw)):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < 0):
            print(f"{label}未报价：OriginalPrice缺失或无效，不能按0元处理", file=sys.stderr)
            return 2
    total = round(inst + bw, 2)
    result = {
        "instance_type": args.instance_type,
        "region": args.region,
        "zone": args.zone,
        "period_months": args.period,
        "currency": price.get("Currency") or "未提供（需核对）",
        "instance_plus_disks": inst,
        "bandwidth": bw,
        "unit_period_total": total,
    }
    if args.period == 1:
        result["unit_monthly_total"] = total
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
