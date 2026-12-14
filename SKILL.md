---
name: cloud-quote-master
description: 腾讯云资源报价技能。根据资源清单或单规格配置，查询 CVM、云硬盘、带宽及云原生数据库（MySQL/Redis）价格，生成带目录价与折扣价的 Excel 报价表；支持 xlsx 需求表解析、批量出价、在已有报价表追加询价 sheet。用于腾讯云资产报价、CVM 单价查询和批量费用评估。关键词：腾讯云、报价、云成本、CVM、询价、费用评估、FinOps、云硬盘、带宽、MySQL、Redis。
metadata:
  agent_created: true
  version: 1.0.0
  author: YiClaw
---

# Cloud Quote Master（云报价通）

把腾讯云资源配置变成**可核对、不猜价**的报价表。价格来自官方接口实时询价，历史数值只作定位参考、不作为现价。

核心原则：**先核对口径，再询价；缺价不填 0、不套历史价、不近似替代；部分失败如实标注，不冒充全量成功。**

姊妹技能：`cloud-health-check`（云体检师）负责采购后运营期的账单分析、健康巡检与运维文档；本技能负责采购前询价。采购前用报价通、运营后用体检师，两者首尾衔接但不合并（一个联网询价、一个离线分析）。

## 0. 前置条件（必读）

- 需要本机安装并登录 `tccli`（`tccli auth login`），且账号有 CVM / CDB / Redis 询价权限。本技能**不读取、不输出任何凭证内容**，只调用官方价格接口。
- 需要 Python 3 + `openpyxl`（`pip install openpyxl`）。
- **不提供账号、不接受密钥**。用户未登录 / 授权失效时，报告原因并停止询价，不猜价。

## 1. 用途与触发条件

| 用户需求 | 使用方式 |
|---|---|
| 一个规格的单价 | `scripts/inquiry_one.py` |
| 标准资源 JSON 的批量报价 | `scripts/build_quote.py` |
| xlsx 需求表的报价 | `scripts/parse_demand.py` → `scripts/build_quote.py` |
| 在已有报价表追加询价 sheet | `scripts/add_quote_sheet.py`，优先另存输出 |
| 云原生数据库（MySQL / Redis）报价 | 先读 [数据库询价口径](references/native_db_pricing.md) |
| 报价后另需开机配置清单 | `scripts/gen_provision.py`，读 [配置表规范](references/provision_spec.md) |

## 2. 输入

资源 xlsx/CSV、标准 JSON 或明确配置。询价前核对：地域/可用区、实例族或规格、镜像、系统盘与每块数据盘的类型/容量、数量、公网带宽、计费方式/周期及折扣。

**询价镜像与交付配置表镜像是两套口径，不要混用**：询价用公共镜像（如免费 TencentOS `img-6n21msk1`，或用户指定的镜像）；交付开机器配置表用用户提供的系统镜像 ID。需求未指明时先问，不沿用历史样例的镜像。

**折扣口径**：未确认折扣时只出目录价（显式设 `discount=1` 或 `--discount 1`）。任何 0.x 折扣必须是用户本次明确提供，不自动套用历史值。

**磁盘口径**：盘型未写、只写容量或写「高性能」时默认按高性能云硬盘 `CLOUD_PREMIUM`；只有显式写出「通用型SSD / 增强型SSD / SSD」时才切换。云原生数据库磁盘同样默认 `CLOUD_PREMIUM`。CVM 磁盘小于 100G 的具体取整规则见 [配置表规范](references/provision_spec.md)，该规则仅适用于 CVM，不套用到云原生实例。

## 3. 执行步骤

1. 读取资源清单，核对数量、规格和每块磁盘，记录缺项及报价范围。解析 xlsx 时读 [需求字段规范](references/demand_spec.md)，自动解析后逐项核对；CSV 先整理为同一 JSON 配置。
2. 对本次明确接受的实例族映射规格；非标准规格要显式提供正确 `instance_type`，近似映射必须有用户确认，不能隐去差异。
3. 校验配置：数量和周期为正整数、磁盘容量有效、地域与可用区对应、折扣有限且在 0–1 内。未被确认的默认值先补齐，不发送询价。按实际配置调用官方价格接口；实例、磁盘和所需带宽缺价不得按 0 元计。
4. 逐行计算目录价、折扣价和小计，合计为逐行小计之和。记录询价时间、币种、地域、计费周期、目录价/折扣口径及不包含的费用。
5. 输出 xlsx 并核对输入行数、实例数量、磁盘类型、近似映射、折扣列和合计。报价只包含实际询价成功的范围；缺价项明确标为未报价。

在本技能目录运行：

```bash
# xlsx → JSON：参数须替换为本次已确认值，样例本身不表示默认
python3 scripts/parse_demand.py --input "需求表.xlsx" --output "资源清单.json" \
  --region ap-guangzhou --zone ap-guangzhou-6 --image img-6n21msk1 --discount 1
# 核对资源清单后批量询价
python3 scripts/build_quote.py --config "资源清单.json" --output "腾讯云资产报价.xlsx"
# 给已有报价表另存一个包含询价 sheet 的版本
python3 scripts/add_quote_sheet.py --input "源报价.xlsx" --output "报价_询价版.xlsx" \
  --region ap-guangzhou --zone ap-guangzhou-6 --image img-6n21msk1 --discount 1
```

需求解析器要求显式地域/区/镜像，默认折扣 1；非标准规格默认退出 2 并保留旧 JSON，不静默降档。已确认替代时用 `--accept-spec 16,64=16,32`，原始与替代规格/总量分别保留——这必须来自本次授权，不能为通过校验自行确认。批量报价遇未确认替代不发送该项询价。

单规格参数参考 `scripts/inquiry_one.py --help`，显式传地域、可用区、镜像、磁盘、带宽和周期。批量主脚本仅支持包年包月 1 个月；其他计费方式/周期不能套用该结果。

## 4. 输出与验证

腾讯云资产报价 xlsx，包含环境、用途、配置、系统盘、数据盘、数量、目录单价/小计、折扣系数、折扣单价/小计、备注及合计。附本次询价条件、时间、范围和未报价项；按需另出配置清单，敏感业务字段留占位。

COS、CLB、快照、NAT、数据库授权等附加费用不由 CVM 脚本自动覆盖；需求涉及则另用对应官方渠道询价并说明来源，否则明确列为未包含。**不以历史静态单价补成当前真实报价。**

## 5. 失败处理

授权失效、接口失败、价格缺失或配置不可售时分别报告，不填 0 元或猜价。`build_quote.py` 有未报价项时退出 2，把成功项、未报价项及已知小计写入 `<输出.xlsx>.partial.json`、`full_total` 为 null，**不生成本次完整 xlsx**。已有同名 xlsx 仍可能是旧结果，不能交付为本次成功。重试只处理未报价项，合并前核对配置、询价时间与周期；全部成功才核对全量合计。

单规格输出的 `period_months` / `unit_period_total` 是本次周期总价，只有周期为 1 才有 `unit_monthly_total`；不把 12 个月总价标为月价。追加 sheet 分支要求显式地域/区/镜像，默认折扣 1；配置行/映射/实例与所需带宽价格缺失或非有限数时退出 2，不以近似规格或 0 元补齐。只在全部询价通过后构建新 sheet 并临时保存、成功替换；失败保留原表及已有输出。折扣小计按每行目录小计折算，折扣合计为各行折扣小计之和。真正返回的数值 0 可作为接口价格，null / 布尔 / NaN 不可以；付费镜像与替代规格必须按本次确认范围询价。

## 6. 操作边界（铁律）

仅询价、计算和生成本地报价/配置文档，**不购买、创建或变更任何云资源**。已有表格默认另存；用户明确要求原文件追加时再写回。凭据不进入技能、配置 JSON、报价表或日志。

## 7. 配套资源

- `scripts/inquiry_one.py`：单规格询价；`scripts/build_quote.py`：标准 JSON 批量报价。
- `scripts/add_quote_sheet.py`：在工作簿追加询价 sheet，支持 `--output` 另存。
- `scripts/parse_demand.py`：需求表解析；`assets/sample_config.json` 与 `assets/sample_demand.xlsx`：结构样例，参数需核对。
- [需求字段规范](references/demand_spec.md)、[报价/配置输出样例](references/output_samples.md)、[配置表规范](references/provision_spec.md)。
- [询价接口说明](references/pricing_api.md)：接口参数与示例，使用时核对当前官方返回。
- [云原生数据库询价口径](references/native_db_pricing.md)：MySQL(`cdb DescribeDBPrice`) / Redis(`redis InquiryPriceCreateInstance`) 的架构映射、节点数→副本数、单位为「分」的坑与磁盘默认口径。
- [产物结构模板](templates/quote-review.md)：整理本次输出和核对项，模板不代表已执行或已验收。

### 数据解析说明

xlsx 使用已验证可导入的 openpyxl；询价调用 tccli 官方接口。工具类别不表示同名技能已安装——入口缺失时先报告缺项，不因历史别名自动安装或报成功。
