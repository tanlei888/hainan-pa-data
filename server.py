#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hainan-pa-data — MCP server (stdio, 零第三方依赖)

给做海南公共管理实证研究的人用：查免费数据源、看口径坑、核学位成果要求、
在开题前判断数据可得性。

只用 Python 标准库，不需要 pip install 任何东西。
任何支持 MCP 的客户端都能挂（Codex / Claude Code / Claude Desktop /
Cursor / VS Code Copilot / Gemini CLI / Zed / Devin）。

手动运行没有意义——它是给 MCP 客户端通过 stdio 调用的。
自检：python server.py --selftest
"""

from __future__ import annotations

import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

SERVER_NAME = "hainan-pa-data"
SERVER_VERSION = "0.1.0"

# 客户端请求的协议版本如果在这里，就原样回给它；否则回我们的默认版本。
SUPPORTED_PROTOCOLS = ["2026-07-28", "2025-06-18", "2025-03-26", "2024-11-05"]
DEFAULT_PROTOCOL = "2025-06-18"

# 分析单位取值。目录里没有任何微观数据源——这是 assess_feasibility 的核心结论之一。
MICRO_UNITS = {"individual", "household", "firm"}

UNIT_LABELS = {
    "individual": "个体（个人）",
    "household": "家庭",
    "firm": "企业",
    "city-county": "市县",
    "province": "省级",
    "document": "文件 / 政策文本",
    "mixed": "混合（需逐个数据集确认）",
}


# --------------------------------------------------------------------------
# 数据加载
# --------------------------------------------------------------------------

def _load(filename: str) -> dict:
    path = os.path.join(DATA_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


_CACHE: dict = {}


def data(name: str) -> dict:
    if name not in _CACHE:
        _CACHE[name] = _load(name)
    return _CACHE[name]


def sources_doc() -> dict:
    return data("sources.json")


def all_sources() -> list:
    return sources_doc().get("sources", [])


def all_topics() -> list:
    return sources_doc().get("topics", [])


def all_pitfalls() -> list:
    return data("pitfalls.json").get("pitfalls", [])


# --------------------------------------------------------------------------
# 检索辅助
# --------------------------------------------------------------------------

def _blob(obj) -> str:
    """把一个对象压成可做子串匹配的小写文本。"""
    return json.dumps(obj, ensure_ascii=False).lower()


def _is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf"


def _bigrams(token: str) -> list:
    """中文没有空格，整串做子串匹配几乎必然落空。改用字符二元组打分。"""
    chars = [c for c in token if _is_cjk(c)]
    if len(chars) < 2:
        return []
    return [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]


def _token_score(text: str, token: str) -> float:
    """单个词与文本的匹配度，0.0–1.0。整串命中直接满分。"""
    token = token.strip().lower()
    if not token:
        return 1.0
    if token in text:
        return 1.0
    grams = _bigrams(token)
    if not grams:
        return 0.0
    hit = sum(1 for g in grams if g in text)
    return hit / len(grams)


# 二元组命中比例低于此值视为不匹配
MATCH_THRESHOLD = 0.5


def _keyword_score(obj, keyword: str) -> float:
    """空格分隔的多个词按 AND：取各词得分最低者。"""
    tokens = [t for t in (keyword or "").split() if t.strip()]
    if not tokens:
        return 1.0
    text = _blob(obj)
    return min(_token_score(text, t) for t in tokens)


def _matches_keywords(obj, keyword: str) -> bool:
    return _keyword_score(obj, keyword) >= MATCH_THRESHOLD


def _valid_topics() -> set:
    return {t["id"] for t in all_topics()}


def _check_topic(topic: str | None) -> str | None:
    """校验 topic，返回错误信息或 None。"""
    if topic in (None, "", "all"):
        return None
    if topic not in _valid_topics():
        return (
            f"未知方向 '{topic}'。可用方向："
            + "、".join(f"{t['id']}（{t['name']}）" for t in all_topics())
        )
    return None


def _slim_source(s: dict) -> dict:
    """列表视图：去掉长字段，保留判断所需的。"""
    keep = [
        "id", "name", "provider", "url", "access", "cost",
        "granularity", "unit_levels", "time_span", "good_for", "verified",
    ]
    out = {k: s[k] for k in keep if k in s}
    if "scale" in s:
        # scale 里常有 warning，列表视图里只给一句摘要
        out["scale_note"] = s["scale"].get("warning") or next(
            (v for k, v in s["scale"].items() if k != "warning"), ""
        )
    out["caveat_count"] = len(s.get("caveats", []))
    return out


def _ok(payload) -> dict:
    return {
        "content": [
            {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
        ]
    }


def _err(message: str) -> dict:
    return {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    }


# --------------------------------------------------------------------------
# 工具实现
# --------------------------------------------------------------------------

def tool_list_topics(_args: dict) -> dict:
    topics = []
    for t in all_topics():
        n = sum(1 for s in all_sources() if t["id"] in s.get("related_topics", []))
        topics.append({**t, "source_count": n})
    return _ok({
        "topics": topics,
        "principle": sources_doc()["meta"].get("principle"),
        "updated": sources_doc()["meta"]["updated"],
    })


def tool_find_data_sources(args: dict) -> dict:
    topic = args.get("topic")
    err = _check_topic(topic)
    if err:
        return _err(err)

    keyword = args.get("keyword", "")
    hits = []
    for s in all_sources():
        if topic and topic != "all" and topic not in s.get("related_topics", []):
            continue
        score = _keyword_score(s, keyword)
        if score < MATCH_THRESHOLD:
            continue
        entry = _slim_source(s)
        entry["match_score"] = round(score, 2)
        hits.append(entry)

    hits.sort(key=lambda x: -x["match_score"])

    result = {
        "query": {"topic": topic or "all", "keyword": keyword},
        "match_count": len(hits),
        "sources": hits,
    }
    if not hits:
        result["hint"] = (
            "没有匹配项。换个关键词，或用 list_topics 看有哪些方向。"
            "注意：本目录只收免费公开数据源，买来的二手数据包不在其中。"
        )
    return _ok(result)


def tool_get_source(args: dict) -> dict:
    sid = args.get("source_id", "")
    for s in all_sources():
        if s["id"] == sid:
            return _ok(s)
    return _err(
        f"没有 id 为 '{sid}' 的数据源。可用 id："
        + "、".join(s["id"] for s in all_sources())
    )


def tool_list_pitfalls(args: dict) -> dict:
    topic = args.get("topic")
    err = _check_topic(topic)
    if err:
        return _err(err)

    severity = args.get("severity")
    if severity and severity not in ("high", "medium", "low"):
        return _err("severity 只能是 high / medium / low，或不传。")

    keyword = args.get("keyword", "")
    hits = []
    for p in all_pitfalls():
        if topic and topic != "all" and topic not in p.get("topics", []):
            continue
        if severity and p.get("severity") != severity:
            continue
        if not _matches_keywords(p, keyword):
            continue
        hits.append(p)

    return _ok({
        "query": {"topic": topic or "all", "severity": severity or "any", "keyword": keyword},
        "match_count": len(hits),
        "pitfalls": hits,
        "note": data("pitfalls.json")["meta"].get("how_to_use"),
    })


def tool_get_degree_requirements(_args: dict) -> dict:
    doc = data("requirements.json")
    return _ok({
        "warning": doc["meta"]["warning"],
        "program": doc["program"],
        "degree_requirements": doc["degree_requirements"],
        "needs_confirmation": doc.get("needs_confirmation", []),
    })


def tool_get_opening_report_rules(_args: dict) -> dict:
    doc = data("requirements.json")
    return _ok({
        "opening_report": doc["opening_report"],
        "local_resources": doc.get("local_resources", []),
    })


def tool_list_journals(args: dict) -> dict:
    doc = data("journals.json")
    category = args.get("category")
    journals = doc["journals"]
    if category:
        journals = [j for j in journals if category in j.get("category", "")]
    return _ok({
        "cssci_version": doc["cssci_2025_2026"],
        "filter": {"category": category or "all"},
        "match_count": len(journals),
        "journals": journals,
        "existing_open_source_skills": doc["existing_open_source_skills"],
        "journal_style_notes": doc["journal_style_notes"],
        "disclaimer": doc["meta"]["disclaimer"],
    })


def tool_assess_feasibility(args: dict) -> dict:
    """
    开题前的数据可得性预判：给定想测的东西和期望的分析单位，
    返回能支撑的数据源、粒度限制、相关口径坑，以及明确「拿不到」的部分。
    """
    measures = (args.get("measures") or "").strip()
    if not measures:
        return _err("measures 不能为空：用一句话说明你想测什么（因变量/自变量）。")

    topic = args.get("topic")
    err = _check_topic(topic)
    if err:
        return _err(err)

    unit = args.get("unit_of_analysis") or ""
    if unit and unit not in UNIT_LABELS:
        return _err(
            "unit_of_analysis 只能是："
            + "、".join(f"{k}（{v}）" for k, v in UNIT_LABELS.items())
        )

    supporting, wrong_granularity = [], []
    for s in all_sources():
        if topic and topic != "all" and topic not in s.get("related_topics", []):
            continue
        score = _keyword_score(s, measures)
        if score < MATCH_THRESHOLD:
            continue
        levels = s.get("unit_levels", [])
        entry = {
            "id": s["id"],
            "name": s["name"],
            "match_score": round(score, 2),
            "unit_levels": levels,
            "granularity": s.get("granularity"),
            "access": s.get("access"),
            "time_span": s.get("time_span"),
        }
        if unit and levels and unit not in levels:
            wrong_granularity.append(entry)
        else:
            supporting.append(entry)

    supporting.sort(key=lambda x: -x["match_score"])
    wrong_granularity.sort(key=lambda x: -x["match_score"])

    warnings = []
    if not supporting and not wrong_granularity:
        warnings.append(
            "目录里没有直接匹配「"
            + measures
            + "」的数据源。这不代表海南没有这个数据，只代表本目录没收录。"
            "先跑 list_topics 看方向，再换更具体的说法（比如写「政务服务」「低保」「事故起数」）。"
        )
    if unit in MICRO_UNITS:
        warnings.append(
            f"你要的分析单位是「{UNIT_LABELS[unit]}」，但本目录中没有任何微观数据源。"
            "个体/家庭/企业层面的数据只有两条路：自己发问卷（成本高、周期长），"
            "或通过正式渠道向数据持有部门申请（周期不可控）。"
            "如果这是核心变量，建议现在就重新考虑选题或改用宏观层面设计。"
        )

    relevant_pitfalls = []
    for p in all_pitfalls():
        if topic and topic != "all" and topic not in p.get("topics", []):
            continue
        if not _matches_keywords(p, measures):
            continue
        relevant_pitfalls.append({
            "title": p["title"],
            "severity": p["severity"],
            "right_way": p.get("right_way"),
            "evidence_url": p.get("evidence_url"),
        })

    return _ok({
        "query": {
            "measures": measures,
            "topic": topic or "all",
            "unit_of_analysis": unit or "未指定",
        },
        "supporting_sources": supporting,
        "granularity_mismatch": wrong_granularity,
        "warnings": warnings,
        "relevant_pitfalls": relevant_pitfalls,
        "next_steps": [
            "逐个打开 supporting_sources 的 url，确认年份是否连续、粒度是否真的到你要的层级",
            "需要申请的数据（有条件开放类）尽早提交申请，审核周期不可控",
            "把「数据截止时点」写进开题报告，避免论文被判数据滞后",
            "引用任何数字前，先用 list_pitfalls 核对口径",
        ],
        "note": (
            "这是基于目录的静态判断，不等于数据一定拿得到。"
            "有条件开放类数据由数源单位审核；校内资源取决于导师与学院安排。"
        ),
    })


TOOLS = [
    {
        "name": "list_topics",
        "description": "列出海南公共管理实证研究的几个方向（政策文本量化、营商环境与数字政府、社会保障、应急管理、土地资源管理），以及每个方向下有多少个免费数据源。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "find_data_sources",
        "description": "按方向和关键词查海南的免费公开数据源。返回粒度、时间跨度、获取方式、注意事项数量。买来的二手数据包不在目录内。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "方向 id：policy-text / business-env / social-security / emergency / land。不传或传 all 表示全部。",
                },
                "keyword": {
                    "type": "string",
                    "description": "关键词，空格分隔时按 AND 匹配。",
                },
            },
        },
    },
    {
        "name": "get_source",
        "description": "按 id 取某个数据源的完整条目，含字段清单、适用选题、全部注意事项、口径警告、原始出处与核验日期。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {
                    "type": "string",
                    "description": "数据源 id，例如 hnftp-policy-library、hainan-yearbook。",
                }
            },
            "required": ["source_id"],
        },
    },
    {
        "name": "list_pitfalls",
        "description": "列出口径坑与数据陷阱：同一指标两套官方数字、初版与定稿数据混用、统计符号误读、样本过小、买数据的学术不端风险等。每条给出错误做法、正确做法和原始出处。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "方向 id，不传表示全部。"},
                "severity": {
                    "type": "string",
                    "enum": ["high", "medium", "low"],
                    "description": "只列某一严重程度。",
                },
                "keyword": {"type": "string", "description": "关键词，空格分隔按 AND 匹配。"},
            },
        },
    },
    {
        "name": "get_degree_requirements",
        "description": "海南大学 120400 公共管理学（学术型硕士）的学位科研成果要求：四条路径、附加条件、查新报告要求、兜底评审路径。含「版本可能已修订」的警告。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_opening_report_rules",
        "description": "海南大学学位论文开题规范：规范文件与模板下载链接、选题不得随意更改的规则、学院 2026 年提出的「五关」标准，以及校内可用的研究资源。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_journals",
        "description": "公共管理方向的 CSSCI（2025–2026）来源期刊，含本校《海南大学学报（人文社会科学版）》。附现有开源期刊 skill 的覆盖缺口与投稿体例要求。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "按类别筛：政治学 / 管理学 / 高校学报。不传表示全部。",
                }
            },
        },
    },
    {
        "name": "assess_feasibility",
        "description": "开题前的数据可得性预判。给出想测的变量和期望的分析单位，返回能支撑的数据源、粒度不匹配的数据源、相关口径坑，以及明确拿不到的部分（例如个体层面数据在公开渠道不存在）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "measures": {
                    "type": "string",
                    "description": "想测什么，一句话，例如「市县政务服务效能」「政策工具强度」「低保标准提高的政策效应」。",
                },
                "topic": {"type": "string", "description": "方向 id，不传表示全部。"},
                "unit_of_analysis": {
                    "type": "string",
                    "enum": [
                        "individual", "household", "firm",
                        "city-county", "province", "document", "mixed",
                    ],
                    "description": "期望的分析单位。",
                },
            },
            "required": ["measures"],
        },
    },
]

HANDLERS = {
    "list_topics": tool_list_topics,
    "find_data_sources": tool_find_data_sources,
    "get_source": tool_get_source,
    "list_pitfalls": tool_list_pitfalls,
    "get_degree_requirements": tool_get_degree_requirements,
    "get_opening_report_rules": tool_get_opening_report_rules,
    "list_journals": tool_list_journals,
    "assess_feasibility": tool_assess_feasibility,
}


# --------------------------------------------------------------------------
# JSON-RPC over stdio
# --------------------------------------------------------------------------

def _send(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id, result) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def handle(msg: dict) -> None:
    method = msg.get("method")
    req_id = msg.get("id")

    # 通知（没有 id）不需要回复
    if req_id is None:
        return

    if method == "initialize":
        client_proto = (msg.get("params") or {}).get("protocolVersion")
        proto = client_proto if client_proto in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        _result(req_id, {
            "protocolVersion": proto,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    elif method == "ping":
        _result(req_id, {})
    elif method == "tools/list":
        _result(req_id, {"tools": TOOLS})
    elif method == "resources/list":
        _result(req_id, {"resources": []})
    elif method == "prompts/list":
        _result(req_id, {"prompts": []})
    elif method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        handler = HANDLERS.get(name)
        if handler is None:
            _error(req_id, -32602, f"未知工具：{name}")
            return
        try:
            _result(req_id, handler(params.get("arguments") or {}))
        except Exception as exc:  # 工具内部出错也要让模型看到原因
            _result(req_id, _err(f"{name} 执行出错：{type(exc).__name__}: {exc}"))
    else:
        _error(req_id, -32601, f"不支持的方法：{method}")


def main() -> None:
    # Windows 默认编码可能是 GBK，MCP 走 UTF-8，必须显式改过来。
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _error(None, -32700, "JSON 解析失败")
            continue
        if isinstance(msg, dict):
            handle(msg)


# --------------------------------------------------------------------------
# 自检
# --------------------------------------------------------------------------

def selftest() -> int:
    ok = True

    def check(label: str, cond: bool) -> None:
        nonlocal ok
        print(("  PASS  " if cond else "  FAIL  ") + label)
        ok = ok and cond

    print("数据文件")
    for name in ("sources.json", "pitfalls.json", "requirements.json", "journals.json"):
        try:
            data(name)
            check(f"加载 {name}", True)
        except Exception as exc:
            check(f"加载 {name} — {exc}", False)

    print("结构")
    srcs = all_sources()
    check(f"数据源 {len(srcs)} 个", len(srcs) > 0)
    check("每个数据源都有 evidence_url", all(s.get("evidence_url") for s in srcs))
    check("每个数据源都有 verified", all(s.get("verified") for s in srcs))
    check("每个数据源都有 unit_levels", all(s.get("unit_levels") for s in srcs))
    ids = [s["id"] for s in srcs]
    check("数据源 id 无重复", len(ids) == len(set(ids)))

    topic_ids = _valid_topics()
    bad = [
        s["id"] for s in srcs
        if set(s.get("related_topics", [])) - topic_ids
    ]
    check("related_topics 都指向已定义方向", not bad)
    bad_p = [
        p["id"] for p in all_pitfalls()
        if set(p.get("topics", [])) - topic_ids
    ]
    check("pitfalls 的 topics 都指向已定义方向", not bad_p)
    check("每个口径坑都有 evidence_url", all(p.get("evidence_url") for p in all_pitfalls()))

    print("工具")
    for t in TOOLS:
        check(f"已注册 {t['name']}", t["name"] in HANDLERS)

    print("行为")
    topics_out = json.loads(tool_list_topics({})["content"][0]["text"])["topics"]
    check("list_topics 返回 5 个方向", len(topics_out) == 5)
    check("每个方向都有数据源", all(t["source_count"] > 0 for t in topics_out))
    r = tool_find_data_sources({"topic": "policy-text"})
    check("find_data_sources(policy-text) 有结果", '"match_count"' in r["content"][0]["text"])
    r = tool_find_data_sources({"keyword": "政务服务效能"})
    check("中文长词能匹配到数据源", '"match_count": 0' not in r["content"][0]["text"])
    r = tool_find_data_sources({"topic": "nonexistent"})
    check("未知方向返回 isError", r.get("isError") is True)
    r = tool_get_source({"source_id": "nope"})
    check("未知 source_id 返回 isError", r.get("isError") is True)
    r = tool_assess_feasibility({"measures": "政策工具强度", "unit_of_analysis": "individual"})
    text = r["content"][0]["text"]
    check("个体层面触发「拿不到」警告", "没有任何微观数据源" in text)
    r = tool_assess_feasibility({"measures": ""})
    check("空 measures 返回 isError", r.get("isError") is True)

    print("\n" + ("全部通过" if ok else "有失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    main()
