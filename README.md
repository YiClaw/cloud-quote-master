# Cloud Quote Master（云报价通）

![Python 3](https://img.shields.io/badge/Python-3.x-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Version](https://img.shields.io/badge/version-1.0.0-orange.svg)

> 把腾讯云资源配置变成可核对的报价表：目录价、折扣价、Excel 输出。
> **价格来自官方接口实时询价，不猜价、不套历史价、不填 0。**

姊妹技能：[cloud-health-check](https://github.com/YiClaw/cloud-health-check)（云体检师）负责采购后运营期的账单分析、健康巡检与运维文档；本技能负责采购前实时询价。采购前用报价通、运营后用体检师，首尾衔接但不合并。

## 它能做什么

| 输入 | 产出 |
|---|---|
| 单规格配置 | CVM 单价明细（目录价/带宽/周期） |
| 标准资源 JSON | 批量报价 xlsx（折扣列 + 合计 + 未报价清单） |
| xlsx 需求表 | 解析为资源 JSON → 批量报价 |
| 已有报价表 | 追加询价 sheet（另存，不写回原件） |
| 云原生数据库需求 | MySQL / Redis 询价口径与架构映射 |
| 报价后 | 开机器配置清单 xlsx |

核心不是"给出一张好看的表"，而是**让报价强度不超过询价证据强度**：

- 未确认折扣 → 只出目录价（`discount=1`），不套历史 0.x
- 缺价 / 接口失败 → 退出 2，写 `.partial.json`（`full_total=null`），不生成"完整"xlsx
- 非标准规格 → 阻断，须显式确认替代，不静默降档
- 磁盘口径、周期、镜像等按配置核对，不默认沿用历史值
- 只询价和生成本地文档，**不购买、不创建、不变更任何云资源**

## 前置条件（重要）

本技能**需要你自己的腾讯云账号**：

1. 安装 [`tccli`](https://github.com/TencentCloud/tencentcloud-cli)（`pip install tccli`）
2. 登录授权：`tccli auth login`（写 `~/.tccli/default.credential`，令牌会过期，失效时重新登录）
3. Python 3 + `openpyxl`（`pip install openpyxl`）

技能**不接收、不读取、不输出任何密钥或凭证内容**，只调用官方价格接口。没有登录授权时无法询价——这是设计使然，不是缺陷。价格以当次官方返回为准；仓库内的历史单价/镜像仅作字段定位参考，不作为现价。

## 安装

```bash
git clone https://github.com/YiClaw/cloud-quote-master.git
cp -R cloud-quote-master ~/.claude/skills/    # Claude Code
# 或按你所用 AI 助手的 skills 目录约定放置
```

## 用法

把资源需求导出为 xlsx/JSON，对 AI 说"帮我算这批腾讯云机器多少钱"，技能会先核对口径再询价。也可手动跑：

```bash
# 1. xlsx 需求表 → 资源 JSON（显式传本次确认的地域/区/镜像/折扣）
python3 scripts/parse_demand.py --input 需求表.xlsx --output 资源清单.json \
  --region ap-guangzhou --zone ap-guangzhou-6 --image <镜像ID> --discount 1

# 2. 核对 JSON 后批量询价出表
python3 scripts/build_quote.py --config 资源清单.json --output 报价表.xlsx

# 单规格快速询价
python3 scripts/inquiry_one.py --instance-type SA5.4XLARGE32 \
  --region ap-guangzhou --zone ap-guangzhou-6 --image <镜像ID> \
  --system-disk CLOUD_PREMIUM:100 --data-disk CLOUD_PREMIUM:100
```

输入契约见 [`references/demand_spec.md`](references/demand_spec.md)，数据库询价见 [`references/native_db_pricing.md`](references/native_db_pricing.md)。

### 输出与失败行为

- **成功**（exit 0）：`报价表.xlsx`，含目录单价/小计、折扣系数、折后单价/小计、备注与合计。
- **部分/全部失败**（exit 2）：不生成本次完整 xlsx，写 `<输出>.partial.json`——成功项、未报价项（含原因）、已知小计、`full_total: null`。重试只处理未报价项。已有同名旧文件不能当本次结果交付。

### 退出码

| 码 | 含义 |
|---|---|
| 0 | 全部询价成功 |
| 2 | 部分/全部失败，或无 tccli、配置非法、非标准规格未确认 |

## 测试说明（诚实边界）

仓库内脚本已做**离线部分真测**：

- `parse_demand.py`：真实解析样例 xlsx（6 类节点 / 26 台 / 640C-1280G），验证小盘取整、替代规格保留、折扣=1、无内部项目名残留——通过。
- `build_quote.py`：以 monkeypatch 假询价响应验证目录价/折扣计算、xlsx 结构、缺价 partial 分支（`full_total=null`、不生成完整表）、非法折扣拦截——11 项断言通过；全部 5 个脚本 `py_compile` 通过。
- **未做真实云询价**：那需要你的账号授权并会调用官方接口，本仓库不含凭证、也不伪造价格结果。首次使用前请用你自己的账号按上述命令验证一次。

## 文件结构

```
cloud-quote-master/
├── SKILL.md                       # 技能主文件（触发条件、步骤、铁律）
├── README.md                      # 本说明
├── LICENSE                        # MIT
├── assets/
│   ├── sample_config.json         # 结构样例（参数需核对）
│   └── sample_demand.xlsx         # 需求表样例（已脱敏）
├── references/
│   ├── demand_spec.md             # 需求字段规范
│   ├── pricing_api.md             # 询价接口说明（历史值仅定位参考）
│   ├── output_samples.md          # 输出结构样例
│   ├── provision_spec.md          # 配置表规范
│   └── native_db_pricing.md       # MySQL/Redis 询价口径
├── scripts/
│   ├── inquiry_one.py             # 单规格询价
│   ├── build_quote.py             # 批量报价
│   ├── add_quote_sheet.py         # 追加询价 sheet
│   ├── parse_demand.py            # 需求表解析
│   └── gen_provision.py           # 开机器配置清单
├── examples/                      # 成功/失败案例
└── templates/quote-review.md      # 产物核对模板
```

## 边界声明

- 不接收 AK/SK，凭证不进入技能、配置、报价表或日志
- 不购买、创建、变更任何云资源；只询价和生成本地文档
- 已有表格默认另存，用户明确要求才写回
- 附加费用（COS/CLB/快照/NAT/镜像授权等）不由 CVM 脚本覆盖，需另询价或列为未包含

## 作者

**YiClaw** — 云运维 / AIOps 实践者

_（AI 辅助创作，agent_created: true）_
