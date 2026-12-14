> 云原生数据库（Redis / MySQL）询价口径。与 CVM 询价并列，属于 `cloud-quote-master` 的标配路径。
> 所有价格为官方接口实时返回，本文件中的数字是**实测锚点**（用于验证参数没填错），不作为现价引用。

# 腾讯云云原生数据库询价（Redis / MySQL）

需求表里的资源行如果是 **数据库/中间件**，不应按 CVM 报价，而应换成对应的云原生产品。
判据：需求表「类型版本」列 —— 含 `redis` → 云数据库 Redis；含 `mysql` → 云数据库 MySQL。

---

## 1. MySQL（云数据库 MySQL）—— `tccli cdb DescribeDBPrice`

### 1.1 参数（顺序错了会报"缺少必要参数"，照下面的填）

| 参数 | 必填 | 值 | 说明 |
|---|---|---|---|
| `--Period` | ✅ | `1` | 时长（月） |
| `--PayType` | ✅ | **`PRE_PAID`** | ⚠️ **不是 `PREPAID`**！写错报 `payType参数不是有效字段` |
| `--Zone` | ✅ | `ap-guangzhou-6` | 可用区 |
| `--GoodsNum` | ✅ | `1` | 数量 |
| `--Memory` | ✅ | 内存 MB | 如 32G → `32000` |
| `--Volume` | ✅ | 存储 GB | 源表**数据盘**容量 |
| `--Cpu` | 建议 | 核数 | 不传会按 Memory 补默认值，可能不是想要的 |
| `--InstanceRole` | 建议 | `master` | |
| `--DeviceType` | 建议 | 见下表 | 决定架构 |
| `--InstanceNodes` | 建议 | 见下表 | 决定节点数 |
| `--ProtectMode` | 建议 | 本地盘双节点填 `1` | 0=异步 1=半同步 2=强同步 |
| `--DiskType` | 建议 | **`CLOUD_PREMIUM`** | 默认用高性能云硬盘，见 §4 |

### 1.2 架构映射（用户口径：看源表架构/节点数）

| 源表架构 | `--DeviceType` | `--InstanceNodes` | 说明 |
|---|---|---|---|
| **单节点** | `CLOUD_NATIVE_CLUSTER` | `1` | 云盘版单节点 |
| **主从（1主1备）** | `UNIVERSAL` | `2` | 本地盘版双节点（`--ProtectMode 1`） |
| 三节点 | `UNIVERSAL` | `3` | 本地盘版三节点 |
| 云盘版多只读 | `CLOUD_NATIVE_CLUSTER` | `2`~`6` | 2 = 1读写+1只读，依次类推 |

`DeviceType` 其他枚举：`UNIVERSAL` 通用型 / `EXCLUSIVE` 独享型 / `CLOUD_NATIVE_CLUSTER` 云盘版标准型 /
`CLOUD_NATIVE_CLUSTER_EXCLUSIVE` 云盘版加强型 / `CLOUD_NATIVE_CLUSTER_ULTRA` 云盘版旗舰型。

### 1.3 返回与折扣（⚠️ 单位是「分」）

```json
{ "Price": 52500, "OriginalPrice": 52500, "Currency": "CNY" }
```

- **单位＝分**，`/100` 才是元。
- `OriginalPrice` = 目录价；`Price` = 该账号折后价。
- ⚠️ **云盘版单节点实测 `Price == OriginalPrice`（无折扣）**；本地盘版双节点 `Price = 0.56 × OriginalPrice`。不要凭 CVM 的 0.56 二次打折。

### 1.4 实测锚点（验证参数用）

| 配置 | 目录价/月 |
|---|---|
| 通用型 4核8000MB + 200G + **本地盘版双节点** | **¥537.60**（与用户控制台截图"配置费用 537.60元/月"完全一致）|
| 云盘版单节点 8C32G + 100G + CLOUD_PREMIUM | ¥1,015.00 |
| 云盘版单节点 4C16G + 100G + CLOUD_PREMIUM | ¥525.00 |
| 云盘版单节点 8C32G + 100G + CLOUD_SSD | ¥1,080.00 |
| 云盘版单节点 4C16G + 100G + CLOUD_SSD | ¥590.00 |

---

## 2. Redis（腾讯云分布式缓存数据库）—— `tccli redis InquiryPriceCreateInstance`

### 2.1 参数

| 参数 | 必填 | 值 | 说明 |
|---|---|---|---|
| `--TypeId` | ✅ | `17` = Redis 7.0 标准架构；`18` = Redis 7.0 集群架构 | 用 `redis DescribeProductInfo` 查全量 |
| `--MemSize` | ✅ | **内存 MB** | 如 24GB → `24576`（需为 1024 整数倍）|
| `--GoodsNum` | ✅ | `1` | |
| `--Period` | ✅ | `1` | |
| `--BillingMode` | ✅ | `1` | 1=包年包月，0=按量 |
| `--RedisShardNum` | ✅ | **标准架构恒为 `1`**；集群架构可 3/5/8/12/… | |
| `--RedisReplicasNum` | ✅ | **副本数**（1~5） | 副本数 2 ＝ 1主2副本 |
| `--ZoneName` | ✅ | `ap-guangzhou-6` | ⚠️ **必填**！`ZoneId`/`ZoneName` 不能同时为空，否则报 `ZoneId and ZoneName can not be empty` |

`--ProductVersion`：`local` 本地盘版（默认）/ `cloud` 云盘版 / `cdc` 独享集群版。

### 2.2 节点数 → 副本数（建议口径，可按实际调整）

| 源表节点数 | 架构 | `RedisReplicasNum` | 内存容量 |
|---|---|---|---|
| **3 台** | 标准架构 · 1主2副本 | `2` | 单节点内存 × 3（如 8G×3=24GB）|
| **1 台** | 标准架构 · 单节点(1副本) | `1` | 单节点内存 × 1 |

> ⚠️ 用户第一次口述"三节点＝集群架构"，实际核对后确认为 **标准架构 1主2副本**。
> 集群架构（3 分片）价格约为标准架构的 2.2 倍，**口径冲突时必须先摆出两种报价再动手**。
> Redis 7.0 标准架构**不支持 0 副本**（`RedisReplicasNum` 最小 1），"单节点"落地为 1 副本。

### 2.3 返回与折扣（⚠️ 单位是「分」）

- `Price` = 折后价（实测恰为 `0.56 × OriginalPrice`）；`OriginalPrice` = 目录价。
- 与 CVM 不同，**Redis 接口返回的 `Price` 已含账号折扣，不要再乘 0.56**。

### 2.4 实测锚点（元/月，目录 / 折后）

| 配置 | 目录价 | 折后价 |
|---|---|---|
| 24GB 标准架构 1主2副本 | ¥2,736.00 | ¥1,532.16 |
| 24GB 标准架构 单副本 | ¥1,824.00 | ¥1,021.44 |
| 4GB 标准架构 1主2副本 | ¥456.00 | ¥255.36 |
| 4GB 标准架构 单节点(1副本) | ¥304.00 | ¥170.24 |
| 24GB 集群架构 3分片×1副本 | ¥6,048.00 | ¥3,386.88 |

Redis 7.0 可选内存（GB）：`0.25 0.5 1 2 4 8 12 16 20 24 32 40 48 64`（集群架构总量从 6GB 起）。

---

## 3. 报价表呈现约定

- 类别拆两档汇总，便于统计：**实例类（Redis + MySQL 云原生）** 与 **容器类（容器折算出的 CVM 云主机）**。
- 每个方案给出：`小计 · 实例类` / `小计 · 容器类` / `总计`，均含数量、目录价小计、折后小计。
- 汇总 sheet 同结构横向展开。

---

## 4. 磁盘类型（云原生数据库同样适用）

**默认盘型 = 高性能云硬盘 `CLOUD_PREMIUM`**，除非本次需求明确指定其他类型。

CDB `--DiskType` 可选值（只对云盘版/单节点云盘版有效）：

| DiskType | 100G 月价差 | 说明 |
|---|---|---|
| `CLOUD_PREMIUM` | 基准 | **默认**（≈0.35 元/GB/月）|
| `CLOUD_SSD` | +¥65 | SSD 云硬盘（≈1.0 元/GB/月）|
| `CLOUD_HSSD` | +¥65 | 增强型 SSD（实测与 CLOUD_SSD 同价）|

> ⚠️ **历史教训**：曾因沿用 CVM 的 `CLOUD_BSSD` 思路、对 CDB 误用接口默认 `CLOUD_SSD`，
> 导致 MySQL 单价每台高 ¥65（与同事核算对不上）。**MySQL 与 CVM 都统一用 CLOUD_PREMIUM。**
