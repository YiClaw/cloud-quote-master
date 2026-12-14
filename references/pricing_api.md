> 本说明含历史价格、机型与镜像示例。当前报价须按本次明确配置取得官方响应，并记录询价时间；不要将示例价格当现价。

# Tencent Cloud Pricing API Reference（腾讯云询价参考）

本文件供 `cloud-quote-master` skill 在估价时查阅。所有价格均来自官方接口
`cvm InquiryPriceRunInstances`，不靠记忆猜价。

---

## 1. tccli 安装与鉴权（每次会话做一次）

```bash
# 安装 tccli（已装则跳过）
pip install tccli

# 浏览器 OAuth 登录，写 ~/.tccli/default.credential
tccli auth login

# 验证（返回 18 地域即正常）
tccli cvm DescribeRegions --region ap-guangzhou
```

- 凭证是 OAuth 临时令牌，**会过期**。若调用报 `secretId is invalid` / auth
  错误，重新 `tccli auth login`。
- SDK（tencentcloud-*）默认不读 `~/.tccli/default.credential`，**优先走
  tccli 命令行**或手动注入凭证，最稳。

---

## 2. CVM 包月询价命令模板（PREPAID，1 个月）

```bash
tccli cvm InquiryPriceRunInstances --region ap-guangzhou \
  --InstanceChargeType PREPAID \
  --InstanceChargePrepaid '{"Period":1,"RenewFlag":"NOTIFY_AND_AUTO_RENEW"}' \
  --Placement '{"Zone":"ap-guangzhou-6"}' \
  --InstanceType SA5.4XLARGE32 \
  --ImageId img-6n21msk1 \
  --SystemDisk '{"DiskType":"CLOUD_PREMIUM","DiskSize":100}' \
  --DataDisks '[{"DiskType":"CLOUD_PREMIUM","DiskSize":100}]' \
  --InternetAccessible '{"InternetChargeType":"BANDWIDTH_PREPAID","InternetMaxBandwidthOut":1,"PublicIpAssigned":true}' \
  --InstanceCount 1
```

### 返回结构（已实测）

```json
{
  "Price": {
    "InstancePrice":   { "OriginalPrice": 1314.8, "DiscountPrice": 1314.8, "UnitPrice": null },
    "BandwidthPrice":  { "OriginalPrice": 20.0,   "DiscountPrice": 20.0,   "UnitPrice": null }
  }
}
```

**关键**：PREPAID 模式下 `UnitPrice` 为 `null`，必须用 `OriginalPrice`。
- `InstancePrice.OriginalPrice` = 实例 + 全部磁盘（系统盘+数据盘）的包月价
- `BandwidthPrice.OriginalPrice` = 公网带宽包月价（无带宽时为 0 / 缺省）
- 单节点月单价 = `InstancePrice.OriginalPrice + BandwidthPrice.OriginalPrice`

---

## 3. SA5 机型映射（vCPU / 内存 → InstanceType）

> ⚠️ **SA5.SMALL4 不存在！** 早期脚本误用此机型名导致 `ResourceUnavailable.InstanceType`
> 报错。2 核 4G 在广州实际在售的是 **SA5.MEDIUM4**。任意非标准规格向上取整到最近在售
> SA5 档位（保守不低估）即可。
>
> ⚠️ **tccli 询价延迟极高**：本环境单次 `InquiryPriceRunInstances` 实测约 **90~100 秒**
> （OAuth + 代理往返）。多个唯一规格务必**并行**发起（`&` + `wait`）或把 Bash 超时设到
> 600000ms，否则第二个调用会撞默认 120s 超时被 SIGTERM 杀掉。

广州6区实测在售 SA5 档位（DescribeInstanceTypeConfigs 过滤可用区）：

| vCPU/内存 | InstanceType | 备注 |
|-----------|--------------|------|
| 2C/4G  | SA5.MEDIUM4  | 最小在售档（非 SMALL4）|
| 2C/8G  | SA5.MEDIUM8  | |
| 4C/8G  | SA5.LARGE8   | |
| 4C/16G | SA5.LARGE16  | |
| 8C/16G | SA5.2XLARGE16| |
| 8C/32G | SA5.2XLARGE32| |
| 16C/32G| SA5.4XLARGE32| 实测 1334.8/月(含1M带宽+盘) |
| 16C/64G| SA5.4XLARGE64| |
| 32C/64G| SA5.8XLARGE64| 实测 2499.6/月(含1M带宽+盘) |
| 32C/128G| SA5.8XLARGE128| |
| 48C/96G| SA5.12XLARGE96| |
| 48C/192G| SA5.12XLARGE192| |
| 64C/256G| SA5.16XLARGE256| 64C/128G 无对应档→上移到此 |
| 64C/288G| SA5.16XLARGE288| |

> **非标准规格处理**：6C/12G → 8C/16G（`SA5.2XLARGE16`）；12C/48G → 16C/64G
> （`SA5.4XLARGE64`，标注"规格上移"）；12C/24G → 16C/32G（`SA5.4XLARGE32`）。

---

## 4. 云硬盘类型枚举与单价（广州，元/GB/月）

> **默认盘型 = 高性能云硬盘 `CLOUD_PREMIUM`**。需求表未写盘型、写「高性能」或写「200G」等无类型字样时，
> 一律按 `CLOUD_PREMIUM` 计。只有在需求明确写出「通用型SSD / 增强型SSD / SSD」等字样时才切换类型（切换是例外，不是默认）。

| 中文标签     | DiskType 枚举    | 单价(元/GB/月) | 备注                     |
|--------------|------------------|----------------|--------------------------|
| 高性能云硬盘 | CLOUD_PREMIUM    | ~0.35          | **默认盘型**，100G ≈ ¥35 |
| 通用型 SSD   | CLOUD_BSSD       | 0.5            | 100G = ¥50（仅需求显式要求时用）|
| 增强型 SSD   | CLOUD_HSSD       | 1.0            | 100G = ¥100（**通用型 2 倍**）|
| SSD          | CLOUD_SSD        | ~1.0+          | 视规格                    |

> ⚠️ **数据盘类型是最易出错点**：增强型单价是通用型 2 倍、是高性能的近 3 倍。变更默认口径后
> 曾出现"同一份清单价格差 ¥65/台"的争议，根因就是把默认盘型当成了 SSD 系。任何一处
> 盘型与默认不一致，必须能在需求表里找到对应的显式字样，否则改回 `CLOUD_PREMIUM`。

---

## 5. 镜像口径（广州）

- 免费 linux 公共镜像：`img-6n21msk1`（TencentOS Server 4 x86_64）。**仅用于询价口径。**
- **RHEL / RedHat 在广州无免费公共镜像**（属镜像市场付费镜像）。用免费镜像
  （TencentOS / CentOS）询价会**漏算 RHEL 授权费**（约 0.1~0.2 元/vCPU/小时）。
  若用户确实需要 RHEL，必须向其索要付费镜像 ID 重新询价，或明确接受免费替代
  并在清单注明"不含 RHEL 镜像费"。
- 不确定操作系统时，用上述免费公共镜像并标注口径，或先向用户确认。
- **询价镜像与交付开机器配置表的系统镜像是两套口径**：询价用公共镜像（如 `img-6n21msk1`）；交付配置表用用户本次提供的系统镜像 ID。两者不要混用——本文件不预设任何私有镜像，需由用户提供。

---

## 6. COS 对象存储（广州标准存储）

- 目录单价约 **0.118 元/GB/月**。
- 示例：1024 GB → 120.832 元/月。
- 华为云 OBS / 天翼云对象存储等可按 COS 标准存储等价估算。

---

## 7. 折扣计算约定

- 折扣系数必须由用户本次明确提供；未确认时用 `1`（目录价）。任何 0.x 都是历史实测示例，**不是默认折扣**。
- 对**每一行**月费乘系数得到折扣优惠价，再**逐项求和**得总计。
- **不要**先求总目录价再乘系数（浮点会导致 0.01 差异）。

---

## 8. 已验证单价示例（仅作量级参考，须按本次配置重新询价）

> ⚠️ 下表为**早期口径**（系统盘/数据盘用通用型 SSD + 增强型 SSD）。默认盘型已改为
> **高性能云硬盘 `CLOUD_PREMIUM`**，磁盘部分单价更低，因此下表数值**不能直接当本次报价**，
> 仅用于确认"同机型价格量级正确"。正式报价必须用实际盘型重新 `InquiryPriceRunInstances`。

| 规格 | 系统盘 | 数据盘 | 带宽 | 单台月费 |
|------|--------|--------|------|----------|
| SA5.8XLARGE64 (32C64G) | 通用SSD 100G | 增强SSD 100G | 无 | ¥2479.6 |
| SA5.8XLARGE64 (32C64G) | 通用SSD 100G | 增强SSD 100G | 1Mbps | ¥2499.6 |
| SA5.4XLARGE32 (16C32G) | 通用SSD 100G | 增强SSD 100G | 1Mbps | ¥1334.8 |

---

## 9. 常见非腾讯云术语 → 等价资源

| 用户原词       | 腾讯云等价            |
|----------------|-----------------------|
| 天翼云 / 华为云 | CVM + 对应磁盘        |
| OBS（华为对象存储）| COS 标准存储       |
| ELB / AI 网关   | CLB（如需估价另行询价）|
