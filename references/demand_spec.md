# 需求表字段规范（demand_spec）

`parse_demand.py` 通过列名关键词自动识别，下面给出**推荐表头**与解析规则。只要列名命中关键词即可，顺序不限。

> **默认磁盘口径**：盘型未写 / 只写容量（如 `200G`）/ 写「高性能」时，**一律按高性能云硬盘 `CLOUD_PREMIUM` 计**。
> 只有需求表显式写出「通用型SSD / 增强型SSD / SSD」时才切换盘型。见 §2。

## 1. 推荐列（中文表头）
| 关键词 | 含义 | 示例值 |
|---|---|---|
| 环境 | 生产/测试/开发/预发 | 生产 |
| 用途 / 节点角色 | 节点功能 | 日志存储集群 |
| CPU / 核数 | vCPU | 32 |
| 内存 / 内存(G) | 内存 GB | 64 |
| 系统盘 | 类型+大小 | 200G 高性能 |
| 数据盘 / 数据盘1 / 数据盘2 | 类型+大小（可多列） | 4700G 高性能 |
| 节点数 / 数量 | 台数 | 8 |
| 备注 | 磁盘类型覆盖/特殊说明 | 数据盘1要求SSD |

## 2. 磁盘单元格写法
格式：`数字 + G + 类型关键词`，类型可省略（**默认"高性能" → CLOUD_PREMIUM**）。
- `200G 高性能` / `200G` / `200G 高性能云硬盘` → 高性能云硬盘 CLOUD_PREMIUM（**默认**）
- `1000G 通用型SSD` / `1000G SSD` → 通用型SSD CLOUD_BSSD（仅显式要求时）
- `4700G 增强型SSD` → 增强型SSD CLOUD_HSSD（仅显式要求时）
- `无` / `0` / 空 → 不含该盘

类型关键词映射：
| 关键词 | DiskType | 说明 |
|---|---|---|
| 高性能 / 高性能云硬盘 / 空 / 无类型 | CLOUD_PREMIUM | **默认** |
| 通用型SSD / 通用SSD | CLOUD_BSSD | 需显式写出 |
| 增强型SSD / 增强SSD | CLOUD_HSSD | 需显式写出 |
| SSD | CLOUD_SSD | 需显式写出 |

## 3. 备注覆盖规则
若某行备注含 `数据盘N 要求/用/为 SSD/通用型SSD/增强型SSD`，则将该行第 N 个数据盘类型强制为该类型（覆盖单元格写法）。例如备注"数据盘1要求SSD"→ 数据盘1 视为通用型SSD。

## 4. 规格 → SA5 InstanceType 映射
| vCPU | 内存 | InstanceType |
|---|---|---|
| 4 | 8 | SA5.LARGE8 |
| 8 | 16 | SA5.2XLARGE16 |
| 16 | 32 | SA5.4XLARGE32 |
| 32 | 64 | SA5.8XLARGE64 |

非标准组合（如 6C12G、16C24G）→ 近似最近 SA5（取同 vCPU 或上一档），备注标注"非标准规格近似"。

## 5. 解析输出 JSON schema
```json
{
  "platform": "tencent",
  "region": "ap-guangzhou",
  "zone": "ap-guangzhou-6",
  "image_id": "img-6n21msk1",
  "discount": 1,
  "items": [
    {
      "env": "生产",
      "purpose": "日志存储集群",
      "vcpu": 32, "mem": 64,
      "instance_family": "SA5",
      "instance_type": "SA5.8XLARGE64",
      "system_disk": {"type":"CLOUD_PREMIUM","size":200},
      "data_disks": [{"type":"CLOUD_PREMIUM","size":4700},{"type":"CLOUD_PREMIUM","size":15400}],
      "bandwidth_mbps": 0,
      "public_ip": false,
      "count": 8,
      "note": "磁盘未写类型，按默认高性能云硬盘计"
    }
  ],
  "totals": {"vcpu": 640, "mem": 1280, "nodes": 26}
}
```
该 schema 与 `build_quote.py` 的 config 兼容（多余字段被忽略）。
