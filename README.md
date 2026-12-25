# hainan-pa-data

一个 MCP server：给做**海南公共管理实证研究**的人查免费数据源、避开口径坑、核学位成果要求、在开题前判断数据可得性。

面向海南大学 120400 公共管理学（学术型硕士）的四个方向：行政管理、社会保障、土地资源管理、应急管理。

**零第三方依赖**——只用 Python 标准库，不需要 `pip install` 任何东西。

## 为什么做这个

海南的公共数据多数是「没去申请」而不是「没有」。省政府的法规政策文件库有 6000+ 份带效力状态的文件，数据开放平台有 3 万多个数据接口，统计年鉴 2014–2025 全部免费下载——但这些散在十几个网站里，没人整理过。

同时，公开数字里有不少口径陷阱：同一个 12345 热线满意率，官方渠道有两套数字；统计公报是初步数、定稿要看年鉴；有人把免费年鉴拆成压缩包卖钱。

## 要求

- Python 3.9 及以上（用了 `from __future__ import annotations`，3.9 就能跑）
- 无需安装依赖

## 安装

把仓库克隆到本地，记下 `server.py` 的绝对路径。

**Codex**（`~/.codex/config.toml`）

```toml
[mcp_servers.hainan-pa-data]
command = "python"
args = ["C:/path/to/hainan-pa-data/server.py"]
```

**Claude Code**

```bash
claude mcp add hainan-pa-data -- python C:/path/to/hainan-pa-data/server.py
```

**Claude Desktop**（`claude_desktop_config.json`）

```json
{
  "mcpServers": {
    "hainan-pa-data": {
      "command": "python",
      "args": ["C:/path/to/hainan-pa-data/server.py"]
    }
  }
}
```

**Cursor**（`~/.cursor/mcp.json`）和 **VS Code**（`.vscode/mcp.json`）用同样的 JSON 结构。

**Gemini CLI / Zed / Devin** 各自有 MCP 配置文件，填法相同。

> Windows 上如果 `python` 不在 PATH 里，换成 `py` 或 python.exe 的完整路径。

## 工具

| 工具 | 用途 |
|---|---|
| `list_topics` | 列出 5 个研究方向和每个方向下的数据源数量 |
| `find_data_sources` | 按方向 + 关键词查数据源，返回粒度、时间跨度、获取方式 |
| `get_source` | 某个数据源的完整条目：字段清单、适用选题、注意事项、出处 |
| `list_pitfalls` | 口径坑：两套官方数字、初版与定稿混用、统计符号误读、样本过小、买数据的学术不端风险 |
| `get_degree_requirements` | 学位科研成果四条路径、附加条件、兜底评审路径 |
| `get_opening_report_rules` | 开题规范与模板下载、选题不得随意更改、学院「五关」标准 |
| `list_journals` | 公共管理方向 CSSCI（2025–2026）期刊，含本校学报 |
| `assess_feasibility` | **开题前的数据可得性预判** |

`assess_feasibility` 是核心：给出想测的变量和期望的分析单位，它返回能支撑的数据源、粒度不匹配的数据源、相关口径坑，以及**明确拿不到的部分**。

例如问「个体满意度 + 分析单位=个体」，它会直接告诉你：目录里没有任何微观数据源，个体层面只有自己发问卷或正式申请两条路——如果这是核心变量，现在就该重新考虑选题。这比开题答辩被问「数据在哪」要好。

## 试试看

装好之后可以直接问 AI：

- 「海南做政策文本量化有哪些免费数据？」
- 「我要测市县政务服务效能，数据拿得到吗？」
- 「12345 热线的满意率能直接引用吗？」
- 「海南大学公共管理硕士毕业要发什么级别的论文？」

## 数据从哪来

`data/` 下四个 JSON，每条记录都带 `evidence_url`（原始出处）和 `verified`（核验日期）：

- `sources.json` — 8 个数据源
- `pitfalls.json` — 15 条口径坑
- `requirements.json` — 培养单位、学位要求、开题规范
- `journals.json` — CSSCI 期刊

**所有数字都会过期。** 政策文件库的条数、开放平台的数据集数、12345 的年度办件量，官方随时在更新。引用前必须回到 `evidence_url` 核验。

## 目录结构

```
hainan-pa-data/
├── server.py          # MCP server 本体（stdio，零依赖）
├── data/              # 四个 JSON 数据文件
├── README.md
├── LICENSE
└── .gitignore
```

## 自检

```bash
python server.py --selftest
```

会校验 JSON 能加载、结构完整、字段无重复、8 个工具已注册、几个关键行为符合预期（未知工具报错、个体层面触发警告、中文长词能匹配）。

## 怎么加一个数据源

编辑 `data/sources.json`，在 `sources` 数组里加一项，必填：

- `id` — 唯一标识
- `name` / `provider` / `url`
- `access` / `cost` / `granularity` / `time_span`
- `unit_levels` — 分析单位，取值 `individual` / `household` / `firm` / `city-county` / `province` / `document` / `mixed`
- `related_topics` — 指向 `topics` 里已定义的 id
- `evidence_url` / `verified` — **出处和核验日期，不填自检会失败**

加完跑一遍 `python server.py --selftest`。

## 局限

- 只收**免费、公开、可核验**的数据源。付费数据库（CSMAR、CNRDS、WIND）和来源不明的二手数据包不在其中——后者是学术不端风险，不只是质量问题。
- 是静态目录，不联网抓取。判断「能不能拿到」时，它给的是基于目录的推断，不等于数据一定拿得到；有条件开放类数据由数源单位审核。
- 学位成果要求出自 2019 年修订版，学校 2024 年已启动修订。**务必向学院研究生办确认现行版本。**

## License

MIT
