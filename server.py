#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hainan-pa-data — MCP server (stdio, 零第三方依赖)

给做海南公共管理实证研究的人用：查免费数据源、看口径坑、选实证方法、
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
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

SERVER_NAME = "hainan-pa-data"
SERVER_VERSION = "0.21.0"

# 客户端请求的协议版本如果在这里，就原样回给它；否则回我们的默认版本。
SUPPORTED_PROTOCOLS = ["2026-07-28", "2025-06-18", "2025-03-26", "2024-11-05"]
DEFAULT_PROTOCOL = "2025-06-18"

INSTRUCTIONS = (
    "海南公共管理实证研究数据源目录（只读）。选题/开题前先用 assess_feasibility 判断数据可得性；找数据源用 find_data_sources，拿到 id 后用 get_source 看完整条目与注意事项；引用任何统计数字前先用 list_pitfalls 核对口径（默认返回精简列表，detail=true 取全文）；做市县面板前先调 list_cities；选方法用 recommend_method + get_method；结果不显著用 diagnose_insignificance。目录只收官方或权威机构发布、可回溯核验的数据源；每条带 evidence_url 与 verified 日期，引用前回原出处复核。"
)

# 分析单位取值。海南本地源里没有微观数据源——全国性调查里有，但多数不覆盖海南。
MICRO_UNITS = {"individual", "household", "firm"}

SCOPES = ("hainan", "national", "international")
SCOPE_LABELS = {
    "hainan": "海南省内",
    "national": "中国国家级",
    "international": "国际",
}

UNIT_LABELS = {
    "individual": "个体（个人）",
    "household": "家庭",
    "firm": "企业",
    "city-county": "市县（19 个市、县、自治县）",
    "district": "市辖区 / 乡镇 / 园区（比市县更细）",
    "province": "省级",
    "country": "国家 / 经济体（国际比较用）",
    "grid": "栅格像元（遥感）",
    "document": "文件 / 政策文本",
    "mixed": "混合（需逐个数据集确认）",
}

# 微观数据源现状：海南本地一个都没有，全国性调查有但多数不覆盖海南。
MICRO_WARNING = (
    "海南本地的公开数据里没有这个层面的微观数据源，命中的都是全国性或国际调查。"
    "它们有两个硬约束：一是多数不覆盖海南（CFPS、CHARLS、CLDS 明确排除海南），"
    "二是公开数据只到省级、不给省级以下地址，做不了市县面板。"
    "选题前先跑 list_pitfalls 看 national-surveys-hainan-coverage 和 "
    "micro-survey-no-subprovincial-address。"
)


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


def methods_doc() -> dict:
    return data("methods.json")


def all_methods() -> list:
    return methods_doc().get("methods", [])


def all_question_types() -> list:
    return methods_doc().get("question_types", [])


def diagnostics_doc() -> dict:
    return data("diagnostics.json")


# --------------------------------------------------------------------------
# 检索辅助
# --------------------------------------------------------------------------

# 数据对象来自缓存的 JSON，生命周期与进程一致，按 id 缓存压好的文本，
# 避免每次查询对每个对象重新 json.dumps（Worker 版在 isolate 启动时预计算）。
_BLOB_CACHE: dict = {}


def _blob(obj) -> str:
    """把一个对象压成可做子串匹配的小写文本（结果缓存）。"""
    key = id(obj)
    hit = _BLOB_CACHE.get(key)
    if hit is not None and hit[0] is obj:
        return hit[1]
    text = json.dumps(obj, ensure_ascii=False).lower()
    _BLOB_CACHE[key] = (obj, text)
    return text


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
        "id", "scope", "name", "provider", "url", "access", "cost",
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


def _slim_pitfall(p: dict) -> dict:
    """口径坑的列表视图：只给判断相关性所需的，detail=true 才给全文。"""
    keep = ["id", "title", "severity", "topics", "verified"]
    return {k: p[k] for k in keep if k in p}


PITFALL_DEFAULT_LIMIT = 30
PITFALL_MAX_LIMIT = 200


def _parse_limit(raw) -> int | None:
    """解析 limit 参数；合法返回钳制后的值，非法返回 None。"""
    if raw is None:
        return PITFALL_DEFAULT_LIMIT
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    if raw < 1:
        return None
    return min(raw, PITFALL_MAX_LIMIT)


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

    unit = args.get("unit_of_analysis") or ""
    if unit and unit not in UNIT_LABELS:
        return _err(
            "unit_of_analysis 只能是："
            + "、".join(f"{k}（{v}）" for k, v in UNIT_LABELS.items())
        )

    scope = args.get("scope") or ""
    if scope and scope not in SCOPES:
        return _err(
            "scope 只能是："
            + "、".join(f"{k}（{v}）" for k, v in SCOPE_LABELS.items())
        )

    keyword = args.get("keyword", "")
    hits = []
    for s in all_sources():
        if topic and topic != "all" and topic not in s.get("related_topics", []):
            continue
        if scope and s.get("scope") != scope:
            continue
        levels = s.get("unit_levels", [])
        if unit and levels and unit not in levels:
            continue
        score = _keyword_score(s, keyword)
        if score < MATCH_THRESHOLD:
            continue
        entry = _slim_source(s)
        entry["match_score"] = round(score, 2)
        hits.append(entry)

    hits.sort(key=lambda x: -x["match_score"])

    result = {
        "query": {
            "topic": topic or "all",
            "keyword": keyword,
            "unit_of_analysis": unit or "未指定",
            "scope": scope or "未指定",
        },
        "match_count": len(hits),
        "sources": hits,
    }
    if not hits:
        result["hint"] = (
            "没有匹配项。换个关键词，或用 list_topics 看有哪些方向。"
            "注意：本目录只收官方或权威机构发布的可核验数据源，买来的二手数据包不在其中。"
        )
    if unit in MICRO_UNITS:
        result["warning"] = f"你按「{UNIT_LABELS[unit]}」筛过。{MICRO_WARNING}"
    return _ok(result)


def tool_list_cities(_args: dict) -> dict:
    doc = sources_doc().get("cities")
    if not doc:
        return _err("数据文件里没有 cities 字段，请检查 data/sources.json。")

    reaching = []
    for s in all_sources():
        levels = s.get("unit_levels", [])
        if "city-county" in levels or "district" in levels:
            reaching.append({
                "id": s["id"],
                "name": s["name"],
                "unit_levels": levels,
                "granularity": s.get("granularity"),
            })

    return _ok({
        "city_count": doc.get("count"),
        "cities": doc.get("cities", []),
        "regions": doc.get("regions", []),
        "caveats": doc.get("caveats", []),
        "sources_reaching_city_county": reaching,
        "source_count_reaching_city_county": len(reaching),
        "how_to_use": (
            "做市县级面板前先看这里：19 个市县名单、官方经济圈分组（可直接当区域变量）、"
            "以及哪些数据源真能下到市县。注意三沙市数据大量缺失，"
            "做 18 市县基准 + 19 市县稳健性检验是常见做法。"
        ),
    })


def tool_get_source(args: dict) -> dict:
    sid = args.get("source_id", "")
    for s in all_sources():
        if s["id"] == sid:
            return _ok(s)
    needle = str(sid).lower()
    similar = [
        s["id"] for s in all_sources()
        if needle and (needle in s["id"] or s["id"] in needle)
    ][:5]
    hint = (
        "相近的 id：" + "、".join(similar) + "。"
        if similar
        else "先用 find_data_sources 按关键词查，拿到 id 再调本工具。"
    )
    return _err(f"没有 id 为 '{sid}' 的数据源。{hint}")


def tool_list_pitfalls(args: dict) -> dict:
    topic = args.get("topic")
    err = _check_topic(topic)
    if err:
        return _err(err)

    severity = args.get("severity")
    if severity and severity not in ("high", "medium", "low"):
        return _err("severity 只能是 high / medium / low，或不传。")

    limit = _parse_limit(args.get("limit"))
    if limit is None:
        return _err(f"limit 必须是 1–{PITFALL_MAX_LIMIT} 的整数，或不传（默认 {PITFALL_DEFAULT_LIMIT}）。")
    detail = args.get("detail") is True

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

    page = hits[:limit]
    result = {
        "query": {
            "topic": topic or "all", "severity": severity or "any",
            "keyword": keyword, "limit": limit, "detail": detail,
        },
        "match_count": len(hits),
        "returned_count": len(page),
        "pitfalls": page if detail else [_slim_pitfall(p) for p in page],
        "note": data("pitfalls.json")["meta"].get("how_to_use"),
    }
    if len(hits) > len(page):
        result["hint"] = (
            f"还有 {len(hits) - len(page)} 条未返回。用 topic/severity/keyword 缩小范围，"
            f"或加大 limit（上限 {PITFALL_MAX_LIMIT}）。"
        )
    if not detail:
        result["detail_hint"] = "当前是精简列表（id/标题/严重程度/方向）；传 detail=true 返回错误做法、正确做法与原始出处全文。"
    return _ok(result)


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
            f"你要的分析单位是「{UNIT_LABELS[unit]}」。{MICRO_WARNING}"
            "真正在海南做个体或企业层面的数据只有两条路：自己发问卷（成本高、周期长），"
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


# ---- 方法库与不显著排查 ----

def _valid_question_types() -> set:
    return {q["id"] for q in all_question_types()}


def _check_question_type(qt: str | None) -> str | None:
    """校验 question_type，返回错误信息或 None。"""
    if qt in (None, "", "all"):
        return None
    if qt not in _valid_question_types():
        return (
            f"未知问题类型 '{qt}'。可用类型："
            + "、".join(f"{q['id']}（{q['name']}）" for q in all_question_types())
        )
    return None


def _slim_method(m: dict) -> dict:
    """列表视图：给够判断所需的，完整条目走 get_method。"""
    keep = [
        "id", "name", "aliases", "question_types",
        "unit_levels", "min_sample", "hainan_note",
    ]
    out = {k: m[k] for k in keep if k in m}
    out["failure_count"] = len(m.get("common_failures", []))
    return out


def tool_recommend_method(args: dict) -> dict:
    """
    按研究问题类型、分析单位、是否分批实施推荐方法。
    重点不是「哪个方法高级」，而是前提假设和常见失败原因。
    """
    qt = args.get("question_type")
    err = _check_question_type(qt)
    if err:
        return _err(err)

    unit = args.get("unit_of_analysis") or ""
    if unit and unit not in UNIT_LABELS:
        return _err(
            "unit_of_analysis 只能是："
            + "、".join(f"{k}（{v}）" for k, v in UNIT_LABELS.items())
        )

    staggered = bool(args.get("staggered_treatment"))
    keyword = args.get("keyword", "")

    hits = []
    for m in all_methods():
        if qt and qt != "all" and qt not in m.get("question_types", []):
            continue
        levels = m.get("unit_levels", [])
        if unit and levels and unit not in levels:
            continue
        score = _keyword_score(m, keyword)
        if score < MATCH_THRESHOLD:
            continue
        entry = _slim_method(m)
        entry["match_score"] = round(score, 2)
        hits.append(entry)

    hits.sort(key=lambda x: -x["match_score"])

    warnings = []
    if staggered:
        warnings.append(
            "政策分批实施时，双向固定效应（TWFE）不能作为唯一结论。"
            "TWFE 是若干 2×2 比较的加权平均，其中包含「已处理组当对照组」的禁止比较，"
            "处理效应异质时可能给出误导性的量级甚至符号相反的估计。"
            "应把 did-staggered（CS / SA / BJS）作为主结果，或至少作为稳健性检验。"
        )
    if unit in MICRO_UNITS:
        warnings.append(
            f"你的分析单位是「{UNIT_LABELS[unit]}」。全国性调查能提供这个层面的数据，"
            "但多数不覆盖海南，公开数据也只到省级。"
            "如果变量来自 CGSS、CSS、CHFS 这类调查，方法上要按调查设计走 survey-sem 并使用抽样权重；"
            "如果是自己发问卷或正式申请来的数据，路径要自己设计。"
        )
    if not hits:
        warnings.append(
            "没有匹配的方法。放宽 question_type 或 unit_of_analysis，"
            "或用 get_method 直接查某个方法的完整条目。"
        )

    return _ok({
        "query": {
            "question_type": qt or "all",
            "unit_of_analysis": unit or "未指定",
            "staggered_treatment": staggered,
            "keyword": keyword,
        },
        "match_count": len(hits),
        "methods": hits,
        "warnings": warnings,
        "reporting_requirements": methods_doc().get("reporting_requirements"),
        "principle": methods_doc()["meta"].get("principle"),
        "next_steps": [
            "对候选方法调 get_method，看完整的前提假设、常见失败原因和不适用情形",
            "把 key_assumptions 逐条对照你的研究设计，写进开题报告的方法部分",
            "common_failures 是审稿人最爱问的地方，提前想好怎么答",
            "方法选定后，用 assess_feasibility 核数据能不能支撑这个设计",
        ],
    })


def tool_get_method(args: dict) -> dict:
    mid = args.get("method_id", "")
    for m in all_methods():
        if m["id"] == mid:
            return _ok(m)
    return _err(
        f"没有 id 为 '{mid}' 的方法。可用 id："
        + "、".join(m["id"] for m in all_methods())
    )


def tool_diagnose_insignificance(args: dict) -> dict:
    """
    结果不显著怎么查、怎么写。返回六步排查清单、禁止动作、
    三种证据状态的写法、合规表述模板与功效要点。
    """
    method_ref = (args.get("method") or "").strip()
    staggered = bool(args.get("staggered_treatment"))
    keyword = (args.get("keyword") or "").strip()

    doc = diagnostics_doc()
    steps = doc.get("six_steps", [])
    if keyword:
        matched = [s for s in steps if _matches_keywords(s, keyword)]
        if matched:
            steps = matched

    matched_method = None
    if method_ref:
        ref_low = method_ref.lower()
        for m in all_methods():
            aliases = [a.lower() for a in m.get("aliases", [])]
            if m["id"] == method_ref or ref_low in aliases:
                matched_method = {
                    "id": m["id"],
                    "name": m["name"],
                    "key_assumptions": m.get("key_assumptions", []),
                    "common_failures": m.get("common_failures", []),
                    "not_for": m.get("not_for", []),
                }
                break

    result = {
        "principle": doc["meta"]["principle"],
        "query": {
            "method": method_ref or "未指定",
            "staggered_treatment": staggered,
            "keyword": keyword or "未指定",
        },
        "matched_method": matched_method,
        "six_steps": steps,
        "three_states": doc.get("three_states", []),
        "forbidden_actions": doc.get("forbidden_actions", []),
        "compliant_phrases": doc.get("compliant_phrases", []),
        "power_notes": doc.get("power_notes"),
        "value_of_null": doc.get("value_of_null"),
        "reviewer_view": doc.get("reviewer_view"),
    }
    if staggered:
        result["staggered_did_special"] = doc.get("staggered_did_special")
    result["note"] = (
        "排查顺序不要跳步：先把第一步的基础错误排除干净，再谈功效和设计问题。"
        "forbidden_actions 里的动作不只是不体面——"
        "涉及伪造、篡改或选择性隐瞒会触及科研失信。"
    )
    return _ok(result)


TOOLS = [
    {
        "name": "list_topics",
        "description": "列出海南公共管理实证研究的几个方向（政策文本量化、营商环境与数字政府、社会保障、应急管理、土地资源管理），以及每个方向下有多少个免费数据源。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "find_data_sources",
        "description": "按方向、关键词、分析单位、数据范围查数据源。返回粒度、时间跨度、获取方式、注意事项数量。买来的二手数据包不在目录内。加 unit_of_analysis=city-county 可以只留下真能下到 19 个市县的源；加 scope=hainan 可以只留海南本地源（默认含国家级与国际源）。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "方向 id：policy-text / business-env / social-security / emergency / land / literature。不传或传 all 表示全部。",
                },
                "keyword": {
                    "type": "string",
                    "description": "关键词，空格分隔时按 AND 匹配。",
                },
                "unit_of_analysis": {
                    "type": "string",
                    "enum": [
                        "individual", "household", "firm",
                        "city-county", "district", "province", "country", "grid", "document", "mixed",
                    ],
                    "description": "只返回能下到这个分析单位的源。city-county 是 19 个市县，district 是市辖区/乡镇/园区，country 是国家/经济体，grid 是遥感栅格像元。",
                },
                "scope": {
                    "type": "string",
                    "enum": ["hainan", "national", "international"],
                    "description": "按数据范围筛：hainan 海南省内、national 中国国家级、international 国际。不传表示全部。",
                },
            },
        },
    },
    {
        "name": "list_cities",
        "description": "海南 19 个市、县、自治县名单，官方经济圈分组（海口经济圈/三亚经济圈/儋洋经济圈/滨海城市带/中部生态保育区，可直接当区域变量），以及哪些数据源真能下到市县级。做市县面板前先调这个。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_source",
        "description": "按 id 取某个数据源的完整条目，含字段清单、适用选题、全部注意事项、口径警告、原始出处与核验日期。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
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
        "description": "列出口径坑与数据陷阱：同一指标两套官方数字、初版与定稿数据混用、统计符号误读、样本过小、二手数据包不可核验等。默认返回精简列表（最多 30 条），传 detail=true 返回错误做法、正确做法和原始出处全文。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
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
                "limit": {
                    "type": "integer", "minimum": 1, "maximum": 200,
                    "description": "最多返回几条，默认 30，上限 200。",
                },
                "detail": {
                    "type": "boolean",
                    "description": "true 时返回每条全文（detail/wrong_way/right_way/evidence_url）；默认精简列表。",
                },
            },
        },
    },
    {
        "name": "list_journals",
        "description": "公共管理方向的 CSSCI（2025–2026）来源期刊。附现有开源期刊 skill 的覆盖缺口与投稿体例要求。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "按类别筛：政治学 / 管理学。不传表示全部。",
                }
            },
        },
    },
    {
        "name": "assess_feasibility",
        "description": "开题前的数据可得性预判。给出想测的变量和期望的分析单位，返回能支撑的数据源、粒度不匹配的数据源、相关口径坑，以及明确拿不到的部分（例如个体层面数据在公开渠道不存在）。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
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
                        "city-county", "district", "province", "country", "grid", "document", "mixed",
                    ],
                    "description": "期望的分析单位。",
                },
            },
            "required": ["measures"],
        },
    },
    {
        "name": "recommend_method",
        "description": "按研究问题类型、分析单位、是否分批实施推荐实证方法。每个方法给出样本量下限和海南特定提醒。返回前提假设数量与常见失败原因数量，完整条目用 get_method 查。政策分批实施时会给 TWFE 的警告。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "question_type": {
                    "type": "string",
                    "enum": [
                        "causal-policy", "association", "description",
                        "evaluation", "text-analysis", "mechanism", "qualitative",
                    ],
                    "description": "研究问题类型：causal-policy 政策效应评估 / association 影响因素 / description 描述现状 / evaluation 指数构建 / text-analysis 文本量化 / mechanism 作用机制 / qualitative 定性案例。不传表示全部。",
                },
                "unit_of_analysis": {
                    "type": "string",
                    "enum": [
                        "individual", "household", "firm",
                        "city-county", "district", "province", "country", "grid", "document", "mixed",
                    ],
                    "description": "分析单位。个体/家庭/企业层面会额外提示海南覆盖与省级以下地址的限制。",
                },
                "staggered_treatment": {
                    "type": "boolean",
                    "description": "政策是否分批、分地区先后实施。为 true 时会警告双向固定效应不能作为唯一结论。",
                },
                "keyword": {
                    "type": "string",
                    "description": "可选关键词补充，空格分隔按 AND 匹配。",
                },
            },
        },
    },
    {
        "name": "get_method",
        "description": "按 id 取某个方法的完整条目：适用问题、需要的数据条件、样本量下限、前提假设、常见失败原因、不适用情形、海南特定提醒、软件命令、原始出处与核验日期。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "method_id": {
                    "type": "string",
                    "description": "方法 id，例如 panel-fe、did-staggered、mechanism-two-step、survey-sem。",
                }
            },
            "required": ["method_id"],
        },
    },
    {
        "name": "diagnose_insignificance",
        "description": "结果不显著怎么查、怎么写。返回六步排查清单（先排除基础错误，再谈功效与设计）、三种证据状态的写法、禁止动作（涉及科研失信）、合规表述模板、统计功效要点与审稿人视角。传 staggered_treatment=true 会附交叠 DID 的特别提醒。",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "method": {
                    "type": "string",
                    "description": "正在用的方法 id 或常见叫法（如 did-staggered、TWFE、PSM-DID）。匹配上会附该方法自己的常见失败原因。",
                },
                "staggered_treatment": {
                    "type": "boolean",
                    "description": "政策是否分批实施。为 true 时附交叠 DID 的特别提醒（TWFE 换 CS/SA 后标准误变宽导致不显著，是更诚实的推断而非算错）。",
                },
                "keyword": {
                    "type": "string",
                    "description": "可选关键词，只保留相关的排查步骤，空格分隔按 AND 匹配。",
                },
            },
        },
    },
]

HANDLERS = {
    "list_topics": tool_list_topics,
    "find_data_sources": tool_find_data_sources,
    "list_cities": tool_list_cities,
    "get_source": tool_get_source,
    "list_pitfalls": tool_list_pitfalls,
    "list_journals": tool_list_journals,
    "assess_feasibility": tool_assess_feasibility,
    "recommend_method": tool_recommend_method,
    "get_method": tool_get_method,
    "diagnose_insignificance": tool_diagnose_insignificance,
}


# --------------------------------------------------------------------------
# JSON-RPC 分发（stdio 与 HTTP 共用）
# --------------------------------------------------------------------------

def _resp(req_id, result) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def dispatch(msg: dict) -> dict | None:
    """
    处理一条 JSON-RPC 消息，返回响应对象。
    通知（没有 id）不需要回复，返回 None。
    """
    method = msg.get("method")
    req_id = msg.get("id")

    if req_id is None:
        return None

    if method == "initialize":
        client_proto = (msg.get("params") or {}).get("protocolVersion")
        proto = client_proto if client_proto in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return _resp(req_id, {
            "protocolVersion": proto,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return _resp(req_id, {})
    if method == "tools/list":
        return _resp(req_id, {"tools": TOOLS})
    if method == "resources/list":
        return _resp(req_id, {"resources": []})
    if method == "prompts/list":
        return _resp(req_id, {"prompts": []})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        handler = HANDLERS.get(name)
        if handler is None:
            return _rpc_error(req_id, -32602, f"未知工具：{name}")
        try:
            return _resp(req_id, handler(params.get("arguments") or {}))
        except Exception as exc:  # 工具内部出错也要让模型看到原因
            return _resp(
                req_id,
                _err(f"{name} 执行出错：{type(exc).__name__}: {exc}"),
            )
    return _rpc_error(req_id, -32601, f"不支持的方法：{method}")


# --------------------------------------------------------------------------
# stdio 传输
# --------------------------------------------------------------------------

def _send(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main_stdio() -> None:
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
            _send(_rpc_error(None, -32700, "JSON 解析失败"))
            continue
        if isinstance(msg, dict):
            out = dispatch(msg)
            if out is not None:
                _send(out)


# --------------------------------------------------------------------------
# Streamable HTTP 传输
# --------------------------------------------------------------------------

MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"


class MCPRequestHandler(BaseHTTPRequestHandler):
    """
    MCP Streamable HTTP 传输（2025-03-26 起的新规范，取代旧的 HTTP+SSE）。

    - POST /mcp    收 JSON-RPC，回 application/json（单条或批量）
    - GET  /mcp    不提供服务端主动推送，返回 405
    - DELETE /mcp  结束会话
    - GET  /healthz 健康检查

    只用标准库，不做鉴权。本服务只读、只返回公开信息，但仍建议放在
    反向代理后面或只绑 127.0.0.1。
    """

    protocol_version = "HTTP/1.1"
    server_version = f"{SERVER_NAME}/{SERVER_VERSION}"
    sys_version = ""

    # 由 main_http 注入
    allowed_origins: set = set()

    def log_message(self, fmt, *args):  # 静默默认的 stderr 日志
        if os.environ.get("HAINAN_PA_HTTP_LOG"):
            super().log_message(fmt, *args)

    # ---- 辅助 ----

    def _send_json(self, status: int, payload, extra_headers=None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_empty(self, status: int, extra_headers=None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _cors_origin(self) -> str:
        origin = self.headers.get("Origin")
        if self.allowed_origins:
            return origin if origin in self.allowed_origins else ""
        return origin or "*"

    def _origin_ok(self) -> bool:
        """DNS 重绑定防护：Origin 头存在且不在白名单就拒绝。"""
        if not self.allowed_origins:
            return True
        origin = self.headers.get("Origin")
        return origin is None or origin in self.allowed_origins

    def _read_body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > 8 * 1024 * 1024:
            return None
        return self.rfile.read(length) if length else b""

    # ---- 方法 ----

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == HEALTH_PATH:
            self._send_json(200, {
                "status": "ok",
                "name": SERVER_NAME,
                "version": SERVER_VERSION,
                "transport": "streamable-http",
                "mcp_endpoint": MCP_PATH,
                "tool_count": len(TOOLS),
                "source_count": len(all_sources()),
                "pitfall_count": len(all_pitfalls()),
                "method_count": len(all_methods()),
            })
            return
        if path.rstrip("/") == MCP_PATH:
            # 规范允许服务端不支持 GET 的 SSE 流，返回 405 即可。
            self.send_response(405)
            self.send_header("Allow", "POST, DELETE, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_json(404, {"error": f"未知路径 {path}。MCP 端点是 {MCP_PATH}。"})

    def do_DELETE(self):
        if self.path.split("?", 1)[0].rstrip("/") != MCP_PATH:
            self._send_json(404, {"error": "未知路径"})
            return
        self._send_empty(204)

    def do_POST(self):
        if self.path.split("?", 1)[0].rstrip("/") != MCP_PATH:
            self._send_json(404, {"error": f"未知路径。MCP 端点是 {MCP_PATH}。"})
            return
        if not self._origin_ok():
            self._send_json(403, {"error": "Origin 不在白名单内。"})
            return

        raw = self._read_body()
        if raw is None:
            self._send_json(413, {"error": "请求体为空或过大。"})
            return

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(400, _rpc_error(None, -32700, f"JSON 解析失败：{exc}"))
            return

        batch = isinstance(payload, list)
        messages = payload if batch else [payload]
        if not all(isinstance(m, dict) for m in messages):
            self._send_json(400, _rpc_error(None, -32600, "请求体必须是 JSON 对象或对象数组。"))
            return

        responses = []
        session_id = None
        for msg in messages:
            out = dispatch(msg)
            if out is not None:
                responses.append(out)
                if msg.get("method") == "initialize":
                    session_id = uuid.uuid4().hex

        headers = {"Mcp-Session-Id": session_id} if session_id else None

        # 只有通知没有请求 → 202，不带响应体
        if not responses:
            self._send_empty(202, headers)
            return

        self._send_json(200, responses if batch else responses[0], headers)


def main_http(host: str, port: int, allowed_origins) -> None:
    MCPRequestHandler.allowed_origins = set(allowed_origins or [])
    httpd = ThreadingHTTPServer((host, port), MCPRequestHandler)
    shown = "localhost" if host in ("0.0.0.0", "127.0.0.1") else host
    print(f"{SERVER_NAME} v{SERVER_VERSION} — Streamable HTTP", file=sys.stderr)
    print(f"  MCP 端点   http://{shown}:{port}{MCP_PATH}", file=sys.stderr)
    print(f"  健康检查   http://{shown}:{port}{HEALTH_PATH}", file=sys.stderr)
    print(f"  绑定地址   {host}:{port}", file=sys.stderr)
    print(f"  Origin 白名单  {sorted(MCPRequestHandler.allowed_origins) or '未设置（不校验）'}", file=sys.stderr)
    print("按 Ctrl+C 停止。", file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
    finally:
        httpd.server_close()


def _parse_args(argv: list) -> dict:
    args = {
        "selftest": False,
        "http": None,
        "host": "127.0.0.1",
        "origins": [],
        "help": False,
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--selftest":
            args["selftest"] = True
        elif a == "--help" or a == "-h":
            args["help"] = True
        elif a == "--http":
            i += 1
            if i >= len(argv):
                raise SystemExit("--http 后面要跟端口号，例如 --http 8080")
            args["http"] = int(argv[i])
        elif a == "--host":
            i += 1
            if i >= len(argv):
                raise SystemExit("--host 后面要跟地址，例如 --host 0.0.0.0")
            args["host"] = argv[i]
        elif a == "--allow-origin":
            i += 1
            if i >= len(argv):
                raise SystemExit("--allow-origin 后面要跟一个 Origin")
            args["origins"].append(argv[i])
        i += 1
    return args


USAGE = f"""{SERVER_NAME} v{SERVER_VERSION} — 海南公共管理实证研究数据源导航（MCP server）

用法：
  python server.py                     stdio 模式，给 MCP 客户端调用（默认）
  python server.py --selftest          跑自检后退出
  python server.py --http 8080         Streamable HTTP 模式，绑 127.0.0.1:8080
  python server.py --http 8080 --host 0.0.0.0        对外提供（自己负责鉴权与限流）
  python server.py --http 8080 --allow-origin https://example.com   只允许指定来源

MCP 端点：POST http://<host>:<port>{MCP_PATH}
健康检查：GET  http://<host>:<port>{HEALTH_PATH}

零第三方依赖，只用 Python 标准库。
"""


# --------------------------------------------------------------------------
# 自检
# --------------------------------------------------------------------------

def _http_smoke_test() -> bool:
    """起一个临时端口，真发一次 initialize + tools/list + tools/call，验证 HTTP 传输。"""
    import threading
    import urllib.request

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), MCPRequestHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"

        with urllib.request.urlopen(base + HEALTH_PATH, timeout=10) as r:
            health = json.loads(r.read().decode("utf-8"))
        if health.get("status") != "ok":
            return False

        def post(body):
            req = urllib.request.Request(
                base + MCP_PATH,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read().decode("utf-8"))

        _, init = post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "selftest", "version": "0"}},
        })
        if init["result"]["serverInfo"]["name"] != SERVER_NAME:
            return False

        _, tools = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        if len(tools["result"]["tools"]) != len(TOOLS):
            return False

        _, call = post({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "list_cities", "arguments": {}},
        })
        payload = json.loads(call["result"]["content"][0]["text"])
        if payload.get("city_count") != 19:
            return False

        # 批量请求
        _, batch = post([
            {"jsonrpc": "2.0", "id": 4, "method": "ping"},
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
        ])
        if not isinstance(batch, list) or len(batch) != 2:
            return False

        # 只有通知 → 202 无响应体
        req = urllib.request.Request(
            base + MCP_PATH,
            data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status != 202:
                return False

        return True
    finally:
        httpd.shutdown()
        httpd.server_close()


def selftest() -> int:
    ok = True

    def check(label: str, cond: bool) -> None:
        nonlocal ok
        print(("  PASS  " if cond else "  FAIL  ") + label)
        ok = ok and cond

    print("数据文件")
    for name in ("sources.json", "pitfalls.json",
                 "journals.json", "methods.json", "diagnostics.json"):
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
    pids = [p["id"] for p in all_pitfalls()]
    check(f"口径坑 {len(pids)} 条", len(pids) > 0)
    check("口径坑 id 无重复", len(pids) == len(set(pids)))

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
    check("每个口径坑都有 right_way", all(p.get("right_way") for p in all_pitfalls()))

    valid_levels = set(UNIT_LABELS)
    bad_levels = [
        s["id"] for s in srcs
        if set(s.get("unit_levels", [])) - valid_levels
    ]
    check("unit_levels 取值都合法", not bad_levels)

    check("每个数据源都有合法 scope",
          all(s.get("scope") in SCOPES for s in srcs))
    scope_seen = {s.get("scope") for s in srcs}
    check("三种 scope 都有源", scope_seen == set(SCOPES))
    check("海南本地源不含微观单位",
          not [s["id"] for s in srcs
               if s.get("scope") == "hainan"
               and set(s.get("unit_levels", [])) & MICRO_UNITS])
    check("国家级源里有微观单位",
          any(set(s.get("unit_levels", [])) & MICRO_UNITS
              for s in srcs if s.get("scope") == "national"))

    cities = sources_doc().get("cities") or {}
    check("cities 字段存在", bool(cities))
    check("19 个市县", len(cities.get("cities", [])) == 19)
    check("市县名单无重复", len(set(cities.get("cities", []))) == 19)
    members = [m for r in cities.get("regions", []) for m in r["members"]]
    unknown = [
        m for m in members
        if not any(m.startswith(c) for c in cities.get("cities", []))
    ]
    check("经济圈成员都在 19 个市县里", not unknown)
    check("能下到市县的数据源 ≥ 5 个",
          sum(1 for s in srcs if "city-county" in s.get("unit_levels", [])) >= 5)

    print("方法库")
    ms = all_methods()
    mids = [m["id"] for m in ms]
    check(f"方法 {len(ms)} 个", len(ms) > 0)
    check("方法 id 无重复", len(mids) == len(set(mids)))
    check("每个方法都有 evidence_url", all(m.get("evidence_url") for m in ms))
    check("每个方法都有 verified", all(m.get("verified") for m in ms))
    check("每个方法都有 key_assumptions", all(m.get("key_assumptions") for m in ms))
    check("每个方法都有 common_failures", all(m.get("common_failures") for m in ms))
    check("每个方法都有 not_for", all(m.get("not_for") for m in ms))
    qtypes = _valid_question_types()
    check(f"问题类型 {len(qtypes)} 个", len(qtypes) > 0)
    bad_q = [m["id"] for m in ms if set(m.get("question_types", [])) - qtypes]
    check("方法的 question_types 都指向已定义类型", not bad_q)
    bad_ml = [m["id"] for m in ms if set(m.get("unit_levels", [])) - valid_levels]
    check("方法的 unit_levels 取值都合法", not bad_ml)
    diag = diagnostics_doc()
    check("不显著排查有六步", len(diag.get("six_steps", [])) == 6)
    check("六步序号连续", [s["step"] for s in diag.get("six_steps", [])] == [1, 2, 3, 4, 5, 6])
    check("六步每步都有 evidence_url",
          all(s.get("evidence_url") for s in diag.get("six_steps", [])))
    check("有禁止动作清单", len(diag.get("forbidden_actions", [])) > 0)
    check("有合规表述模板", len(diag.get("compliant_phrases", [])) > 0)
    check("有三种证据状态", len(diag.get("three_states", [])) == 3)

    print("工具")
    for t in TOOLS:
        check(f"已注册 {t['name']}", t["name"] in HANDLERS)
    check(f"共 {len(TOOLS)} 个工具", len(TOOLS) == len(HANDLERS))

    print("行为")
    topics_out = json.loads(tool_list_topics({})["content"][0]["text"])["topics"]
    check("list_topics 返回 6 个方向", len(topics_out) == 6)
    check("每个方向都有数据源", all(t["source_count"] > 0 for t in topics_out))
    r = tool_find_data_sources({"topic": "policy-text"})
    check("find_data_sources(policy-text) 有结果", '"match_count"' in r["content"][0]["text"])
    r = tool_find_data_sources({"keyword": "政务服务效能"})
    check("中文长词能匹配到数据源", '"match_count": 0' not in r["content"][0]["text"])
    r = tool_find_data_sources({"unit_of_analysis": "city-county"})
    cc = json.loads(r["content"][0]["text"])
    check("按 city-county 筛选有结果", cc["match_count"] >= 5)
    check("city-county 结果全是市县级",
          all("city-county" in s["unit_levels"] for s in cc["sources"]))
    r = tool_find_data_sources({"scope": "hainan"})
    sh = json.loads(r["content"][0]["text"])
    check("按 scope=hainan 筛选有结果", sh["match_count"] > 0)
    check("scope=hainan 结果全是海南源",
          all(s["scope"] == "hainan" for s in sh["sources"]))
    r = tool_find_data_sources({"scope": "international"})
    si = json.loads(r["content"][0]["text"])
    check("按 scope=international 筛选有结果", si["match_count"] > 0)
    check("scope=international 结果全是国际源",
          all(s["scope"] == "international" for s in si["sources"]))
    r = tool_find_data_sources({"scope": "national", "unit_of_analysis": "individual"})
    sn = json.loads(r["content"][0]["text"])
    check("国家级个体层面源有结果", sn["match_count"] > 0)
    r = tool_find_data_sources({"scope": "nonsense"})
    check("非法 scope 返回 isError", r.get("isError") is True)
    for u in ("country", "grid"):
        r = tool_find_data_sources({"unit_of_analysis": u})
        check(f"按 {u} 筛选有结果",
              json.loads(r["content"][0]["text"])["match_count"] > 0)
    r = tool_find_data_sources({"unit_of_analysis": "individual"})
    check("个体层面筛选给出警告", "warning" in r["content"][0]["text"])
    r = tool_find_data_sources({"unit_of_analysis": "nonsense"})
    check("非法 unit_of_analysis 返回 isError", r.get("isError") is True)
    r = tool_find_data_sources({"topic": "nonexistent"})
    check("未知方向返回 isError", r.get("isError") is True)
    r = tool_get_source({"source_id": "nope"})
    check("未知 source_id 返回 isError", r.get("isError") is True)
    check("未知 source_id 不再倾倒全部 id", len(r["content"][0]["text"]) < 200)
    pf = json.loads(tool_list_pitfalls({})["content"][0]["text"])
    check("list_pitfalls 默认限 30 条精简列表",
          pf["returned_count"] == 30 and pf["match_count"] > 30
          and "detail" not in pf["pitfalls"][0])
    pf = json.loads(tool_list_pitfalls(
        {"keyword": "12345", "detail": True})["content"][0]["text"])
    check("list_pitfalls detail=true 给全文",
          pf["pitfalls"] and isinstance(pf["pitfalls"][0].get("right_way"), str))
    check("非法 limit 返回 isError",
          tool_list_pitfalls({"limit": 0}).get("isError") is True)
    check("工具都标 readOnlyHint",
          all(t.get("annotations", {}).get("readOnlyHint") is True for t in TOOLS))
    r = tool_list_cities({})
    c = json.loads(r["content"][0]["text"])
    check("list_cities 返回 19 个市县", len(c["cities"]) == 19)
    check("list_cities 返回经济圈分组", len(c["regions"]) >= 4)
    r = tool_assess_feasibility({"measures": "政策工具强度", "unit_of_analysis": "individual"})
    text = r["content"][0]["text"]
    check("个体层面触发「海南本地没有微观源」警告",
          "海南本地的公开数据里没有这个层面的微观数据源" in text)
    r = tool_assess_feasibility({"measures": "市县政务服务效能", "unit_of_analysis": "city-county"})
    check("市县层面可行性判断有支撑源",
          '"supporting_sources": []' not in r["content"][0]["text"])
    r = tool_assess_feasibility({"measures": ""})
    check("空 measures 返回 isError", r.get("isError") is True)

    r = tool_recommend_method({"question_type": "causal-policy", "unit_of_analysis": "city-county"})
    rm = json.loads(r["content"][0]["text"])
    check("recommend_method(因果+市县) 有结果", rm["match_count"] > 0)
    check("recommend_method 结果全含 city-county",
          all("city-county" in m["unit_levels"] for m in rm["methods"]))
    check("recommend_method 带出报告要求", bool(rm.get("reporting_requirements")))
    r = tool_recommend_method({"question_type": "causal-policy", "staggered_treatment": True})
    check("分批实施触发 TWFE 警告", "双向固定效应" in r["content"][0]["text"])
    r = tool_recommend_method({"unit_of_analysis": "individual"})
    check("个体层面方法推荐给警告", "全国性调查能提供这个层面的数据" in r["content"][0]["text"])
    r = tool_recommend_method({"question_type": "nonsense"})
    check("非法 question_type 返回 isError", r.get("isError") is True)
    r = tool_recommend_method({"unit_of_analysis": "nonsense"})
    check("非法 unit_of_analysis 返回 isError", r.get("isError") is True)
    r = tool_get_method({"method_id": "did-staggered"})
    gm = json.loads(r["content"][0]["text"])
    check("get_method(did-staggered) 有完整条目", len(gm.get("common_failures", [])) > 0)
    check("get_method 带出关键实证发现", bool(gm.get("key_empirical_finding")))
    r = tool_get_method({"method_id": "nope"})
    check("未知 method_id 返回 isError", r.get("isError") is True)
    r = tool_diagnose_insignificance({"method": "TWFE", "staggered_treatment": True})
    dg = json.loads(r["content"][0]["text"])
    check("diagnose_insignificance 返回六步", len(dg["six_steps"]) == 6)
    check("diagnose_insignificance 匹配上方法", dg.get("matched_method") is not None)
    check("分批实施附交叠 DID 特别提醒", "staggered_did_special" in dg)
    check("带出禁止动作", len(dg["forbidden_actions"]) > 0)
    r = tool_diagnose_insignificance({})
    dg2 = json.loads(r["content"][0]["text"])
    check("不传参数也能返回六步", len(dg2["six_steps"]) == 6)
    check("不传参数不附交叠 DID 提醒", "staggered_did_special" not in dg2)

    print("传输")
    d = dispatch({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}})
    check("dispatch(initialize) 有响应", d and d["result"]["protocolVersion"] == "2025-06-18")
    check("initialize 回 instructions", bool(d["result"].get("instructions")))
    check("dispatch(通知) 返回 None",
          dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)
    d = dispatch({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "nope", "arguments": {}}})
    check("dispatch(未知工具) 返回 -32602", d["error"]["code"] == -32602)
    d = dispatch({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    check("dispatch(未知方法) 返回 -32601", d["error"]["code"] == -32601)
    try:
        check("HTTP 端到端（initialize/tools/list/tools/call/批量/202）", _http_smoke_test())
    except Exception as exc:
        check(f"HTTP 端到端 — {type(exc).__name__}: {exc}", False)

    print("\n" + ("全部通过" if ok else "有失败项"))
    return 0 if ok else 1


def main() -> None:
    args = _parse_args(sys.argv[1:])
    if args["help"]:
        print(USAGE)
        return
    if args["selftest"]:
        sys.exit(selftest())
    if args["http"] is not None:
        main_http(args["host"], args["http"], args["origins"])
        return
    main_stdio()


if __name__ == "__main__":
    main()
