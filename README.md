# hainan-pa-data

**English** | [简体中文](README.zh-CN.md)

An MCP server for finding data sources for empirical public administration research, checking statistical definitions, choosing a method, and judging whether the data is actually obtainable.

Anchored on Hainan, but it also catalogues **national and international** sources — because Hainan's own public data stops at the city/county macro level. Individual-, household- and firm-level data can only come from national surveys and cross-country databases.

**Zero third-party dependencies** — the local build uses only the Python standard library, no `pip install`; the remote build is a Cloudflare Worker, also dependency-free.
**Three ways to run it** — local stdio, self-hosted HTTP, or deployed to Cloudflare Workers (free, no ops, nothing for the client to install).

## Why this exists

Most of Hainan's public data is "never requested" rather than "does not exist". The provincial government's law and policy library holds 6,000+ documents with validity status; the open data platform exposes 30,000+ data interfaces; the statistical yearbook 2014–2025 is free to download. But all of it is scattered across a dozen sites and nobody has ever indexed it.

Meanwhile the published numbers are full of definition traps. The same 12345 hotline satisfaction rate has two official figures depending on the channel. Statistical bulletins are preliminary — the final numbers are in the yearbook. Some people repackage the free yearbook PDFs and sell them. The yearbook has issued errata that almost nobody reads.

**And there is a far more expensive trap: picking the wrong national survey.** Among the big micro surveys, CFPS, CHARLS and CLDS explicitly do not cover Hainan. Choose your data first, get through proposal, and only then discover it is unusable — that costs weeks. This catalogue has checked every survey's provincial coverage, sampling design, release granularity, application process and hard constraints.

## Requirements

- Python 3.9 or newer (uses `from __future__ import annotations`)
- No dependencies to install
- With the remote HTTP build, nothing at all to install locally

## Install: local stdio

**With Node.js 22+ (no clone):**

```bash
claude mcp add hainan-pa-data -- npx -y hainan-pa-data
```

Any stdio MCP client can use `command = "npx"`, `args = ["-y", "hainan-pa-data"]`.

**With Python (clone the repo):** note the absolute path to `server.py`.

**Codex** (`~/.codex/config.toml`)

```toml
[mcp_servers.hainan-pa-data]
command = "python"
args = ["C:/path/to/hainan-pa-data/server.py"]
```

**Claude Code**

```bash
claude mcp add hainan-pa-data -- python C:/path/to/hainan-pa-data/server.py
```

**Claude Desktop** (`claude_desktop_config.json`)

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

**Cursor** (`~/.cursor/mcp.json`) and **VS Code** (`.vscode/mcp.json`) use the same JSON shape.

**Gemini CLI / Zed / Devin** each have their own MCP config file; the fields are the same.

> On Windows, if `python` is not on PATH, use `py` or the full path to python.exe.

## Install: remote HTTP (no Python needed)

Some clients only run remote servers — **the ChatGPT web connector is one**, it will not run local stdio. In that case run the server on any reachable machine and give the client a URL.

**Start it**

```bash
# local only (default, safe)
python server.py --http 8080

# exposed publicly
python server.py --http 8080 --host 0.0.0.0

# exposed publicly + restricted to specific origins (DNS rebinding protection)
python server.py --http 8080 --host 0.0.0.0 --allow-origin https://chatgpt.com
```

**Endpoints**

| Path | Method | Notes |
|---|---|---|
| `/mcp` | POST | MCP JSON-RPC endpoint (Streamable HTTP) |
| `/mcp` | GET | 405 (no server-initiated push) |
| `/mcp` | DELETE | End session |
| `/healthz` | GET | Health check, returns version and entry counts |

**Client config**

- **ChatGPT web**: Settings → Connectors → create a custom connector, URL `https://your-domain/mcp` (must be HTTPS)
- **Claude web**: Settings → Connectors → add a custom connector, same URL
- **Other remote-MCP clients**: just the URL, no `command`/`args`

**Deployment notes**

- The service is read-only and only returns public information, but it has **no built-in auth**. Put a reverse proxy (Caddy / Nginx) in front for HTTPS and rate limiting before exposing it.
- The data is static JSON and the process is stateless — restart freely, run multiple replicas.
- For long-running use, systemd (Linux) or NSSM / Task Scheduler (Windows).
- If you want the easy path, any small box that runs Python will do: 1 core / 512M is enough.

**Minimal Caddy config**

```
mcp.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

## Install: Cloudflare Worker (free hosting, recommended)

This is what the remote build uses. The data is static JSON and the Worker is stateless, so there is **no server, no machine that has to stay on, and no domain of your own** — you get a `https://hainan-pa-data.<your-account-subdomain>.workers.dev/mcp` as soon as it deploys.

Deploy your own and use the `workers.dev` URL Cloudflare gives you (or bind a custom domain). The endpoint is read-only and returns only public information, but it has no built-in auth — treat the URL as yours to share or not.

**Option 1: connect GitHub for automatic deploys**

1. Cloudflare → Workers & Pages → Create → Import a repository, pick this repo
2. Project name `hainan-pa-data`, **leave the build command empty**
3. Deploy

After that every `git push` rebuilds and redeploys automatically. The free tier gives 3,000 build minutes a month, 1 concurrent build, 20 minutes per build.

**Option 2: local CLI**

```bash
npx wrangler login
npx wrangler deploy
```

**Client config**

| Client | How to fill it in |
|---|---|
| Claude web / mobile app | Settings → Connectors → add custom connector, URL `https://.../mcp`. The Free plan allows only 1 custom connector |
| ChatGPT web | Settings → Connectors → create custom connector |
| Codex / Claude Code / Cursor / VS Code | The stdio build is simpler for these local clients, see above |

**Three gotchas**

- **`workers.dev` runs Browser Integrity Check and it cannot be turned off.** Thirteen User-Agents were tested against the live endpoint: **only `Python-urllib/3.13` is blocked** (HTTP 403, `error code: 1010`, the request never reaches the Worker logs). `python-requests`, `httpx`, `curl`, `wget`, `Go-http-client`, `node`, `undici`, an empty UA and browser UAs all return 200. MCP clients are built on a browser or Node runtime, so they will not hit this; only hand-written Python using `urllib.request` will. Switch to `requests` / `httpx`, or set an explicit User-Agent.
- **Cloudflare reserves the right to change `workers.dev` subdomains** (the terms say "for any or no reason"), with about a week's notice where possible. Bind a custom domain if you need a stable address long-term; the domain's nameservers must be hosted at Cloudflare.
- **No built-in auth.** The endpoint is read-only and returns only public information, but anyone can call it. To restrict origins, uncomment the `ALLOWED_ORIGINS` block in `wrangler.jsonc`.

**The Worker build and the Python build are two implementations sharing one dataset.** Filtering, sorting, matching, scoring and error text all live in each side's own code, so changing one and forgetting the other makes them drift — that is what `worker/parity.mjs` is for.

## Tools

| Tool | What it does |
|---|---|
| `list_topics` | List the 6 research directions and how many sources sit under each |
| `find_data_sources` | Search by direction + keyword + **unit of analysis** + **scope** (Hainan / national / international) |
| `list_cities` | **The 19 cities and counties, the official economic-circle groupings, and which sources actually reach city/county level** |
| `get_source` | One source in full: field list, suitable topics, caveats, provenance |
| `list_pitfalls` | Definition traps: two official figures for one indicator, preliminary vs final numbers, yearbook errata, misread statistical symbols, samples too small, unverifiable resold data packages |
| `list_journals` | CSSCI (2025–2026) journals in public administration with submission requirements |
| `assess_feasibility` | **Judge data availability before you write the proposal** |
| `recommend_method` | **Recommend an empirical method by question type + unit of analysis + whether treatment is staggered** |
| `get_method` | One method in full: assumptions, common failure modes, when not to use it, Hainan-specific notes, software commands |
| `diagnose_insignificance` | **What to check and how to write it up when results are insignificant**: six-step checklist, forbidden moves, compliant phrasing |

`assess_feasibility` is the core. Give it the variables you want to measure and the unit of analysis you hope for, and it returns the sources that can support it, the sources whose granularity does not match, the relevant definition traps, and **what you plainly cannot get**.

Ask it "individual satisfaction + unit_of_analysis=individual" and it tells you: Hainan has no public individual-level source; the national surveys are the only option, but CFPS, CHARLS and CLDS explicitly exclude Hainan, and the rest release only province-level data with no sub-provincial geography — so a Hainan city/county panel is not possible. If that is your core variable, change the topic now or move to a macro-level design. That is a much better place to find out than at the proposal defence when someone asks "where is the data".

## City and county data

33 of the 120 sources reach city/county level or finer (23 Hainan local, 8 national, 2 international). Call `list_cities` before building a city/county panel.

**The 19 cities, counties and autonomous counties**: 海口、三亚、三沙、儋州、五指山、琼海、文昌、万宁、东方、定安、屯昌、澄迈、临高、白沙、昌江、乐东、陵水、保亭、琼中.

**Official economic-circle groupings** (from the statistical bulletin footnotes; usable directly as a regional variable)

| Grouping | Members |
|---|---|
| 海口经济圈 | 海口、澄迈、文昌、定安、屯昌 |
| 三亚经济圈 | 三亚、陵水、乐东、保亭 |
| 儋洋经济圈 | 儋州（含洋浦经济开发区） |
| 滨海城市带 | 海口、文昌、琼海、万宁、东方、昌江、儋州、临高、澄迈 |
| 中部生态保育区 | 五指山、保亭、琼中、白沙 |

**Sources that reach city/county level**

| Source | Granularity | Key caveat |
|---|---|---|
| 分市县常住人口主要数据 | 19 cities/counties × age group | From the 1% population sample survey; sampling error is large for small counties |
| 三亚市统计局 | Whole city + **each district** | The yearbook revises prior-year figures; reconcile before splicing panels across editions |
| 海口市统计数据 | Whole city + **each district** | GDP comes in two definitions, "including 农垦" and "excluding 农垦" |
| 海南省统计局普查数据 | Province, partly by region | **The yearbook has issued errata — check before use** |
| 各市县财政预决算 | City/county + department + township | No unified entry point; 19 separate websites to scrape |
| 各市县 12345 分平台 | City/county level | Buried inside each government's annual information-disclosure report |
| 海南自贸港营商环境评价指标体系 | 61 indicators at city/county / 37 at park / all at province | Three different indicator sets; scores are not comparable across levels |
| 营商环境监测报告与第三方评估 | Province + city/county tiers | The same city ranks very differently under different evaluation systems |
| 海南省财政厅财政收支与预决算 | Mostly province; monthly reports split provincial from city/county | **"总收入" and "地方一般公共预算收入" are not the same magnitude**; monthly figures are flash estimates |
| 海南省政府采购网（智慧云平台） | Per-announcement; purchaser reaches city/county and township | No bulk download; procurement intentions and formal notices double-count |
| 海南省生态环境厅环境质量监测 | A monthly city/county panel can be constructed | **The monthly report is a PDF, not a data table**; the homepage live AQI table covers only 13 cities/counties |
| 海南法院系统数据公开 | Court level and case-type statistical tables | **Only 海口中院 publishes specialised caseload tables**; the other courts do not |
| 国家数据 data.stats.gov.cn | 31 provinces + major cities | The "地区数据" section; registration required; annual data updates in three batches |
| 中国县域统计年鉴 | 2,000+ counties nationwide | **Print only, no free official electronic edition**; blank cells have three different meanings |
| 中国政府采购网 | Per-announcement, with administrative region | **The data interface is not open to researchers**; requires an official letter |
| 中国「类 DMSP-OLS」1km 夜间灯光 | 1km raster, aggregatable to city/county | Cross-sensor harmonised for 1992–2024 |
| EOG 夜间灯光（VIIRS / DMSP） | 15 arc-second raster | Monthly composites do not filter transient light sources; 0 does not mean no light |
| 海南省政府数据统一开放平台 | Dataset / API level, partly to city/county | Conditionally-open datasets need the data owner's review — do not assume availability at proposal stage |
| 海南统计年鉴（2014–2025） | Province + 19 cities/counties (some indicators) | **"空格", "#" and "N/A" mean three different things**; people sell the PDFs repackaged online — do not buy them |
| 海南 12345 政务服务便民热线 | Mostly province aggregates, partly to city/county | **Satisfaction rate and resolution rate each have two official figures**; go back to the original report before citing |
| 海南省自然资源和规划厅 | Per-announcement, down to city/county; statistics column is province-only | Land conveyances are published per city/county, so a 19-unit panel means collecting and aggregating them yourself; the 统计数据 column holds only 5 issues of province totals, and its URL dates are migration dates |
| 海南省住房和城乡建设厅 | **18 cities/counties + 洋浦经济开发区**, plus a 2020–2024 province series | **Every table is a rendered image**, so figures must be OCR'd and checked cell by cell; in table 25-4 the natural-gas population cells for the province total and 海口市 show as `######`, a masked value not zero; the volume year equals the data year here, the opposite of the NHC yearbook |
| 海南省统计局数据发布与解读专栏 | Province, some topics to city/county | These are commentary articles, not original statistical reports; figures carry an "as of year-end" qualifier |
| 海南统计月报（月度数据） | Province + **19 cities/counties**, monthly | **Columns are not fixed**: city/county GDP, GDP growth and retail sales appear only in quarter-end issues; it is a PDF, not a data table |
| 海南自贸港重点园区统计 | **13 parks**, quarterly and annual | **Park revenue is dominated by wholesale trade** — Q1–Q3 2026 was -18.0% year on year, but the decline narrows by 14 points once wholesale is excluded |
| 全国公共资源交易平台 | Per-announcement, with project region codes | **The "交易公开" section only holds the last 6 months**; for a historical panel use the "数据服务" section |
| 中科院 RESDC 资源环境科学与数据平台 | 1km raster + province / city-county summary tables | **Free registration allows only 3 downloads a day**; a panel means many days or a paid plan |
| CSMAR（国泰安） | Firm / individual / region level | **Institutional subscription, individuals cannot buy**; annual fee CNY 50,000–485,000 |
| CNRDS 中国研究数据服务平台 | Firm / individual / region level | **University trials give only 3 years of history or 20% of a cross-section library**; results from trial data cannot be the final conclusion |
| UN E-Government Survey（LOSI 地方在线服务指数） | City level, but **one city per country** — for China, Shanghai only | LOSI assesses the most populous city in each of the 193 UN member states, so China is a single observation (Shanghai, 0.8646 in 2024); **it cannot support a Chinese city panel or a Hainan-versus-domestic-cities comparison** |
| 海南省旅文厅旅游统计（月度） | Province + **19 cities/counties**, monthly | **Units differ inside one table**: province figures are 万人次, the city/county inbound-overnight column is 人次; 「游客总花费」 replaced 「旅游总收入」 in 2025 with the same caliber but a different name |
| 海口海关「本关统计」（月度） | Province + **city/county** trade totals, monthly, plus duty-free sales | Customs caliber, not the statistics bureau's; the by-city/county breakdown may follow 海关统计经济区域 rather than administrative divisions — download the xls and check the region codes before merging |
| 海南省水务厅水资源公报 | Province + **18 cities/counties** (tables 6–9), plus 19 administrative partitions incl. 三沙 in tables 1–3 | **Tables 6–9 have no 三沙** while tables 1–3 do, so a 19-unit panel leaves 三沙 blank on every water-use measure; **seawater (40.64 亿m³ in 2023, against a 45.58 亿m³ use total) is excluded from both supply and use**, so omitting it badly understates Hainan's intake; administrative-partition rainfall is a **Thiessen-polygon** estimate, not a station average; the 2024 bulletin exists and is cited by city/county finance reports but is **not posted** on the department's site |

**Two easy traps**

- **三沙市** is largely missing and belongs to no economic-circle grouping. The common approach is 18 units for the baseline regression and 19 for the robustness check.
- **儋州市** figures include 洋浦经济开发区, which is a free-trade-port key park whose industrial structure differs sharply from the rest of 儋州.

## National and international sources

Hainan's local public data stops at the city/county macro level. Individual-, household- and firm-level data has to come from national surveys, and **of the twelve micro surveys, five explicitly exclude Hainan, one lists Hainan but has no sampling point there, two have never published their province list, and one says it covers Hainan in its data paper while the datasets actually released do not**:

| Survey | Covers Hainan | Evidence |
|---|---|---|
| CSS 中国社会状况综合调查 | Yes | 31 provincial units, 156 districts/counties, 624 villages/communities |
| CGSS 中国综合社会调查 | Yes | The 2023 telephone round covered 31 provinces |
| CHFS 中国家庭金融调查 | Yes, from 2013 | The 2011 baseline covered 25 provinces excluding Hainan; expanded to 29 in 2013 |
| CFPS 中国家庭追踪调查 | **No** | Baseline 25 provinces, excluding Hainan, Xinjiang, Tibet, Qinghai, Inner Mongolia and Ningxia |
| CHARLS 中国健康与养老追踪调查 | **No** | 28 provinces, excluding Hainan, Tibet and Ningxia |
| CLDS 中国劳动力动态调查 | **No** | The 2016 round states "except Hong Kong/Macau/Taiwan, Tibet and Hainan" |
| CHNS 中国健康与营养调查 | **No** (CHNS definition) | The official Study Population page lists 15 provinces, excluding Hainan and Hebei; the coverage that includes Hainan is the China CDC side's CHNCS cohort (16–17 provinces per papers). The two definitions are not interchangeable |
| CMDS 全国流动人口动态监测调查 | Nominally yes, unverified | Official scope is "31 provinces + Xinjiang Production and Construction Corps", but sampling is destination-weighted, not equal-probability by province; 1,527,650 respondents across 2009–2018 |
| CEPS 中国教育追踪调查 | Not established | The sampling frame is documented (15 of 2,870 counties nationwide, 3 of 18 in Shanghai, 10 of the 107 high-inflow counties) but the province list for the 28 sampled counties has never been published |
| CHIP 中国家庭收入项目 | **No** | None of the seven rounds (1988–2023) includes Hainan |
| CLHLS 中国老年健康影响因素跟踪调查 | Listed, no sampling point | The 23-province list includes Hainan, but sampling points were drawn in only 22 provinces (excluding Hainan); Hainan joined as the 23rd in waves 5, 6 and 7 |
| CNHS 中国国民健康调查 | **Paper says yes, released data says no** | The IJE Data Resource Profile lists 11 provinces including Hainan (2012–2017, 53,895 respondents, 10 ethnic groups), but the 7 provincial datasets the National Population Health Data Center actually released in 2026-10 are 陕西、江苏、吉林、广东、天津、辽宁、安徽 — none of them Hainan. They are two different projects |

**The last two (CMDS, CEPS) have to be asked about directly.** CEPS has published only the sampling-frame structure, never the province list for its 28 sampled counties; CMDS nominally covers Hainan but samples by destination weight, not equal probability by province. Phrases like "nationwide coverage" are not evidence. CMDS requires institutional approval plus a signed data-use agreement; CEPS treats sub-provincial geography as restricted data. Neither timeline is controllable. **CMDS stops at 2018** — there are no later waves, so do not design a "2009–2024" panel.

**CNHS has the strictest access terms of any survey here.** Applications are limited to Chinese institutions and citizens, use is confined to research and teaching inside China, **any commercial use and any international collaboration are prohibited**, and after review you work through a "data available, not downloadable" remote analysis platform. So it cannot enter an international project and cannot be merged at individual level with other micro data — the model has to be run once, correctly.

**There is also an unconventional route: the NBS microdata lab.** The 5th, 6th and 7th national population censuses, the 2015 1% sample survey, the household income/expenditure survey and the above-scale industrial enterprise finance survey are all in there, with 16 dataset classes opened in 5 batches. Eligibility includes "Double First-Class" universities and Ministry of Education–affiliated universities, and institutional registration only has to be done once through any one lab. But **use is on-site by appointment**, interim output taken out is capped at 5 pages in principle, non-established researchers need a recommendation signed by a professor at associate-senior rank or above with the expert's institution stamp, a public-interest statement is mandatory, and the final output has to pass review before publication. Budget the travel and the calendar into the research design.

**Second hard constraint: public data stops at province level.** CFPS explicitly forbids exploring the names or GB codes of prefecture, county, township or village units, and published papers may not contain sub-provincial address information (including map data points); violations lose access. CGSS, CSS and CLDS have similar clauses. So national surveys support province-level comparison but **cannot support a Hainan city/county panel**.

**Sampling designs are not directly comparable.** The number of SSUs ranges from 320 (CHFS 2011) to 640 (CFPS). Most use map-address sampling frames but differently — CGSS systematic sampling ordered by street number, CLDS excluding vacant and commercial addresses, CSS simple random or equal-interval, CMDS stratified multi-stage PPS restricted to high-inflow destinations. Read each survey's sampling design note before comparing across surveys or splicing data.

### National (41)

The twelve micro surveys (CGSS, CFPS, CHARLS, CSS, CLDS, CHNS, CHFS, CMDS, CEPS, CHIP, CLHLS, CNHS), plus 国家数据, 中国县域/城市统计年鉴, 国务院政策文件库, 国务院公报, 国家哲学社会科学文献中心, the China harmonised nighttime-lights series, 中国裁判文书网, 中国政府采购网, two aggregators (人大 CSSD, 北大开放研究数据平台) and the NBS microdata lab.

**Six ministry statistical releases**: 民政部 (quarterly civil affairs statistics and the annual civil affairs development bulletin), 国家卫生健康委 (health development bulletin; its 《中国卫生健康统计年鉴》 is listed separately as `nhc-yearbook` because the full PDF is published free), 教育部 (national education development bulletin), 人力资源和社会保障部 (development bulletin and monthly headline statistics), 财政部 (national fiscal revenue/expenditure and budget execution reports), and 国家气象信息中心's 中国气象数据网. Ministry bulletins are almost all national-scope; provincial breakdowns require specialised yearbooks or the provincial departments — for Hainan that means 省民政厅、省卫健委、省教育厅、省人社厅、省财政厅.

**《中国卫生健康统计年鉴》 is the one ministry yearbook published as a free full-text PDF.** It covers all 31 provinces plus national aggregates in 16 sections, with by-region tables such as 5-1-3 《2023年各地区医疗卫生机构门诊服务情况》 and 10-1-4 《2022年各地区甲乙类法定报告传染病发病率、死亡率》. Three traps: the volume year lags the data year by one (the 2024 volume covers data to end-2023), the urban/rural grouping changed definition twice (1949–1984 city/rural, 1985–2004 city/county, 2005 onwards city/rural), and some by-region tables use the previous year's data.

**《中国统计年鉴》 is the other free full-text yearbook, and the one that matters most for public administration.** All 28 chapters plus an international appendix are online free with no registration at `stats.gov.cn/sj/ndsj/`, covering 1999–2026. Chapter 24 「公共管理、社会保障和社会组织」 carries 31 tables: NPC and CPPCC delegate counts, criminal and public-order cases, road traffic accidents, procuratorate and court caseloads (including administrative first-instance cases), legal services and mediation, labour arbitration, trade unions, and social insurance. Chapter 25 「城市、农村和区域发展」 adds by-region urban utilities — water, gas, district heating, municipal infrastructure, public transport, green space, sanitation, facility levels and county-seat levels. The catch is format: **every table is a JPG**, and within chapter 24 only 24-6, 24-22 and 24-25 to 24-31 are by region — criminal, public-order, procuratorate, court, legal-services and labour-arbitration tables are national totals only.

**Four legal, credit and disclosure sources**: 国家法律法规数据库 (National People's Congress Standing Committee General Office), 信用中国 (National Public Credit Information Center), 国家企业信用信息公示系统, and 巨潮资讯网 (the Shenzhen exchange's disclosure platform). These four carry most legal-text quantification and firm-panel work, each with hard constraints: the law database's electronic text is not the authoritative text, administrative penalties have a publication window, firm annual-report financials are voluntarily disclosed, and 巨潮 gives announcement originals rather than structured data.

**Two transaction and resource platforms**: 全国公共资源交易平台 (per-announcement, with project region codes) and 中科院 RESDC 资源环境科学与数据平台 (1km raster plus province/city/county summary tables). The former's "交易公开" section only holds a 6-month window; the latter allows 3 downloads a day on free registration.

**Four paid databases**: CSMAR（国泰安）, CNRDS, 北大法宝 and the Wind financial terminal. All four are institutional subscriptions that individuals cannot buy; access is via the university library's IP range. Procurement is single-source in every case, on the grounds that "the supplier holds a single intellectual property right and sells alone, so it can only be procured from the sole database supplier". Actual transaction prices at individual universities have been verified and recorded in each source's `cost` field: CSMAR CNY 49,980–485,000; CNRDS about CNY 280,000 (150 sub-libraries); 北大法宝 CNY 59,500–90,000; Wind CNY 68,000 for a single account up to CNY 1,629,000 for a full order. CSMAR and Wind overlap heavily, so universities usually subscribe to one.

**国家哲学社会科学文献中心** (ncpssd.cn) fills the literature-search gap: free registration gives search and online reading, Chinese journal articles can be downloaded in full, foreign journals and classical texts are online-only. It indexes 2,400+ Chinese social-science journals, 850+ of them core journals.

**国务院公报** deserves its own note: under the Legislation Law, administrative regulations and rules published in the State Council Gazette are the authoritative text, and documents published there carry the same force as the formal documents. Historical issues are free to browse and download on the Chinese government website, but 1967–1979 are missing.

**The two aggregators** are recent additions. 人大社会科学数据资源平台 (CSSD) launched in July 2026 and has released four libraries: CGSS, CEPS, CLASS 中国老年社会追踪调查 and the China employer–employee matched tracking survey. 北大开放研究数据平台 was built in 2015 and holds CFPS, CHARLS, CLHLS, ESIEC 中国企业创新创业调查 and more. Both require real-name authentication; open data downloads in one click, restricted data is applied for online. Their value is a single entry point to several surveys at once; the cost is that each dataset's provincial coverage still has to be checked separately.

**中国裁判文书网** needs a separate warning. The number of published judgments has fallen sharply year on year: 19.2 million in 2020, 14.9 million in 2021, 10.4 million in 2022, 5.11 million in 2023; cumulative publications passed 154 million as of May 2025. Wu et al. (2026, *Sociological Methodology*), using data from 3,000+ courts, show upload rates vary enormously, large amounts of case information are missing, and some cases are silently removed. **Empirical judicial research has to handle the missingness explicitly — "no judgment found" is not "no such case".** Also, the four non-publication categories in Article 4 of the Provisions on Publishing Judgments Online (state secrets, juvenile offences, cases settled by mediation, divorce and custody of minor children) are structural, not random, missingness.

**The 中国政府采购网 data interface is not built for researchers.** Specification V1.0 was issued by the Ministry of Finance in 2024-03 and the current version is v1.2 (2026-03). Its purpose is for local sub-networks to push data to the central portal, and applications must be made by official letter to the Ministry's information network centre with a provincial finance department official as the contact. What researchers can actually use is the public web search.

### International (30)

| Source | What you get | Key caveat |
|---|---|---|
| World Bank Enterprise Surveys | Firm-level microdata, 181 economies; **the China 2024 round is published** | Free download with registration; indicators are CC BY 4.0 |
| WGI 全球治理指标 | Six governance dimensions, 216 economies, 1996–2025 | **Perception-based, treat as estimates**; the 2025 methodology revision back-cast the historical values |
| IPUMS International | 405 censuses and 145 surveys across 104 countries | **The China sample stops at 2000** (1982/1990/2000); no 2010 or 2020 |
| EM-DAT 灾害数据库 | 27,000+ disaster records from 1900 | Entry threshold is any one of: 10 deaths / 100 affected / declared state of emergency / international assistance requested; free for non-commercial use |
| V-Dem 民主指数 | 531 indicators + 251 indices, 1900–2025 | Free, no registration; **derivative products must be shared under the same licence (share-alike)** |
| Our World in Data | Repackaged chart data, CSV + metadata | **For formal citation go back to the original source**; regional averages come in country-average and population-weighted variants and can give different answers |
| EOG 夜间灯光 | VIIRS / DMSP rasters | DMSP-OLS has no on-board calibration, saturates and is inconsistent across satellites — calibrate before trending |
| Comparative Agendas Project | Policy-topic coding, 20+ countries | **The main site has no China project**; Chinese scholars have done it from the 1980–2019 《国务院公报》 but the dataset is unpublished and must be requested from the authors |
| QoG（哥德堡大学） | ~2,100 variables / 80 sources, 1946–2025, includes China | **Academic non-commercial only, no redistribution**; Stata/IC cannot open the full Standard library, use `use varlist using` |
| Open Budget Survey（IBP） | Budget transparency / public participation / oversight, from 2006 | **A simple average over 109 questions implies badly uneven weighting** (54 questions score the draft budget, only 4 the citizens' budget); covers central government only |
| Asian Barometer | Individual-level political attitudes, includes mainland China | **Mainland China stops at Wave 3 (2011)**; country-specific variables are not released; it is a different project from AsiaBarometer |
| Transparency International CPI | 0–100 corruption index, ~180 countries | **Measures perception, not corruption**; a 1–2 point move is not significant; not comparable before 2012 |
| World Bank WDI | 1960–2025, ~16,000 time series | CC BY 4.0; **national granularity only**; API v1 was retired on 2020-06-19, use v2 |
| GHSL 全球人类住区图层 | Built-up area / population rasters, every 5 years 1975–2030 | **Must cite the peer-reviewed paper**; picking the wrong of four coordinate systems gives the wrong area; 2030 is a projection |
| WHO 全球卫生观察站（GHO） | National health indicators, some with subnational estimates | **China's population uses the UNDESA WPP 2022 estimate**, which will disagree with the NBS and the health commission |
| IHME 全球疾病负担（GBD） | 204 countries + 660 subnational units (including Chinese provinces) | Account required; free for academic use but you must accept the non-commercial user agreement |
| WorldPop 全球人口栅格 | 100m / 1km rasters, Global2 R2025A | **2025–2030 are projections, not observations**; national totals align to UN WPP 2024, which differs from the NBS definition |
| UN Comtrade 商品贸易统计 | Reporter × partner × HS code × year | **The free tier caps each request at 100,000 records** and the API at 500 calls a day; a large panel will be silently truncated |
| ASEANstats 东盟统计门户 | Member state × year (national) | **Timor-Leste only entered statistical coverage in the 2025 edition**, so early years of a long panel will be missing |
| WJP 法治指数 | 143 countries and jurisdictions | **Factor 9 (informal justice) is excluded from the total score and ranking**; for sub-dimension work confirm whether you are using the total or the component |
| UNODC 数据门户 | Mostly national; intentional homicide has city level | National data is voluntarily submitted by member states, with wide variation in submission rates and definitions; regional and global estimates are UNODC-generated, not summed from measurements |
| OECD 数据浏览器与 Government at a Glance | National, 38 members plus some partner economies | **China is not an OECD member**, so a full China-versus-OECD comparison is not possible |
| UN E-Government Survey（EGDI / LOSI） | National EGDI for 193 member states, plus city-level LOSI | **EGDI is a relative rating, not an absolute measure**, and the values are Z-score standardised against that edition's 193-country population; the OSI formula was redesigned in 2022, so pre- and post-2022 OSI are not comparable; **LOSI covers only the most populous city per country — for China that is Shanghai alone (0.8646 in 2024)** |
| World Bank Global Findex | Individual-level microdata (Unit of Analysis = Individual) plus 278 national indicators, 2011 / 2014 / 2017 / 2021 / 2024 | **China's 2024 round used an abridged questionnaire administered by phone** because of economy-specific restrictions, so it is not directly comparable with economies that ran the full face-to-face questionnaire; and the China round's Geographic Coverage is **National Coverage only**, so there is no province identifier and no Hainan analysis |
| ILOSTAT（ILO 劳工统计） | Labour market statistics for all countries and regions, time series back to 1938, annual / quarterly / monthly, plus projections | **Values may differ from what is nationally reported**, depending on whether the country applies the 13th or 19th ICLS; ILO modelled estimates (ILOEST) contain imputed values, so a figure existing does not mean it was observed; the SDMX API caps each call at 300,000 records, so whole tables have to come from the bulk download facility; the `obs_status` field carries break-in-series and provisional flags |
| UNESCO UIS（教科文组织统计研究所） | Education, science/technology/innovation, culture and demography indicators for 240 countries and territories (November 2026 release) | **The SDMX API reached end-of-life on 2020-06-23** and is no longer maintained — use the Data Browser, Data API or BDDS; denominators come from UN WPP 2024, World Bank July 2026, UNSD December 2025 and IMF July 2026 and change between releases, so indicators cannot be reproduced from national data; learning-outcome indicators are realigned to the Minimum Proficiency Level, so they are not comparable across releases |
| UN Tourism 统计数据库（UNWTO） | 145+ tourism indicators for 220+ countries and territories, 1995 onwards; inbound / domestic / outbound, accommodation, tourism satellite account, employment and SDGs | **Subscription-based, but students and university researchers get free access with a formal letter signed by their professor or tutor**; collected under IRTS 2008, which differs from China's 《全国文化文物和旅游统计调查制度》; national level only |
| OpenAlex（开放书目数据库） | 451 million work records across 250k journals and repositories, 83 million fulltext PDFs, plus authors, sources, institutions, topics, publishers and funders | **Data is CC0 and free, but the API has required a key since February 2026 and is metered** — $1 of free usage a day, and search costs 10× what list/filter does while PDF download costs 100×; the default corpus is about 300M curated works and `corpus=all` adds about 50% more, so any count must state which corpus it used; coverage of Chinese journals has not been verified |
| World Bank B-READY（营商环境成熟度） | Three pillars and ten topics scored 0–100 for 101 economies, plus a complete free reproducibility package (Stata code, expert questionnaires, scoring templates) | **Mainland China is not among the 101 economies in B-READY 2025** — only Hong Kong SAR, China and Taiwan, China have values, and China's results wait for the 2026 report; scores also fluctuate across waves because the expert survey runs annually and the enterprise-survey frontier rises as economies are added, so a rank change is not a policy reversal; the separate "interoperability score" is not part of the report |
| Worldwide Bureaucracy Indicators（WWBI，全球官僚机构指标） | Public-sector employment size and share, wage premiums, pay compression, gender wage gaps and the public wage bill for 202 economies, 2000–2022; Data360 exposes 37 of the 302 variables, free CSV with no registration | **China has only three years — 2002, 2013 and 2017** (95 series, 167 observations), so no time series is possible; **those three years are not one data source** — 2002 and 2013 come from household-survey microdata while all 21 observations for 2017 come from ICP administrative data; China has **no value at all** for either wage-bill indicator; "public sector" follows the IMF definition and **includes central banks and state-owned enterprises**, far wider than 公务员; EEA countries in 2004–2018 use a narrower NACE O+P+Q approximation that may overestimate; indicator names say "by industry" but China's actual breakdown dimension is occupation |

**Three general definition reminders**

- **Almost all international sources are national-level.** Apart from WBES (firm level), Asian Barometer (individual), IPUMS (individual), Global Findex (individual) and OpenAlex (document level — it indexes works, not economies), the unit of analysis for WGI, V-Dem, EM-DAT, OWID, QoG, OBS, CPI, WDI, WHO GHO, UN Comtrade, ASEANstats, WJP, UNODC, OECD, UN E-Government Survey, ILOSTAT, UNESCO UIS, UN Tourism and B-READY is the country or economy. Hainan is a province and does not line up with any of them — their value is international comparison or institutional context, not a substitute for local data. GHSL and WorldPop are the two exceptions, since they are rasters and can be aggregated to Hainan's cities and counties; IHME GBD has subnational estimates including Chinese provinces.
- **A rising disaster count mostly reflects better reporting** and cannot be read as a change in the number of disasters. This is EM-DAT's own caveat, and OWID repeats it.
- **Perception indices are not objective measures.** Both WGI and CPI are perception data, and CPI explicitly does not cover direct citizen experience, tax fraud, illicit financial flows, money laundering, private-sector corruption or the informal economy. Writing "level of corruption" instead of "perceived corruption" will get caught by reviewers.

## Methods library

16 methods, written as "when to use it, when it fails" rather than a software manual. Each entry carries: applicable question, data requirements, minimum sample size, assumptions, common failure modes, when not to use it, Hainan-specific notes, software commands, provenance.

7 question types: policy effect evaluation (causal identification), determinants and correlation, describing the status quo, index construction and composite evaluation, policy-text quantification, mechanisms and channels, qualitative case work.

**The one that matters most**: when a policy rolls out in stages, two-way fixed effects (TWFE) cannot be the sole conclusion. It is a weighted average of a set of 2×2 comparisons, some of which use already-treated units as controls — a forbidden comparison — and with heterogeneous treatment effects it can produce a misleading magnitude or even the wrong sign. Passing `staggered_treatment=true` to `recommend_method` warns about this directly.

**One empirical finding that matters a lot for "insignificant results"**: Chiu et al. (2026) reanalysed 49 published panel studies, and after switching to heterogeneity-robust estimators the number of studies that "no longer reject the null" rose from 1 under TWFE to 12. The main reason is not that the TWFE point estimate is biased but that heterogeneity-robust estimators have wider standard errors — the same data no longer clears the significance threshold. So "it became insignificant after switching to CS/SA" is not a calculation error, it is a more honest inference.

**Write mechanism tests the way 江艇 (2022) recommends**: examine X→M only, and do not copy the stepwise procedure from psychology. 江艇's point is that mediation testing presupposes that both X→M and M→Y are easy to identify causally, and in observational data both holding at once is rare.

## When results come out insignificant

`diagnose_insignificance` returns a six-step checklist. Do not skip ahead:

1. Confirm there are no basic errors in code, data or variables
2. Go back to the research design and how the sample was formed
3. Check model assumptions and analytical choices
4. Look at effect sizes and confidence intervals, not just P values
5. Distinguish "the hypothesis is not supported" from "there is proven to be no effect"
6. Distinguish confirmatory from exploratory analysis

It also returns 7 forbidden moves (dropping the observations that make the result insignificant, swapping variables without justification, running a pile of models and reporting only the significant ones, and so on), how to write up each of three evidence states, compliant phrasing templates, and the statistical-power essentials.

## Try it

Once installed, you can just ask the AI:

- "What free data is there for policy-text quantification in Hainan?"
- "I want to measure city/county government-service efficiency — can I get the data?"
- "How are Hainan's 19 cities and counties grouped?"
- "Can I cite the 12345 hotline satisfaction rate directly?"
- "The policy rolled out in stages — what method should I use?"
- "I want a city/county panel; are 19 units enough for fixed effects?"
- "The regression is insignificant — is the sample too small?"
- "What counts as a properly specified mechanism test?"
- "Which of CGSS and CFPS covers Hainan?"
- "I want firm-level research — what data can I use?"
- "How do I get nighttime-lights data for Hainan?"
- "Can international governance indicators be used to compare Hainan?"

## Where the data comes from

Five JSON files under `data/`, every record carrying `evidence_url` (original source) and `verified` (date checked):

- `sources.json` — 120 data sources (49 Hainan / 41 national / 30 international) + 19 city/county and economic-circle groupings
- `pitfalls.json` — 197 definition traps (101 high / 89 medium / 7 low)
- `journals.json` — CSSCI journals
- `methods.json` — 16 empirical methods + journal reporting requirements
- `diagnostics.json` — the six-step insignificance checklist, forbidden moves, compliant phrasing

**Every number goes stale.** The document count in the policy library, the dataset count on the open platform, the annual 12345 case volume — all of it changes without notice. Go back to `evidence_url` and verify before citing. Method norms shift with scholarly consensus too — the staggered-DID turnover happened within the last five years.

## Directory structure

```
hainan-pa-data/
├── server.py          # Local MCP server (stdio + Streamable HTTP, zero dependencies)
├── data/              # Five JSON data files (shared by both implementations)
├── worker/
│   ├── src/index.js   # Cloudflare Worker entry point (zero dependencies)
│   ├── test.mjs       # Worker self-test, 115 checks
│   └── parity.mjs     # Parity check between the Worker and Python builds
├── wrangler.jsonc     # Cloudflare deployment config
├── bin/               # npm entry point (stdio, reuses the Worker build)
├── server.json        # MCP Registry metadata
├── package.json       # npm package + scripts, zero dependencies
├── README.md
├── README.zh-CN.md
├── LICENSE
└── .gitignore
```

## Self-tests

```bash
# Local build (Python)
python server.py --selftest

# Remote build (Cloudflare Worker, no wrangler needed)
node worker/test.mjs

# Whether the two implementations agree (needs Python)
node worker/parity.mjs
```

**Local build, 103 checks**: JSON loads, structure is complete, ids are unique, fields are present, `related_topics` point at defined directions, `unit_levels` values are legal, `scope` values are legal with all three scopes populated, Hainan-local sources carry no micro units while national ones do, the city/county list has 19 unique entries, economic-circle members are all in that list, the method library's question types all point at defined types, the six-step sequence is contiguous, 10 tools are registered, key behaviours behave as expected (unknown tool errors, individual-level triggers a warning, long Chinese terms match, city/county filtering is correct, scope filtering is correct, staggered treatment triggers the TWFE warning, the six steps come back even with no arguments), plus **HTTP end-to-end** (a temporary port really receives initialize / tools/list / tools/call / batched requests / a notification-only 202).

**Worker build, 115 checks**: everything above, plus `fetch`-handler end-to-end (healthz, Origin allowlist, 405 / 204 / 404 / 400) and a CPU budget measurement — the slowest tool on this machine is `list_pitfalls` at about 1.5 ms, under a fifth of the free tier's 10 ms per-request budget (Workers CPUs are usually slower than a desktop, but there is plenty of headroom). Bundled size is 1552 KB / 354 KB gzipped.

**Parity, 59 cases**: calls all 10 tools on both builds with the same inputs and compares the output byte for byte, including the various error messages.

## How to add a data source

Edit `data/sources.json` and add an entry to the `sources` array. Required fields:

- `id` — unique identifier
- `scope` — data scope, one of `hainan` / `national` / `international`
- `name` / `provider` / `url`
- `access` / `cost` / `granularity` / `time_span`
- `unit_levels` — unit of analysis, one of `individual` / `household` / `firm` / `city-county` / `district` / `province` / `country` / `grid` / `document` / `mixed`
- `related_topics` — must point at an id defined in `topics`
- `evidence_url` / `verified` — **provenance and verification date; the self-test fails without them**

After adding, run `python server.py --selftest`, then `node worker/parity.mjs` to confirm both builds agree.

## Limitations

- Only sources that are **published by an official or authoritative body and verifiable at the origin** are included. Free sources are preferred, but paid data offered through legitimate channels by authoritative bodies (official statistical agencies, government ministries, research institutes, international organisations, database vendors with a clear academic publishing responsibility) is included too, with the pricing and access threshold written into the `cost` field. Scraped-and-resold packages, data of unknown origin, second-hand packages whose original source cannot be traced, and third-party sites that repackage free yearbooks for sale are all excluded.
- **CHNS and CHNCS are two different coverage definitions, and "round 12" has a third.** The CHNS official Study Population page lists 15 provinces, excluding Hainan and Hebei. But two 2026 papers based on the "China Health and Nutrition Cohort (CHNCS)" list 17 provinces (including Hainan and Hebei) and 16 provinces (including Hainan, excluding Beijing) respectively. The conflict is not that one side is wrong — two names map to two coverage ranges. CHNS is the English project name on the UNC Population Center side; CHNCS is the cohort name on the China CDC Nutrition and Health Institute side. They are not interchangeable. Separately, the two papers that both call themselves "round 12" have completely different province lists: the 2025 China CDC Weekly paper says 10 provincial units (including Shanxi, which is not in the official 15) and 10,103 respondents; the 2026 《卫生研究》 paper says 16 provinces including Hainan and 17,087 valid observations. So "round 12" cannot be used as a province list.
- **None of CHIP's seven rounds covers Hainan, and CLHLS lists Hainan but has no sampling point there.** No round of CHIP (1988–2023) includes Hainan in its province list — rule it out at topic-selection stage. CLHLS's 23-province list includes Hainan, but sampling points were drawn in only 22 survey provinces (excluding Hainan); Hainan joined as the 23rd province only in waves 5, 6 and 7. "Hainan is on the list" does not mean "Hainan has observations".
- **The CNHS data paper says it covers Hainan; not one released dataset does.** The IJE Data Resource Profile lists 11 provinces including Hainan (2012–2017, 53,895 respondents, 10 ethnic groups). But the 7 provincial datasets the National Population Health Data Center actually released in 2026-10 are 陕西、江苏、吉林、广东、天津、辽宁、安徽 — all single-province Han datasets. And the two are different projects, not interchangeable. Its access terms are the strictest of any survey here: Chinese institutions and citizens only, research and teaching inside China, no commercial use and no international collaboration, via a "data available, not downloadable" remote analysis platform.
- **The NBS microdata lab requires on-site use.** Census microdata, household income and expenditure, and above-scale industrial enterprise financials are all in there, but after approval you attend the lab by appointment — no remote download. Interim output taken out is capped at 5 pages in principle, non-established researchers need a recommendation signed by an associate-senior or higher expert with the expert's institution stamp, and the final output has to pass review before publication. Do not estimate the timeline as "submit the form and wait for approval".
- **Free-trade-port park revenue is dominated by wholesale trade.** Across Q1–Q3 2026 the 13 key parks' revenue fell 18.0% year on year, but the decline narrows by 14 percentage points once wholesale is excluded, while tax revenue rose 12.8%, goods trade 18.2% and fixed-asset investment 6.9% over the same period. Using park revenue for a time series or a DID will produce a spurious result — either switch to tax, investment or trade, or split wholesale out for a robustness check.
- **The Hainan statistical monthly report's columns are not fixed, and the web version's city/county tables are images.** City/county GDP, GDP growth rate and city/county retail sales appear only in quarter-end issues; the October and November 2026 issues have none. The city/county tables the bureau publishes under "数据发布与解读" are PNG images, so bulk extraction means OCR or going back to the monthly PDF. Budget the collection cost into the research design.
- **The Hainan 15th Five-Year Plan outline's indicator table has three footnotes; skip them and you take the wrong numbers.** The outline (琼府〔2026〕10号) Box 1 lists 24 headline indicators under a "2025" column header, but footnote ② states that the 6 rows marked with * are 2024 data: labour productivity growth 1.9, practising physicians per 1,000 population 2.78, registered nurses 4.02, life expectancy 80.5, non-fossil share of energy consumption 20.9, comprehensive energy production capacity 10.8647 million tonnes of standard coal. Footnote ③ explains that the share of good-quality water bodies has no 2025 current value because aquatic-ecology monitoring content was added and comprehensive monitoring is under way per Ministry of Ecology and Environment deployment. Indicator 14, "increase in the under-3 childcare enrolment rate", has neither a base value nor a 2030 target — only a five-year cumulative "8 or more" percentage points. The outline's full text is a .doc attachment on the government website's notice page; the notice body is only 685 characters, marked "此文有删减", and contains no indicator table.
- **Hainan's 2025 goods trade growth was -0.7%, against a 15th Five-Year Plan target of +10% a year.** This is the only negative base in that opening-indicator group (the same table shows services trade +22.1% in 2025 against a 20% annual target; actual FDI +19.9% against 10%; 2.712 million inbound/outbound person-trips against 5.2 million by 2030). The 14th Five-Year Plan chapter gives goods trade annual growth of 24.1%, so 2025 was a clear deceleration. If you use a trade policy DID, put that deceleration into the base period or the synthetic-control fitting period.
- **Five of the 15th Five-Year Plan's 8 binding indicators have no numeric 2030 target.** CO2 emissions per unit of GDP, city/county annual mean PM2.5, the share of good-quality water bodies, the non-fossil share of energy consumption and comprehensive grain production capacity are all written as "完成国家下达目标" or "完成经国家审核衔接后确定的目标" — Hainan published no number of its own; CO2 and the water-body share do not even have a 2025 base value. Of the 24 indicators, the 18 with concrete 2030 values are the ones you can assess target attainment on (15 of the 16 anticipatory indicators, excluding indicator 14, plus 3 binding ones: mean years of schooling for the working-age population 11.8, forest coverage ≥62%, comprehensive energy production capacity 18 million tonnes of standard coal). State explicitly in the research design which indicators you excluded for lack of a target.
- **Hainan Daily's one-year-after-customs-closure figures are 10× larger in the body text than in the same issue's infographic and the government transcript.** The 2026-12-18 page 3 body text gives "zero-tariff" beneficiary goods value of CNY 386.4 billion, processing-value-added duty-free domestic sales of CNY 10.33 billion and 27.22 million inbound/outbound person-trips. The infographic in the same PDF says CNY 38.64 billion and CNY 1.03 billion; the Hainan provincial government's 2026-12-17 press conference transcript and the People's Daily Online reprint say CNY 38.64 billion, CNY 1.03 billion and 2.722 million trips. The CNY 61.364 million in tariff relief agrees in both places, so this is not a wholesale decimal shift. The same page has a second definition conflict: the body says "Hainan firms' goods trade CNY 368.51 billion, up 40.53%", the infographic says "total goods trade CNY 343.5 billion, up 40.5%", and the government transcript says CNY 343.5 billion. Take customs-closure figures from the government press conference transcript every time. The three publication points have different statistical cut-offs (the half-year press conference to 2026-05-31, the NPC law-enforcement inspection group report to 2026-09-30, the one-year press conference to 2026-11-30), so unify the cut-off before splicing a series.
- **The free-trade-port statistical monitoring system publishes its 72-indicator framework, but the data is "not for external release".** 《海南自由贸易港建设统计监测制度》 is 国统字〔2024〕37号, issued by the National Bureau of Statistics in April 2024 and valid to April 2027. Its monitoring scope is the whole of Hainan Island, in practice all of Hainan province. It has 1 comprehensive table with 72 indicators (codes 01–72) plus 28 departmental tables (区监 HN302–HN329, reported by 28 bodies from the provincial Party committee talent bureau, the provincial high court and the provincial development and reform commission through to Haikou Customs and the provincial tax bureau), annual plus semi-annual. The system text, the Chapter 4 indicator definitions and the Chapter 5 2025 reference targets are all public, but General Note (7) states that "本制度取得的统计资料主要用于海南自由贸易港建设统计监测分析，暂不对外发布". So the system is usable as an authoritative source for the indicator framework and the definitions, not as a data source — the values for those 72 indicators have to be found in each department's own public channels. The data-source clause names the Hainan provincial bureau of statistics, the NBS Hainan survey team and relevant provincial departments, with no new statistical surveys, meaning every indicator is a reorganisation of existing statistics. Two traps: it is posted under Sanya municipal bureau of statistics' "统计调查制度" column and is easily mistaken for a Sanya-only system; and the Chapter 5 reference targets are 2025 values drawn from the 14th Five-Year Plan outline and departmental plans, so they are now out of date and are a different system from the 15th Five-Year Plan outline's Box 1 2030 targets — of the 72, only 41 have numeric values, the other 31 being written as "监测指标", "逐年增加" or "完成年度目标", none of which supports an attainment calculation.
- **Where Hainan departmental statistics overlap the bureau's, they may not be published without agreement.** Article 13 of 《海南省统计管理规定》 (second revision 2023-07-21 by the 5th session of the 7th provincial People's Congress Standing Committee, effective 2023-08-01) requires that statistics a department obtains from its own survey be published by that department, copied to the same-level statistical agency beforehand; where they overlap or intersect the agency's data, the two must agree on indicator meaning, survey method and calculation method, and **may not be published without agreement**; and news, publishing and similar bodies must keep their published statistics consistent with the original. Article 15 requires that performance evaluations involving current statistical indicators use only data approved by the same-level statistical agency. This is the legal background to the Hainan Daily 10× discrepancy above, and the basis for judging whether a departmental figure can be cited. Article 14 also provides a legitimate channel: any unit or individual may ask the statistical agency or the relevant department for statistical data, and they must provide what is publishable **free of charge** — try that route before concluding the data is unobtainable.
- **Hainan's public satisfaction surveys publish their design and sample quotas, but the raw data is confidential and the small counties get only 121 responses.** The Hainan bureau of statistics' "统计知识 → 统计制度" column publishes the design for a batch of surveys: public safety perception (2025 design), food-safety satisfaction (2025), tourism-service satisfaction (2026), public environmental satisfaction (2022), Sanya urban-greening satisfaction (2025) and "谁执法谁普法" duty-report public satisfaction (2026) — sampling method and sample quotas included. The 2025 public safety survey targets 8,470 responses province-wide, urban:rural about 63:37, by computer-assisted telephone interviewing (CATI) of residents aged 16 and over, fielded January–March 2026. But clause 8 of the design states that the raw data, findings and survey materials must be kept confidential and may not be released. Quotas by city/county: 海口 2,299 (秀英 484, 龙华 605, 琼山 484, 美兰 726); 三亚 968 (海棠 121, 吉阳 363, 天涯 363, 崖州 121); 儋州 726; 文昌 / 琼海 / 万宁 484 each; 澄迈 / 临高 / 东方 / 乐东 / 陵水 363 each; 定安 / 屯昌 / 昌江 242 each; **五指山 / 琼中 / 保亭 / 白沙 only 121 each**. That covers 18 units — **三沙市 is not in the sampling frame at all**. Use these real quotas for your power analysis rather than assuming a few hundred per unit.
- **The comprehensive performance-appraisal social evaluation publishes its dimensions but not its results.** 《2022年度海南省直机关和市县综合绩效考核社会评价调查方案》 gives the full set: 6 dimensions for provincial organs (work style, fulfilling duties, delivering for the public, serving market entities, law-based administration, integrity) and 13 for city/county Party committees and governments (work style, fulfilling duties, law-based administration, delivering for the public, serving market entities, livelihood, environmental protection, business environment, rural revitalisation, infrastructure, grassroots Party building, Party conduct and clean government, public safety). The method is a hundred-person appraisal, with open evaluation and public satisfaction measurement each worth 50% of the composite score — open evaluation draws randomly from a departmental roster for face-to-face interviews, while the satisfaction measurement draws management and service subjects from each appraised unit's roster and **draws the general public randomly from the province's mobile subscribers, interviewed via the 12340 public-opinion hotline**. But clause 6 states the results are for the provincial comprehensive performance-appraisal leading group's office only and are not released to the appraised units or the public. The 13 dimensions are usable as a reference framework for an official performance indicator system; the actual scores are not obtainable.
- **"Above-scale services" is not one threshold, it is three.** The Hainan bureau of statistics' 《新增单位和项目纳统条件》 (2020-08-07, accounting division) sets the "四上" reporting thresholds by sector rather than as a single number: above-scale industry is annual main-business revenue of CNY 20 million or more; above-quota wholesale is CNY 20 million and retail CNY 5 million; above-quota accommodation and catering is CNY 2 million; **above-scale services splits into three tiers** — CNY 20 million for the transport/storage/post, information transmission/software/IT services, and water/environment/public facilities management sectors plus the health industry category; CNY 10 million for leasing and business services, scientific research and technical services, and education, plus the four industry sub-categories of property management, real estate agency, real estate leasing and other real estate; CNY 5 million for resident services/repair and other services and culture/sports/entertainment, plus the social work category. Three more categories are not thresholded by revenue at all: qualified construction (general or specialist contracting qualification), all real estate development and operation legal entities and their industrial activity units with active development, and legal entities not in the first six categories but with a project under construction of CNY 50 million or more in planned total investment during the reporting period.
- **Construction is counted by registration, everything else by location — and that principle is changing.** The same document states the statistical principle: apart from qualified construction legal entities, which are counted by place of registration, all other units are counted by place of operation; and national statistical rules forbid bundling units for reporting. The Hainan bureau's 2025 statistical work plan separately proposes "gradually rolling out statistics by where the business entity's activity takes place", applying location-based measurement to economic-census-year GDP and total retail sales — so the definition is itself moving from registration to activity location, and any cross-year comparison has to confirm which year's definition was used.
- **The statistical standards column lists current and superseded editions side by side with no marking.** Of the 36 entries across its 2 pages, four superseded pairs were verified: 生产性服务业分类（2015）against the current 《生产性服务业统计分类（2019）》; 国家科技服务业统计分类（2015）against the current 《国家科技服务业统计分类（2018）》; 三次产业划分规定 (2008-03-26) against 《关于修订〈三次产业划分规定（2012）〉的通知》 (2018-03-28); and 统计上大中小型企业划分办法 (2008) against 《统计上大中小微型企业划分办法(2017)》 (issued 2018-01-03, which adds micro enterprises that the 2008 edition lacked). The column's only Hainan administrative-division entry, 《2016年海南统计用区划代码和城乡划分代码》, is a .rar attachment published 2017-01-03 — ten years old.
- **There is no such thing as a "society-wide average wage", and the published figure comes in two separate series.** The Hainan bureau's 《关于平均工资，你理解对了吗？》 (population and social sciences division, 2025-07-18) states that labour-wage statistics cover legal entities only — excluding units that have staff but no payroll, such as one team behind several nameplates, temples, religious sites, associations, societies and farmer cooperatives — and that individual businesses and flexible workers are out of scope, so **the statistical authorities publish no "society-wide average wage"**. The published series is split into urban non-private and urban private units, released separately and at different levels: urban private means urban private legal entities (including industrial activity units treated as legal entities), covering private limited liability companies, private joint-stock companies, sole proprietorships and partnerships among domestic enterprises; urban non-private means all other domestic units (including government organs and public institutions) plus Hong Kong/Macau/Taiwan-invested and foreign-invested enterprises.
- **Total wages is not the same as employee benefits payable, and average wage is a pre-tax figure.** The same article gives two easy mistakes. First, average wage reflects **pre-tax** pay — everything the unit pays the employee, including wages, bonuses and allowances, plus the individual income tax, social insurance contributions and housing provident fund withheld by the unit — so it runs above take-home pay. Second, **total wages ≠ 应付职工薪酬**: total wages cannot be taken straight from the employee benefits payable account, because total wages include only the employee's share of social insurance and the provident fund and exclude the employer's share, while benefits payable include both; and total wages exclude union dues, staff education funds and severance pay, which benefits payable include.
- **Gross industrial output value is computed on production, not sales — and splitting versus pooling products changes the answer by 11%.** 《工业总产值计算原则和方法》 (industry division, 2025-04-28) gives four principles: the industrial-production principle (anything produced during the period counts **whether or not it was sold in that period**, but goods bought from elsewhere and resold directly do not); the final-product principle; the factory method (the legal-entity industrial enterprise as a whole); and the **no-tax principle** (the underlying data exclude VAT payable). It comprises finished-goods value (physical output × the period's average actual selling price excluding output VAT), outside processing income, and the closing-minus-opening value of self-made semi-finished work-in-progress (**when closing is below opening the figure is negative and must be carried as negative, not zeroed**). The official worked example: a parts maker with model A at 4,000 produced / 6,000 sold / CNY 40 average price and model B at 2,000 produced / 1,500 sold / CNY 80. Computed per product it is 4,000 × 40 + 2,000 × 80 = **CNY 320,000**; pooled, the average price is (240,000 + 120,000) / (6,000 + 1,500) = CNY 48 and the total is 6,000 × 48 = **CNY 288,000** — an 11% gap on identical data.
- **"Enter the directory first, then produce figures" — units not in the statistical basic unit directory are outside the surveys.** 《什么是统计基本单位名录库？》 (census centre, 2026-07-22) describes the directory as the database of basic information on every legal entity and industrial activity unit operating in China, carrying the unified social credit code, unit name, legal representative, division code, industry code, institution type, registration statistical category, enterprise holding status, accounting-standard category and founding date. The core mechanism is **"先进库，再出数": units not in the directory may not be brought into professional statistical surveys**. The directory supplies the unit list for one-table surveys, the sampling frame for sample surveys of non-"四上" units, and the population or frame for the national economic census and departmental special surveys. It is updated three ways: fully every five years from the economic census (covering all legal entities, industrial activity units and individual businesses in the secondary and tertiary sectors); periodically from administrative registration (market regulators daily, and the establishment, civil affairs and tax departments regularly, supplying new, changed and cancelled registrations as leads that grassroots statistical offices verify on site); and selectively from each statistical survey.
- **EGDI is a relative rating, not an absolute measure, and the score depends on the other countries that year.** UN DESA's own methodology says EGDI is "not designed to capture e-government development in an absolute sense" but gives "a performance rating of national governments relative to one another", and that "the precise meaning of these values varies from one edition of the Survey to the next as understanding of the potential of e-government changes and the underlying technology evolves" — a comparative framework, not a linear path toward an absolute goal. Mechanically EGDI = 1/3 (OSI + TII + HCI), and each component is Z-score standardised (X_new = (x − μ)/σ) against that edition's population of 193 member states before normalisation, so a country's score depends on the other countries' scores in the same year.
- **The OSI formula was redesigned in 2022, so pre- and post-2022 OSI are not comparable.** The methodology calls the 2022 change "the most comprehensive update to the E-Government Survey assessment", in the form of a refined formula for generating the Online Service Index: a standardisation and normalisation regimen that categorises the assessment questions into five thematic areas forming five subindices, in order to align OSI with LOSI. The weights follow the share of questions in each area: institutional framework 10%, service provision 45%, content provision 5%, technology 5%, e-participation 35%.
- **LOSI assesses one city per country — the most populous one — so for China it is Shanghai alone.** The Local Online Service Index, developed by UN DESA and UNU-EGOV, covers the government portals of the most populous city in each of the 193 UN member states, so it is one city per country rather than a national city sample. Of the 193 cities surveyed in 2024, 151 have an online presence, up from 146 in 2022. China's entry is Shanghai at 0.8646 in 2024, in the very high category and inside the global top 15. It cannot support a Chinese city panel or a Hainan-versus-domestic-cities comparison.
- **Sharing runs on a negative list and opening on a positive list — the two point in opposite directions.** Under 海南省促进公共数据资源开发利用办法 (省政府令第 337 号, in force from 2026-02-01), article 11 makes inter-departmental sharing a negative-list regime: "以共享为原则、不共享为例外，负面清单以外的公共数据应当共享", and putting data on the negative list requires a joint review by the provincial business-environment authority together with the cyberspace, staffing, secrecy, public security and state security departments. Article 18 makes public opening a positive-list regime: each body draws up its own 公共数据开放正面清单, prioritising data tied to industry, environmental protection, livelihoods, the business environment and other areas of pressing social demand, and article 19 says only unconditionally-open and conditionally-open data go on the list. So sharing defaults to giving and opening defaults to withholding, and reading one rule as the other inverts the conclusion.
- **Data bought with public money is public data too.** Article 6(2) of the same measures: data collected and generated in the course of performing duties, "以及通过财政资金采购的数据", must all be brought under public data resource catalogue management. So a dataset a Hainan body purchased with fiscal funds — from a commercial database or a third party — is not the body's private property; it belongs in the unified catalogue with its sharing, opening and authorised-operation attributes recorded. Note that being in the catalogue does not put it on the opening positive list.
- **An authorised operator may not redevelop what it has delivered, and the term is capped at five years.** Article 22 bars the operator from participating "直接或者间接" in redeveloping the public data products and services it has delivered within the authorised scope, and article 24(6) makes that prohibition a required clause of the authorisation agreement; article 25 assigns redevelopment to "其他经营主体". Article 24(2) caps the operating term at "原则上最长不超过 5 年" and requires the agreement to set out performance evaluation and renewal or exit mechanisms. Article 26 sets the model as 整体授权为主、特定领域授权为辅, with sector-specific authorisation needing the provincial data authority's consent. Article 30 adds "一场景一审核": each application scenario is reviewed separately with the data-providing body, which can refuse.
- **Global Findex's China round is an abridged phone survey with national coverage only.** The World Bank Microdata Library page for CHN_2024_FINDEX_v02_M states that "an abridged form of the questionnaire was administered by phone to survey participants in Algeria, China, the Islamic Republic of Iran, Libya, Mauritius, and Ukraine because of economy-specific restrictions", and records Geographic Coverage as National Coverage. So China's 2024 round is not directly comparable with economies that ran the full face-to-face questionnaire, and there is no province identifier — Hainan is not identifiable. National samples are in the thousand-respondent range (about 145,000 adults across 141 economies in the 2025 edition), so country estimates carry non-trivial margins of error.
- **Authorised operation gives you products, not raw data.** The 海南省数据产品超市 (www.datadex.cn) is the landing platform for public data authorised operation, but what is listed are processed products — datasets, APIs, reports, models and services — and 《海南省促进公共数据资源开发利用办法》 Article 21 requires strict control of unpublished raw public data resources entering the market directly. A paid product is not the same as raw microdata, and the platform's own pricing and revenue-sharing rules were still being worked out as of late 2026.
- **Administrative penalty decisions are barely published, and a 100% publication rate means something else.** The 海南省市场监督管理局 2025 information-disclosure annual report records 26 administrative penalty decisions for the whole year, while the same system's rule-of-law report claims a 100% publication rate for "law enforcement information that should be published" — the denominator is not all penalty decisions. In the same year the school, rural and meat-products campaign alone produced 1,381 cases, and the five-year total for livelihood-related cases is 62,000. Do not build a penalty dataset from the bureau's website.
- **Freedom-of-information requests cannot ask for aggregation, and succeed about half the time.** The 海南省教育厅 disclosure guide states that information is provided "in the state in which it is held, without processing, statistics, research, analysis or other treatment". The 海南省市场监督管理局 2025 annual report shows 41 requests completed: 22 disclosed in full, 3 in part, 3 refused (internal-affairs information), 8 not held by the authority. Request existing documents by name or index number, not "the annual city/county figures for indicator X".
- **Plan targets are not forecasts, and survey unemployment is not registered unemployment.** The 海南省发展改革委 annual plan report gives expected targets and says to "strive for better results"; some targets are written as "to be determined after national review and alignment", so no figure exists to compare against. The same report uses 城镇调查失业率 (sample survey), which is a different measure from the human-resources department's 城镇登记失业率 (administrative records) — and ILO's own standards exclude registered unemployment from every labour-force-survey database for the same reason.
- **Two monthly city/county sources exist outside the statistics bureau, and both carry unit and caliber traps.** 海南省旅文厅's 旅游统计 gives a monthly 19-city/county overnight-visitor table, and 海口海关's 本关统计 gives a monthly by-city/county trade table plus duty-free sales. Neither is statistics-bureau caliber. The tourism table mixes units inside one table (province figures in 万人次, the city/county inbound-overnight column in 人次), and 「游客总花费」 replaced 「旅游总收入」 in 2025 with the same caliber but a different name. The customs by-city/county breakdown may follow 海关统计经济区域 rather than administrative divisions — download the xls and check the region codes before merging into a city/county panel.
- **Duty-free sales circulate under four different time windows, the cumulative total has two versions, and the statistics monthly report stopped publishing the indicator altogether.** The same indicator appeared as 334.5 billion yuan for November 2025–October 2026 (+13.8%), 276.6 billion for January–October 2026 (+12.5%), 315.9 billion for the period from the customs closure to 30 November 2026 (+9.9%) and 295.8 billion for January–November 2026 (+9.7%). The cumulative figure is 3003.1 billion yuan as of 30 November 2026 and 2864 billion at the 15th-anniversary point in April 2026. 海南省商务厅 republishes the customs figures rather than producing its own. Meanwhile 《海南统计月报》 stopped publishing 「免税品」 from October 2025 at customs' request, so the monthly report is no longer a source for duty-free data at all — use 海口海关's monthly 《海南离岛免税销售情况表》.
- **The transport department and the statistics bureau publish different port and freight totals, and the difference is structural.** 海南省交通运输厅 reports 「全省港口货物吞吐量 24115.7 万吨」 and 「道路水路货运量 39523.5 万吨」 for 2025, while the statistical bulletin reports 「主要港口货物吞吐量 2.33 亿吨」 and 「货物运输量 4.03 亿吨」. One covers all ports and road-plus-water only, the other covers major ports and every mode including rail and air. Never splice the two series.
- **Hainan's health statistics are the weakest part of the local data layer, and the two official sources disagree.** 海南省卫健委's 卫生健康事业发展统计公报 stops at 2023 (published 2024-07-08) — the 2024 and 2025 editions do not exist in its 数据发布 column. Meanwhile the provincial statistical bulletin carries health-resource figures in its 2024 edition (卫生机构 6270, 病床位 61411, 卫生人员 109064) but only three mortality rates in its 2025 edition. The two sources also use different classification systems and different baselines: 卫健委 counts 医疗卫生机构 in four categories (6525 in 2023), the bulletin counts 卫生机构 with hospitals and township clinics merged (6270 in 2024). Subtracting across the two produces a false decline.
- **The island-resident zero-tariff scheme is a separate policy from duty-free shopping, and the three channels must not be summed.** 离岛免税 covers 47 categories with a CNY 100,000 annual allowance and requires departure; 岛内居民即购即提 covers 15 categories for residents with a departure record in the year; 进境商品零关税 (from February 2026) is a positive-list scheme with a CNY 10,000 annual allowance, unlimited purchases and on-the-spot pickup with no departure requirement. First-month zero-tariff sales were CNY 5.3731 million.
- **Two of the newest international sources cannot be used for a China comparison, for opposite reasons.** B-READY 2025 covers 101 economies but not mainland China — only Hong Kong SAR and Taiwan, China have scores, and China's results wait for the 2026 report. OpenAlex indexes works rather than economies, so it cannot answer any question about Hainan at all; its value is literature review and journal selection, and its Chinese-journal coverage has not been verified.
- **The Hainan housing department's city-construction yearbook is a real city/county panel, but the tables are images and one column is masked.** 《2024年鉴城市（县城）建设统计年报》 (published 2025-10-22) covers 18 cities/counties plus 洋浦经济开发区 in tables 25-2, 25-4, 25-5, 25-6 and 25-7, with a 2020–2024 province series in 25-1 — the most complete city/county urban-construction panel Hainan publishes. Three things to know first: every table is a rendered image, so figures must be OCR'd and checked cell by cell; in table 25-4 the natural-gas population cells for the province total and 海口市 display as `######`, which is a masked value and not zero; and the volume year equals the data year here (the 2024 volume covers 2024), the opposite of 《中国卫生健康统计年鉴》 where the volume year lags the data year by one. Table 25-6's figures come from the provincial statistics bureau, not the housing department.
- **The Hainan land-resources department's statistics column has only five issues, and its URL dates are migration dates.** `lr.hainan.gov.cn/xxgk_317/tjsj/` holds five issues of 《海南省自然资源主要统计指标》 covering land-use approval, land supply, sea-area use and mining rights — province totals only, no monthly data, no city/county breakdown. 2024 is missing Q1 and H1, 2025 is missing Q1–Q3, and 2026 has only H1. Two further traps: the URL path dates (`/202609/t20260928_…`) reflect a 2026-09-28 bulk migration rather than the publication date, so a time series must use the date printed in the article body; and the 2025 annual table's sea-area rows carry footnote ⅱ while only footnote ⅰ is explained beneath the table.
- **The Hainan public-security department's statistics column tops out at 2023, and its newest item is national data.** The column holds 13 items across two pages. The newest (2026-02-27) is 「春节期间全国社会大局稳定…」 — national Spring Festival figures, not Hainan's. Hainan's own data exists only for 2012, 2013, 2014, 2016, 2017 and 2023; 2015, 2018–2022, 2024 and 2025 are blank. The 2023 item is a single sentence giving totals and year-on-year rates with no breakdown. 2024's figures appear only as growth rates in press briefings, and the full-year −15.4% and the January–November −17.7% are two different windows.
- **《中国统计年鉴》 is free and complete, but its tables are JPGs and chapter 24 is mostly national totals.** All 28 chapters plus the international appendix are online free at `stats.gov.cn/sj/ndsj/`, covering 1999–2026. Every statistical table is a JPG (`html/C24-06.jpg`); only each chapter's 简要说明 (HTML) and 主要统计指标解释 (PDF) are machine-readable. Chapter 24 「公共管理、社会保障和社会组织」 has 31 tables, but only eight are by region — 24-6 traffic accidents, 24-22 trade unions, and 24-25 to 24-31 social insurance. Criminal cases, public-order cases, procuratorate and court caseloads (including administrative first-instance cases), legal services and labour arbitration are national totals only, so a provincial justice or public-order panel cannot be built from this chapter. Data years also vary within a volume: most tables say 2025, but 8-1, 8-20, 8-21, 3-15, 3-16 and 20-23 use 2024, the input-output tables use 2023, and a number of tables state no year at all.
- **The Hainan water-resources bulletin has an unposted latest edition.** The 2024 bulletin has been printed and is cited by city/county finance reports, but the department's site still stops at 2023, and the provincial government's 2026-05-06 answer still says it can be found there. It is also the only Hainan departmental yearbook whose tables are selectable text rather than images, and its eight sub-columns are updated very unevenly — the rural drinking-water bulletin has not moved since 2021.
- **WWBI has China, but only three years.** 2002, 2013 and 2017 — and those three years come from two different data sources, household-survey microdata for the first two and ICP administrative data for all 21 observations in 2017. China has no value for either wage-bill indicator. The WWBI codebook's own country and survey counts disagree in four places (142, 144, 202 and 211 countries; 1,050 and 1,067 surveys), and Data360 exposes only 37 of the 302 variables.
- **A published statistical system does not mean published data — the "statistical data submission and release" clause differs from system to system.** The 40 systems and designs in the column above each carry a seven-part summary, and part 7 determines availability, with wording that varies widely. Three verified examples: 《海南省新型离岸国际贸易统计报表制度》 says the monthly and annual headline data "可与省统计局等部门进行共享" with external release governed by the Statistics Law; the public safety survey design says the raw data "不得对外提供、泄露"; and the comprehensive performance-appraisal social evaluation says the results are "不对各被评单位及社会公布". Three wordings, three completely different availability outcomes — read part 7 for each one rather than assuming that a published system implies obtainable data. Also, the column gives a seven-part summary without report forms or indicator definitions; for the forms you need the full system text (such as the 国统字〔2024〕37号 .doc). The national statistical reporting systems on page 2 of the column (fixed-asset investment, real estate development, industry, energy, enterprise R&D, enterprise innovation) are still the 2021 editions and the GDP accounting system is the 2019 edition — state the edition year when citing.
- **Hainan coverage is still unverified for two surveys, CMDS and CEPS.** CEPS has published only its sampling-frame structure (15 of 2,870 counties nationwide, 3 of 18 in Shanghai, 10 of the 107 high-inflow counties) and never the province list for its 28 sampled counties; CMDS nominally covers Hainan but samples by destination weight, not equal probability by province. Both have to be asked about directly.
- **The judgments database is severely incomplete.** Published volume fell from 19.2 million in 2020 to 5.11 million in 2023, upload rates vary enormously across courts, and some cases are silently removed. Empirical judicial research must handle the missingness explicitly — "not found" is not "did not happen".
- **The Hainan Department of Ecology and Environment's monthly report is a PDF, not a data table.** A 19-unit monthly environmental-quality panel means transcribing from the PDF or writing a parser, and that collection cost belongs in the research design; the homepage live AQI table lists only 13 units and cannot be treated as the full sample.
- This is a static catalogue and does not fetch anything over the network. When it says whether something is obtainable, that is an inference from the catalogue, not a guarantee; conditionally-open data is reviewed by the data owner.
- City/county budget final accounts and 12345 sub-platform data have no unified entry point, so budget the collection cost into the proposal's research design.
- The business-environment evaluation indicator system's master table circulates on commercial document sites; the official original has to be requested from the provincial business environment construction department. Get the official version before citing any definition.
- The methods library is general methodological guidance, not any particular journal's submission requirements. The reporting requirements in `methods.json` come from a single journal, 《广东财经大学学报》; read your target journal's current submission guidelines before submitting.
- The minimum sample sizes are rules of thumb, not hard thresholds. The same method has very different power under different data-generating processes, so run your own power analysis in the end.

## License

MIT
