# hainan-pa-data

一个 MCP server：给做**海南公共管理实证研究**的人查免费数据源、避开口径坑、选实证方法、核学位成果要求、在开题前判断数据可得性。

面向海南大学 120400 公共管理学（学术型硕士）的四个方向：行政管理、社会保障、土地资源管理、应急管理。

**零第三方依赖**——本地版只用 Python 标准库，不需要 `pip install` 任何东西；远程版是 Cloudflare Worker，同样零依赖。
**三种用法**——本地 stdio、自己起 HTTP 服务、或部署到 Cloudflare Worker（免费、免运维，客户端什么都不用装）。

## 为什么做这个

海南的公共数据多数是「没去申请」而不是「没有」。省政府的法规政策文件库有 6000+ 份带效力状态的文件，数据开放平台有 3 万多个数据接口，统计年鉴 2014–2025 全部免费下载——但这些散在十几个网站里，没人整理过。

同时，公开数字里有不少口径陷阱：同一个 12345 热线满意率，官方渠道有两套数字；统计公报是初步数、定稿要看年鉴；有人把免费年鉴拆成压缩包卖钱；年鉴发过勘误但没几个人去看。

## 要求

- Python 3.9 及以上（用了 `from __future__ import annotations`，3.9 就能跑）
- 无需安装依赖
- 用远程 HTTP 版本的话，本机什么都不用装

## 安装：本地 stdio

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

## 安装：远程 HTTP（不用装 Python）

有些客户端只跑远程 server——**ChatGPT 网页版的连接器就是**，它不跑本地 stdio。
这时把 server 起在任意一台能访问的机器上，客户端填 URL 即可。

**启动**

```bash
# 只给本机用（默认，安全）
python server.py --http 8080

# 对外提供
python server.py --http 8080 --host 0.0.0.0

# 对外提供 + 只允许指定来源（DNS 重绑定防护）
python server.py --http 8080 --host 0.0.0.0 --allow-origin https://chatgpt.com
```

**端点**

| 路径 | 方法 | 说明 |
|---|---|---|
| `/mcp` | POST | MCP JSON-RPC 端点（Streamable HTTP） |
| `/mcp` | GET | 405（不提供服务端主动推送） |
| `/mcp` | DELETE | 结束会话 |
| `/healthz` | GET | 健康检查，返回版本与条目数 |

**客户端配置**

- **ChatGPT 网页版**：设置 → 连接器 → 新建自定义连接器，URL 填 `https://你的域名/mcp`（必须是 HTTPS）
- **Claude 网页版**：设置 → 连接器 → 添加自定义连接器，同样填 URL
- **其他支持远程 MCP 的客户端**：填 URL 即可，不需要 `command`/`args`

**部署要点**

- 服务本身只读、只返回公开信息，**没有内置鉴权**。放公网前自己加一层反向代理（Caddy / Nginx）做 HTTPS 和限流。
- 数据是静态 JSON，进程无状态，可以随便重启、可以多副本。
- 常驻运行建议用 systemd（Linux）或 NSSM / 计划任务（Windows）。
- 想省事的话，任何一台能跑 Python 的小机器都行：1 核 512M 就够。

**Caddy 最小配置**

```
mcp.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

## 安装：Cloudflare Worker（免费托管，推荐）

远程版用这个。数据是静态 JSON，Worker 无状态，所以**不需要服务器、不需要机器一直开机、也不需要自备域名**——部署完自动拿到一个 `https://hainan-pa-data.<你的账号子域名>.workers.dev/mcp`。

**方式一：连 GitHub 自动部署**

1. 登录 Cloudflare → Workers & Pages → Create → Import a repository，选这个仓库
2. 项目名填 `hainan-pa-data`，**构建命令留空**
3. 点 Deploy

之后每次 `git push` 自动重新构建部署，不用手动操作。免费版每月 3,000 build minutes、同时 1 个构建、单个上限 20 分钟。

**方式二：本地命令行**

```bash
npx wrangler login
npx wrangler deploy
```

**客户端配置**

| 客户端 | 怎么填 |
|---|---|
| Claude 网页版 / 手机 App | 设置 → 连接器 → 添加自定义连接器，填 `https://.../mcp`。Free 套餐只能加 1 个自定义连接器 |
| ChatGPT 网页版 | 设置 → 连接器 → 新建自定义连接器 |
| Codex / Claude Code / Cursor / VS Code | 这些本地客户端直接用 stdio 版更省事，见上文 |

**三个坑**

- **`workers.dev` 上有 Browser Integrity Check，关不掉。** 发默认库 User-Agent 的自动客户端（文档点名 Python `urllib` 的默认 UA）会在请求进到 Worker 之前收到 error 1010，Worker 日志里也看不到。让客户端发描述性的 User-Agent。
- **Cloudflare 保留改 `workers.dev` 子域名的权利**（条款原文是 "for any or no reason"），会尽量提前一周通知。要长期稳定的地址就绑自定义域名，域名的 nameserver 需托管在 Cloudflare。
- **没有内置鉴权。** 接口只读、只返回公开信息，但任何人都能调。要限制来源就取消 `wrangler.jsonc` 里 `ALLOWED_ORIGINS` 那段的注释。

**Worker 版和 Python 版是两份实现，数据共用。** 筛选、排序、匹配、打分和报错文案都在各自的代码里，改了一边忘另一边就会漂移——`worker/parity.mjs` 就是为这个准备的。

## 工具

| 工具 | 用途 |
|---|---|
| `list_topics` | 列出 5 个研究方向和每个方向下的数据源数量 |
| `find_data_sources` | 按方向 + 关键词 + **分析单位**查数据源 |
| `list_cities` | **19 个市县名单、官方经济圈分组、哪些源能下到市县** |
| `get_source` | 某个数据源的完整条目：字段清单、适用选题、注意事项、出处 |
| `list_pitfalls` | 口径坑：两套官方数字、初版与定稿混用、年鉴勘误、统计符号误读、样本过小、买数据的学术不端风险 |
| `get_degree_requirements` | 学位科研成果四条路径、附加条件、兜底评审路径 |
| `get_opening_report_rules` | 开题规范与模板下载、选题不得随意更改、学院「五关」标准 |
| `list_journals` | 公共管理方向 CSSCI（2025–2026）期刊，含本校学报 |
| `assess_feasibility` | **开题前的数据可得性预判** |
| `recommend_method` | **按问题类型 + 分析单位 + 是否分批实施推荐实证方法** |
| `get_method` | 某个方法的完整条目：前提假设、常见失败原因、不适用情形、海南提醒、软件命令 |
| `diagnose_insignificance` | **结果不显著怎么查、怎么写**：六步排查、禁止动作、合规表述 |

`assess_feasibility` 是核心：给出想测的变量和期望的分析单位，它返回能支撑的数据源、粒度不匹配的数据源、相关口径坑，以及**明确拿不到的部分**。

例如问「个体满意度 + 分析单位=个体」，它会直接告诉你：目录里没有任何微观数据源，个体层面只有自己发问卷或正式申请两条路——如果这是核心变量，现在就该重新考虑选题。这比开题答辩被问「数据在哪」要好。

## 市县级数据

16 个数据源里有 11 个能下到市县或更细。做市县面板前先调 `list_cities`。

**19 个市、县、自治县**：海口、三亚、三沙、儋州、五指山、琼海、文昌、万宁、东方、定安、屯昌、澄迈、临高、白沙、昌江、乐东、陵水、保亭、琼中。

**官方经济圈分组**（出自统计公报注释，可直接当区域变量）

| 分组 | 成员 |
|---|---|
| 海口经济圈 | 海口、澄迈、文昌、定安、屯昌 |
| 三亚经济圈 | 三亚、陵水、乐东、保亭 |
| 儋洋经济圈 | 儋州（含洋浦经济开发区） |
| 滨海城市带 | 海口、文昌、琼海、万宁、东方、昌江、儋州、临高、澄迈 |
| 中部生态保育区 | 五指山、保亭、琼中、白沙 |

**能下到市县的源**

| 数据源 | 粒度 | 关键提醒 |
|---|---|---|
| 分市县常住人口主要数据 | 19 市县 × 分年龄组 | 来自 1% 人口抽样调查，小市县抽样误差大 |
| 三亚市统计局 | 全市 + **各区** | 年鉴会修订往年数，跨版本拼面板要核对 |
| 海口市统计数据 | 全市 + **各区** | GDP 有「含农垦」「不含农垦」两套口径 |
| 海南省统计局普查数据 | 省级，部分分区域 | **年鉴发过勘误，用前必查** |
| 各市县财政预决算 | 市县 + 部门 + 乡镇 | 无统一入口，19 个网站逐个抓 |
| 各市县 12345 分平台 | 市县级 | 藏在各市政府信息公开年报里 |
| 海南自贸港营商环境评价指标体系 | 市县 61 项 / 园区 37 项 / 省级全部 | 三层指标集不同，不能跨层比得分 |
| 营商环境监测报告与第三方评估 | 省级 + 市县梯队 | 同一城市在不同评估体系排名差异大 |

**两个容易踩的坑**

- **三沙市**数据大量缺失，且不在任何经济圈分组内。常见做法是 18 市县做基准回归、19 市县做稳健性检验。
- **儋州市**数据包含洋浦经济开发区，而洋浦是自贸港重点园区，产业结构与儋州本地差异很大。

## 方法库

16 个方法，按「什么时候该用、什么时候会废」写，不是软件操作手册。每条含：适用问题、需要的数据条件、样本量下限、前提假设、常见失败原因、不适用情形、海南特定提醒、软件命令、出处。

7 类研究问题：政策效应评估（因果识别）、影响因素与相关关系、描述现状、指数构建与综合评价、政策文本量化、作用机制与渠道、定性案例。

**最要紧的一条**：政策分批实施时，双向固定效应（TWFE）不能作为唯一结论。它是若干 2×2 比较的加权平均，其中包含「已处理组当对照组」的禁止比较，处理效应异质时可能给出误导性的量级甚至符号相反的估计。`recommend_method` 传 `staggered_treatment=true` 会直接警告这一点。

**一个对「结果不显著」很关键的实证发现**：Chiu 等（2026）重分析了 49 篇已发表的面板研究，换成异质性稳健估计量后，「不再拒绝零假设」的研究从 TWFE 下的 1 篇升到 12 篇。主要原因不是 TWFE 点估计有偏，而是异质性稳健估计量的标准误更宽——同样的数据跨不过显著性门槛。所以「换成 CS/SA 后不显著了」不是算错，是更诚实的推断。

**机制检验按江艇（2022）的建议写**：只考察 X→M，不照搬心理学的逐步法。江艇原文指出，中介效应检验的适用前提是识别 X→M 和 M→Y 的因果关系都比较容易，而观测性数据里两条都成立的情况很少。

## 不显著了怎么办

`diagnose_insignificance` 返回六步排查清单，顺序不要跳：

1. 确认代码、数据和变量没有基础错误
2. 回到研究设计与样本形成过程
3. 检查模型假设与分析选择
4. 看效应大小和置信区间，而不是只看 P 值
5. 区分「不支持假设」与「证明没有效应」
6. 区分验证性与探索性分析

同时给出 7 条禁止动作（删掉让结果不显著的样本、无依据换变量、跑一堆模型只报显著的等）、三种证据状态各自的写法、合规表述模板和统计功效要点。

## 试试看

装好之后可以直接问 AI：

- 「海南做政策文本量化有哪些免费数据？」
- 「我要测市县政务服务效能，数据拿得到吗？」
- 「海南 19 个市县怎么分组？」
- 「12345 热线的满意率能直接引用吗？」
- 「海南大学公共管理硕士毕业要发什么级别的论文？」
- 「政策是分批落地的，我该用什么方法？」
- 「我想做市县面板，19 个市县够跑固定效应吗？」
- 「回归结果不显著，是不是样本太少了？」
- 「机制检验怎么做才算规范？」

## 数据从哪来

`data/` 下六个 JSON，每条记录都带 `evidence_url`（原始出处）和 `verified`（核验日期）：

- `sources.json` — 16 个数据源 + 19 个市县与经济圈分组
- `pitfalls.json` — 23 条口径坑
- `requirements.json` — 培养单位、学位要求、开题规范
- `journals.json` — CSSCI 期刊
- `methods.json` — 16 个实证方法 + 期刊报告要求
- `diagnostics.json` — 不显著六步排查、禁止动作、合规表述

**所有数字都会过期。** 政策文件库的条数、开放平台的数据集数、12345 的年度办件量，官方随时在更新。引用前必须回到 `evidence_url` 核验。方法规范同样会随学界共识变化——交叠 DID 这一波方法更替就发生在最近五年内。

## 目录结构

```
hainan-pa-data/
├── server.py          # 本地版 MCP server（stdio + Streamable HTTP，零依赖）
├── data/              # 六个 JSON 数据文件（两个实现共用）
├── worker/
│   ├── src/index.js   # Cloudflare Worker 版入口（零依赖）
│   ├── test.mjs       # Worker 版自检，100 项
│   └── parity.mjs     # Worker 与 Python 版的一致性对照
├── wrangler.jsonc     # Cloudflare 部署配置
├── package.json       # 只为 npm 脚本，零依赖
├── README.md
├── LICENSE
└── .gitignore
```

## 自检

```bash
# 本地版（Python）
python server.py --selftest

# 远程版（Cloudflare Worker，不需要装 wrangler）
node worker/test.mjs

# 两个实现的输出是否一致（需要 Python）
node worker/parity.mjs
```

**本地版 88 项**：JSON 能加载、结构完整、id 无重复、字段齐全、`related_topics` 指向已定义方向、`unit_levels` 取值合法、市县名单 19 个且无重复、经济圈成员都在名单内、方法库的前提问答类型都指向已定义类型、六步排查序号连续、12 个工具已注册、关键行为符合预期（未知工具报错、个体层面触发警告、中文长词能匹配、市县筛选正确、分批实施触发 TWFE 警告、不传参数也能返回六步），以及 **HTTP 端到端**（起临时端口真发 initialize / tools/list / tools/call / 批量请求 / 只含通知的 202）。

**Worker 版 100 项**：同样覆盖上面这些，另外加了 `fetch` 处理器的端到端（healthz、Origin 白名单、405 / 204 / 404 / 400）和 CPU 预算实测——本机最慢的工具是 `assess_feasibility` 约 0.16 ms，离免费版每请求 10 ms 的预算有两个数量级的余量（Workers 的 CPU 通常比桌面慢，但仍很宽裕）。打包后 242 KB / gzip 57 KB。

**一致性对照 42 个用例**：对同一组输入分别调两边的 12 个工具，逐字比较输出，含各类报错文案。

## 怎么加一个数据源

编辑 `data/sources.json`，在 `sources` 数组里加一项，必填：

- `id` — 唯一标识
- `name` / `provider` / `url`
- `access` / `cost` / `granularity` / `time_span`
- `unit_levels` — 分析单位，取值 `individual` / `household` / `firm` / `city-county` / `district` / `province` / `document` / `mixed`
- `related_topics` — 指向 `topics` 里已定义的 id
- `evidence_url` / `verified` — **出处和核验日期，不填自检会失败**

加完跑一遍 `python server.py --selftest`。

## 局限

- 只收**免费、公开、可核验**的数据源。付费数据库（CSMAR、CNRDS、WIND）和来源不明的二手数据包不在其中——后者是学术不端风险，不只是质量问题。
- 是静态目录，不联网抓取。判断「能不能拿到」时，它给的是基于目录的推断，不等于数据一定拿得到；有条件开放类数据由数源单位审核。
- 市县财政预决算和 12345 分平台数据都没有统一入口，采集成本要算进开题的技术路线。
- 营商环境评价指标体系的总表在商业文库流传，官方原文需向省营商环境建设厅索取，引用定义前务必取得官方版本。
- 学位成果要求出自 2019 年修订版，学校 2024 年已启动修订。**务必向学院研究生办确认现行版本。**
- 方法库是通用方法学规范，不是某个期刊的投稿要求。`methods.json` 里的报告要求出自《广东财经大学学报》一家，投稿前必须读目标期刊当期的投稿须知。
- 样本量下限是经验判断，不是硬阈值。同一方法在不同数据生成过程下功效差别很大，最终要自己跑功效分析。

## License

MIT
