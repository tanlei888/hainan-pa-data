/**
 * hainan-pa-data — Cloudflare Worker 版
 *
 * 和 server.py 是同一套东西、同样的 10 个工具、同一份数据，只是跑在
 * Cloudflare Workers 上：常驻、免费、自带 HTTPS、不用你有服务器。
 *
 * 零运行时依赖——只用 Web 标准 API（Request / Response / JSON）。
 * 和 Python 版一样，数据直接从 ../data/*.json 导入，不复制一份，
 * 所以两边不会漂移。
 *
 * 本地验证（不需要装 wrangler）：node worker/test.mjs
 * 部署：npx wrangler deploy
 *
 * 免费版限制：每天 10 万请求、每请求 10ms CPU。
 * 所以把「把数据源压成可匹配文本」这步放在模块顶层（isolate 启动时做一次），
 * 不占每个请求的 CPU 预算。
 */

import sourcesDoc from "../../data/sources.json" with { type: "json" };
import pitfallsDoc from "../../data/pitfalls.json" with { type: "json" };
import journalsDoc from "../../data/journals.json" with { type: "json" };
import methodsDoc from "../../data/methods.json" with { type: "json" };
import diagnosticsDoc from "../../data/diagnostics.json" with { type: "json" };

const SERVER_NAME = "hainan-pa-data";
const SERVER_VERSION = "0.21.0";

const SUPPORTED_PROTOCOLS = ["2026-07-28", "2025-06-18", "2025-03-26", "2024-11-05"];
const DEFAULT_PROTOCOL = "2025-06-18";

const INSTRUCTIONS =
  "海南公共管理实证研究数据源目录（只读）。选题/开题前先用 assess_feasibility 判断数据可得性；找数据源用 find_data_sources，拿到 id 后用 get_source 看完整条目与注意事项；引用任何统计数字前先用 list_pitfalls 核对口径（默认返回精简列表，detail=true 取全文）；做市县面板前先调 list_cities；选方法用 recommend_method + get_method；结果不显著用 diagnose_insignificance。目录只收官方或权威机构发布、可回溯核验的数据源；每条带 evidence_url 与 verified 日期，引用前回原出处复核。";

const MCP_PATH = "/mcp";
const HEALTH_PATH = "/healthz";

// 分析单位取值。海南本地源里没有微观数据源——全国性调查里有，但多数不覆盖海南。
const MICRO_UNITS = new Set(["individual", "household", "firm"]);

const SCOPES = ["hainan", "national", "international"];
const SCOPE_LABELS = {
  hainan: "海南省内",
  national: "中国国家级",
  international: "国际",
};

const UNIT_LABELS = {
  individual: "个体（个人）",
  household: "家庭",
  firm: "企业",
  "city-county": "市县（19 个市、县、自治县）",
  district: "市辖区 / 乡镇 / 园区（比市县更细）",
  province: "省级",
  country: "国家 / 经济体（国际比较用）",
  grid: "栅格像元（遥感）",
  document: "文件 / 政策文本",
  mixed: "混合（需逐个数据集确认）",
};

// 微观数据源现状：海南本地一个都没有，全国性调查有但多数不覆盖海南。
const MICRO_WARNING =
  "海南本地的公开数据里没有这个层面的微观数据源，命中的都是全国性或国际调查。" +
  "它们有两个硬约束：一是多数不覆盖海南（CFPS、CHARLS、CLDS 明确排除海南），" +
  "二是公开数据只到省级、不给省级以下地址，做不了市县面板。" +
  "选题前先跑 list_pitfalls 看 national-surveys-hainan-coverage 和 " +
  "micro-survey-no-subprovincial-address。";

// ---------------------------------------------------------------------------
// 数据（模块顶层，一次性）
// ---------------------------------------------------------------------------

const SOURCES = sourcesDoc.sources ?? [];
const TOPICS = sourcesDoc.topics ?? [];
const PITFALLS = pitfallsDoc.pitfalls ?? [];
const METHODS = methodsDoc.methods ?? [];
const QUESTION_TYPES = methodsDoc.question_types ?? [];
const DIAG_STEPS = diagnosticsDoc.six_steps ?? [];

/** 压成可做子串匹配的小写文本。 */
function blob(obj) {
  return JSON.stringify(obj).toLowerCase();
}

// 预先算好，isolate 启动时做一次，之后每个请求直接用。
const SOURCE_TEXTS = SOURCES.map(blob);
const PITFALL_TEXTS = PITFALLS.map(blob);
const METHOD_TEXTS = METHODS.map(blob);
const DIAG_STEP_TEXTS = DIAG_STEPS.map(blob);

// ---------------------------------------------------------------------------
// 检索辅助
// ---------------------------------------------------------------------------

const CJK = /[\u4e00-\u9fff\u3400-\u4dbf]/;

/** 中文没有空格，整串做子串匹配几乎必然落空。改用字符二元组打分。 */
function bigrams(token) {
  const chars = [...token].filter((c) => CJK.test(c));
  if (chars.length < 2) return [];
  const out = [];
  for (let i = 0; i < chars.length - 1; i++) out.push(chars[i] + chars[i + 1]);
  return out;
}

/** 码点判断，范围与 CJK 正则完全一致，但比正则快一个数量级。 */
function isCjkCode(x) {
  return (x >= 0x4e00 && x <= 0x9fff) || (x >= 0x3400 && x <= 0x4dbf);
}

/**
 * 文档侧二元组集合：原文里所有「相邻两位都是 CJK」的二字符子串。
 *
 * 对一个由两个 CJK 字符组成的 g，text.includes(g) 为真 ⟺ g 在这个集合里，
 * 所以用它替代「逐个二元组做子串扫描」是等价的，不是近似。
 * 317 篇文档合计只有约 9 万个唯一二元组，内存可以忽略。
 * isolate 启动时算一次，之后每个请求直接查表。
 */
function docBigrams(text) {
  const set = new Set();
  for (let i = 0; i < text.length - 1; i++) {
    if (isCjkCode(text.charCodeAt(i)) && isCjkCode(text.charCodeAt(i + 1))) {
      set.add(text[i] + text[i + 1]);
    }
  }
  return set;
}

const SOURCE_GRAMS = SOURCE_TEXTS.map(docBigrams);
const PITFALL_GRAMS = PITFALL_TEXTS.map(docBigrams);
const METHOD_GRAMS = METHOD_TEXTS.map(docBigrams);
const DIAG_STEP_GRAMS = DIAG_STEP_TEXTS.map(docBigrams);

/**
 * 单个词与文本的匹配度，0.0–1.0。整串命中直接满分。
 *
 * 二元组只跟词有关、与文档无关，而 assess_feasibility 一次要扫全部数据源加全部口径坑
 * （已到 317 篇）。不缓存的话同一个词的二元组会重算 317 次。这里按词缓存查询侧的结果，
 * 打分逻辑与阈值一个字没改，只是省掉重复计算。缓存有上限，满了整体清空，
 * 避免长驻 isolate 无限增长。文档侧的二元组集合另见 docBigrams。
 */
const TOKEN_CACHE = new Map();
const TOKEN_CACHE_MAX = 512;

function prepareToken(token) {
  const t = token.trim().toLowerCase();
  let entry = TOKEN_CACHE.get(t);
  if (!entry) {
    entry = { t, grams: bigrams(t) };
    if (TOKEN_CACHE.size >= TOKEN_CACHE_MAX) TOKEN_CACHE.clear();
    TOKEN_CACHE.set(t, entry);
  }
  return entry;
}

function tokenScore(text, token, docGrams) {
  const { t, grams } = prepareToken(token);
  if (!t) return 1.0;
  if (grams.length === 0) return text.includes(t) ? 1.0 : 0.0;
  let hit = 0;
  for (const g of grams) if (docGrams.has(g)) hit++;
  // text.includes(t) 为真必然要求 t 的每个二元组都在文中，反过来不成立，
  // 所以只在全命中时才做整串扫描——重排不改变任何结果，只是省掉绝大多数扫描。
  if (hit === grams.length && text.includes(t)) return 1.0;
  return hit / grams.length;
}

// 二元组命中比例低于此值视为不匹配
const MATCH_THRESHOLD = 0.5;

/** 空格分隔的多个词按 AND：取各词得分最低者。 */
const KEYWORD_CACHE = new Map();
const KEYWORD_CACHE_MAX = 256;

function keywordScore(text, keyword, docGrams) {
  let tokens = KEYWORD_CACHE.get(keyword);
  if (!tokens) {
    tokens = (keyword || "").split(/\s+/).filter((t) => t.trim());
    if (KEYWORD_CACHE.size >= KEYWORD_CACHE_MAX) KEYWORD_CACHE.clear();
    KEYWORD_CACHE.set(keyword, tokens);
  }
  if (tokens.length === 0) return 1.0;
  let min = 1.0;
  for (const t of tokens) {
    const s = tokenScore(text, t, docGrams);
    if (s < min) min = s;
  }
  return min;
}

const r2 = (x) => Math.round(x * 100) / 100;

const TOPIC_IDS = new Set(TOPICS.map((t) => t.id));

/** 校验 topic，返回错误信息或 null。 */
function checkTopic(topic) {
  if (topic === undefined || topic === null || topic === "" || topic === "all") return null;
  if (!TOPIC_IDS.has(topic)) {
    return (
      `未知方向 '${topic}'。可用方向：` +
      TOPICS.map((t) => `${t.id}（${t.name}）`).join("、")
    );
  }
  return null;
}

const SLIM_KEYS = [
  "id", "scope", "name", "provider", "url", "access", "cost",
  "granularity", "unit_levels", "time_span", "good_for", "verified",
];/** 列表视图：去掉长字段，保留判断所需的。 */
function slimSource(s) {
  const out = {};
  for (const k of SLIM_KEYS) if (k in s) out[k] = s[k];
  if (s.scale) {
    // scale 里常有 warning，列表视图里只给一句摘要
    const other = Object.entries(s.scale).find(([k]) => k !== "warning");
    out.scale_note = s.scale.warning || (other ? other[1] : "");
  }
  out.caveat_count = (s.caveats ?? []).length;
  return out;
}

const QUESTION_TYPE_IDS = new Set(QUESTION_TYPES.map((q) => q.id));

/** 校验 question_type，返回错误信息或 null。 */
function checkQuestionType(qt) {
  if (qt === undefined || qt === null || qt === "" || qt === "all") return null;
  if (!QUESTION_TYPE_IDS.has(qt)) {
    return (
      `未知问题类型 '${qt}'。可用类型：` +
      QUESTION_TYPES.map((q) => `${q.id}（${q.name}）`).join("、")
    );
  }
  return null;
}

const SLIM_METHOD_KEYS = [
  "id", "name", "aliases", "question_types",
  "unit_levels", "min_sample", "hainan_note",
];

/** 方法的列表视图：给够判断所需的，完整条目走 get_method。 */
function slimMethod(m) {
  const out = {};
  for (const k of SLIM_METHOD_KEYS) if (k in m) out[k] = m[k];
  out.failure_count = (m.common_failures ?? []).length;
  return out;
}

/** 空格分隔按 AND 匹配是否过阈值。 */
function matchesKeywords(text, keyword, docGrams) {
  return keywordScore(text, keyword, docGrams) >= MATCH_THRESHOLD;
}

function ok(payload) {
  return { content: [{ type: "text", text: JSON.stringify(payload, null, 2) }] };
}

function err(message) {
  return { content: [{ type: "text", text: message }], isError: true };
}

// ---------------------------------------------------------------------------
// 工具实现
// ---------------------------------------------------------------------------

function toolListTopics() {
  const topics = TOPICS.map((t) => ({
    ...t,
    source_count: SOURCES.filter((s) => (s.related_topics ?? []).includes(t.id)).length,
  }));
  return ok({
    topics,
    principle: sourcesDoc.meta?.principle,
    updated: sourcesDoc.meta?.updated,
  });
}

function toolFindDataSources(args) {
  const topic = args.topic;
  const topicErr = checkTopic(topic);
  if (topicErr) return err(topicErr);

  const unit = args.unit_of_analysis || "";
  if (unit && !Object.hasOwn(UNIT_LABELS, unit)) {
    return err(
      "unit_of_analysis 只能是：" +
        Object.entries(UNIT_LABELS).map(([k, v]) => `${k}（${v}）`).join("、"),
    );
  }

  const scope = args.scope || "";
  if (scope && !SCOPES.includes(scope)) {
    return err(
      "scope 只能是：" +
        Object.entries(SCOPE_LABELS).map(([k, v]) => `${k}（${v}）`).join("、"),
    );
  }

  const keyword = args.keyword ?? "";
  const hits = [];
  SOURCES.forEach((s, i) => {
    if (topic && topic !== "all" && !(s.related_topics ?? []).includes(topic)) return;
    if (scope && s.scope !== scope) return;
    const levels = s.unit_levels ?? [];
    if (unit && levels.length && !levels.includes(unit)) return;
    const score = keywordScore(SOURCE_TEXTS[i], keyword, SOURCE_GRAMS[i]);
    if (score < MATCH_THRESHOLD) return;
    hits.push({ ...slimSource(s), match_score: r2(score) });
  });

  hits.sort((a, b) => b.match_score - a.match_score);

  const result = {
    query: {
      topic: topic || "all",
      keyword,
      unit_of_analysis: unit || "未指定",
      scope: scope || "未指定",
    },
    match_count: hits.length,
    sources: hits,
  };
  if (hits.length === 0) {
    result.hint =
      "没有匹配项。换个关键词，或用 list_topics 看有哪些方向。" +
      "注意：本目录只收官方或权威机构发布的可核验数据源，买来的二手数据包不在其中。";
  }
  if (MICRO_UNITS.has(unit)) {
    result.warning = `你按「${UNIT_LABELS[unit]}」筛过。${MICRO_WARNING}`;
  }
  return ok(result);
}

function toolListCities() {
  const doc = sourcesDoc.cities;
  if (!doc) return err("数据文件里没有 cities 字段，请检查 data/sources.json。");

  const reaching = SOURCES.filter((s) => {
    const levels = s.unit_levels ?? [];
    return levels.includes("city-county") || levels.includes("district");
  }).map((s) => ({
    id: s.id,
    name: s.name,
    unit_levels: s.unit_levels ?? [],
    granularity: s.granularity,
  }));

  return ok({
    city_count: doc.count,
    cities: doc.cities ?? [],
    regions: doc.regions ?? [],
    caveats: doc.caveats ?? [],
    sources_reaching_city_county: reaching,
    source_count_reaching_city_county: reaching.length,
    how_to_use:
      "做市县级面板前先看这里：19 个市县名单、官方经济圈分组（可直接当区域变量）、" +
      "以及哪些数据源真能下到市县。注意三沙市数据大量缺失，" +
      "做 18 市县基准 + 19 市县稳健性检验是常见做法。",
  });
}

function toolGetSource(args) {
  const sid = args.source_id ?? "";
  const found = SOURCES.find((s) => s.id === sid);
  if (found) return ok(found);
  const needle = String(sid).toLowerCase();
  const similar = SOURCES
    .filter((s) => needle && (s.id.includes(needle) || needle.includes(s.id)))
    .slice(0, 5)
    .map((s) => s.id);
  const hint = similar.length
    ? "相近的 id：" + similar.join("、") + "。"
    : "先用 find_data_sources 按关键词查，拿到 id 再调本工具。";
  return err(`没有 id 为 '${sid}' 的数据源。${hint}`);
}

const SLIM_PITFALL_KEYS = ["id", "title", "severity", "topics", "verified"];

/** 口径坑的列表视图：只给判断相关性所需的，detail=true 才给全文。 */
function slimPitfall(p) {
  const out = {};
  for (const k of SLIM_PITFALL_KEYS) if (k in p) out[k] = p[k];
  return out;
}

const PITFALL_DEFAULT_LIMIT = 30;
const PITFALL_MAX_LIMIT = 200;

/** 解析 limit 参数；合法返回钳制后的值，非法返回 null。 */
function parseLimit(raw) {
  if (raw === undefined || raw === null) return PITFALL_DEFAULT_LIMIT;
  if (!Number.isInteger(raw) || raw < 1) return null;
  return Math.min(raw, PITFALL_MAX_LIMIT);
}

function toolListPitfalls(args) {
  const topic = args.topic;
  const topicErr = checkTopic(topic);
  if (topicErr) return err(topicErr);

  const severity = args.severity;
  if (severity && !["high", "medium", "low"].includes(severity)) {
    return err("severity 只能是 high / medium / low，或不传。");
  }

  const limit = parseLimit(args.limit);
  if (limit === null) {
    return err(`limit 必须是 1–${PITFALL_MAX_LIMIT} 的整数，或不传（默认 ${PITFALL_DEFAULT_LIMIT}）。`);
  }
  const detail = args.detail === true;

  const keyword = args.keyword ?? "";
  const hits = [];
  PITFALLS.forEach((p, i) => {
    if (topic && topic !== "all" && !(p.topics ?? []).includes(topic)) return;
    if (severity && p.severity !== severity) return;
    if (keywordScore(PITFALL_TEXTS[i], keyword, PITFALL_GRAMS[i]) < MATCH_THRESHOLD) return;
    hits.push(p);
  });

  const page = hits.slice(0, limit);
  const result = {
    query: { topic: topic || "all", severity: severity || "any", keyword, limit, detail },
    match_count: hits.length,
    returned_count: page.length,
    pitfalls: detail ? page : page.map(slimPitfall),
    note: pitfallsDoc.meta?.how_to_use,
  };
  if (hits.length > page.length) {
    result.hint =
      `还有 ${hits.length - page.length} 条未返回。用 topic/severity/keyword 缩小范围，` +
      `或加大 limit（上限 ${PITFALL_MAX_LIMIT}）。`;
  }
  if (!detail) {
    result.detail_hint = "当前是精简列表（id/标题/严重程度/方向）；传 detail=true 返回错误做法、正确做法与原始出处全文。";
  }
  return ok(result);
}

function toolListJournals(args) {
  const category = args.category;
  let journals = journalsDoc.journals;
  if (category) {
    journals = journals.filter((j) => (j.category ?? "").includes(category));
  }
  return ok({
    cssci_version: journalsDoc.cssci_2025_2026,
    filter: { category: category || "all" },
    match_count: journals.length,
    journals,
    existing_open_source_skills: journalsDoc.existing_open_source_skills,
    journal_style_notes: journalsDoc.journal_style_notes,
    disclaimer: journalsDoc.meta.disclaimer,
  });
}

/**
 * 开题前的数据可得性预判：给定想测的东西和期望的分析单位，
 * 返回能支撑的数据源、粒度限制、相关口径坑，以及明确「拿不到」的部分。
 */
function toolAssessFeasibility(args) {
  const measures = (args.measures || "").trim();
  if (!measures) {
    return err("measures 不能为空：用一句话说明你想测什么（因变量/自变量）。");
  }

  const topic = args.topic;
  const topicErr = checkTopic(topic);
  if (topicErr) return err(topicErr);

  const unit = args.unit_of_analysis || "";
  if (unit && !Object.hasOwn(UNIT_LABELS, unit)) {
    return err(
      "unit_of_analysis 只能是：" +
        Object.entries(UNIT_LABELS).map(([k, v]) => `${k}（${v}）`).join("、"),
    );
  }

  const supporting = [];
  const wrongGranularity = [];
  SOURCES.forEach((s, i) => {
    if (topic && topic !== "all" && !(s.related_topics ?? []).includes(topic)) return;
    const score = keywordScore(SOURCE_TEXTS[i], measures, SOURCE_GRAMS[i]);
    if (score < MATCH_THRESHOLD) return;
    const levels = s.unit_levels ?? [];
    const entry = {
      id: s.id,
      name: s.name,
      match_score: r2(score),
      unit_levels: levels,
      granularity: s.granularity,
      access: s.access,
      time_span: s.time_span,
    };
    if (unit && levels.length && !levels.includes(unit)) {
      wrongGranularity.push(entry);
    } else {
      supporting.push(entry);
    }
  });

  supporting.sort((a, b) => b.match_score - a.match_score);
  wrongGranularity.sort((a, b) => b.match_score - a.match_score);

  const warnings = [];
  if (supporting.length === 0 && wrongGranularity.length === 0) {
    warnings.push(
      "目录里没有直接匹配「" + measures + "」的数据源。这不代表海南没有这个数据，" +
        "只代表本目录没收录。先跑 list_topics 看方向，再换更具体的说法" +
        "（比如写「政务服务」「低保」「事故起数」）。",
    );
  }
  if (MICRO_UNITS.has(unit)) {
    warnings.push(
      `你要的分析单位是「${UNIT_LABELS[unit]}」。${MICRO_WARNING}` +
        "真正在海南做个体或企业层面的数据只有两条路：自己发问卷（成本高、周期长），" +
        "或通过正式渠道向数据持有部门申请（周期不可控）。" +
        "如果这是核心变量，建议现在就重新考虑选题或改用宏观层面设计。",
    );
  }

  const relevantPitfalls = [];
  PITFALLS.forEach((p, i) => {
    if (topic && topic !== "all" && !(p.topics ?? []).includes(topic)) return;
    if (keywordScore(PITFALL_TEXTS[i], measures, PITFALL_GRAMS[i]) < MATCH_THRESHOLD) return;
    relevantPitfalls.push({
      title: p.title,
      severity: p.severity,
      right_way: p.right_way,
      evidence_url: p.evidence_url,
    });
  });

  return ok({
    query: {
      measures,
      topic: topic || "all",
      unit_of_analysis: unit || "未指定",
    },
    supporting_sources: supporting,
    granularity_mismatch: wrongGranularity,
    warnings,
    relevant_pitfalls: relevantPitfalls,
    next_steps: [
      "逐个打开 supporting_sources 的 url，确认年份是否连续、粒度是否真的到你要的层级",
      "需要申请的数据（有条件开放类）尽早提交申请，审核周期不可控",
      "把「数据截止时点」写进开题报告，避免论文被判数据滞后",
      "引用任何数字前，先用 list_pitfalls 核对口径",
    ],
    note:
      "这是基于目录的静态判断，不等于数据一定拿得到。" +
      "有条件开放类数据由数源单位审核；校内资源取决于导师与学院安排。",
  });
}

/**
 * 按研究问题类型、分析单位、是否分批实施推荐方法。
 * 重点不是「哪个方法高级」，而是前提假设和常见失败原因。
 */
function toolRecommendMethod(args) {
  const qt = args.question_type;
  const qtErr = checkQuestionType(qt);
  if (qtErr) return err(qtErr);

  const unit = args.unit_of_analysis || "";
  if (unit && !Object.hasOwn(UNIT_LABELS, unit)) {
    return err(
      "unit_of_analysis 只能是：" +
        Object.entries(UNIT_LABELS).map(([k, v]) => `${k}（${v}）`).join("、"),
    );
  }

  const staggered = Boolean(args.staggered_treatment);
  const keyword = args.keyword ?? "";

  const hits = [];
  METHODS.forEach((m, i) => {
    if (qt && qt !== "all" && !(m.question_types ?? []).includes(qt)) return;
    const levels = m.unit_levels ?? [];
    if (unit && levels.length && !levels.includes(unit)) return;
    const score = keywordScore(METHOD_TEXTS[i], keyword, METHOD_GRAMS[i]);
    if (score < MATCH_THRESHOLD) return;
    hits.push({ ...slimMethod(m), match_score: r2(score) });
  });

  hits.sort((a, b) => b.match_score - a.match_score);

  const warnings = [];
  if (staggered) {
    warnings.push(
      "政策分批实施时，双向固定效应（TWFE）不能作为唯一结论。" +
        "TWFE 是若干 2×2 比较的加权平均，其中包含「已处理组当对照组」的禁止比较，" +
        "处理效应异质时可能给出误导性的量级甚至符号相反的估计。" +
        "应把 did-staggered（CS / SA / BJS）作为主结果，或至少作为稳健性检验。",
    );
  }
  if (MICRO_UNITS.has(unit)) {
    warnings.push(
      `你的分析单位是「${UNIT_LABELS[unit]}」。全国性调查能提供这个层面的数据，` +
        "但多数不覆盖海南，公开数据也只到省级。" +
        "如果变量来自 CGSS、CSS、CHFS 这类调查，方法上要按调查设计走 survey-sem 并使用抽样权重；" +
        "如果是自己发问卷或正式申请来的数据，路径要自己设计。",
    );
  }
  if (hits.length === 0) {
    warnings.push(
      "没有匹配的方法。放宽 question_type 或 unit_of_analysis，" +
        "或用 get_method 直接查某个方法的完整条目。",
    );
  }

  return ok({
    query: {
      question_type: qt || "all",
      unit_of_analysis: unit || "未指定",
      staggered_treatment: staggered,
      keyword,
    },
    match_count: hits.length,
    methods: hits,
    warnings,
    reporting_requirements: methodsDoc.reporting_requirements,
    principle: methodsDoc.meta?.principle,
    next_steps: [
      "对候选方法调 get_method，看完整的前提假设、常见失败原因和不适用情形",
      "把 key_assumptions 逐条对照你的研究设计，写进开题报告的方法部分",
      "common_failures 是审稿人最爱问的地方，提前想好怎么答",
      "方法选定后，用 assess_feasibility 核数据能不能支撑这个设计",
    ],
  });
}

function toolGetMethod(args) {
  const mid = args.method_id ?? "";
  const found = METHODS.find((m) => m.id === mid);
  if (found) return ok(found);
  return err(`没有 id 为 '${mid}' 的方法。可用 id：` + METHODS.map((m) => m.id).join("、"));
}

/**
 * 结果不显著怎么查、怎么写。返回六步排查清单、禁止动作、
 * 三种证据状态的写法、合规表述模板与功效要点。
 */
function toolDiagnoseInsignificance(args) {
  const methodRef = (args.method || "").trim();
  const staggered = Boolean(args.staggered_treatment);
  const keyword = (args.keyword || "").trim();

  let steps = DIAG_STEPS;
  if (keyword) {
    const matched = DIAG_STEPS.filter((_s, i) => matchesKeywords(DIAG_STEP_TEXTS[i], keyword, DIAG_STEP_GRAMS[i]));
    if (matched.length) steps = matched;
  }

  let matchedMethod = null;
  if (methodRef) {
    const refLow = methodRef.toLowerCase();
    for (const m of METHODS) {
      const aliases = (m.aliases ?? []).map((a) => a.toLowerCase());
      if (m.id === methodRef || aliases.includes(refLow)) {
        matchedMethod = {
          id: m.id,
          name: m.name,
          key_assumptions: m.key_assumptions ?? [],
          common_failures: m.common_failures ?? [],
          not_for: m.not_for ?? [],
        };
        break;
      }
    }
  }

  const result = {
    principle: diagnosticsDoc.meta.principle,
    query: {
      method: methodRef || "未指定",
      staggered_treatment: staggered,
      keyword: keyword || "未指定",
    },
    matched_method: matchedMethod,
    six_steps: steps,
    three_states: diagnosticsDoc.three_states ?? [],
    forbidden_actions: diagnosticsDoc.forbidden_actions ?? [],
    compliant_phrases: diagnosticsDoc.compliant_phrases ?? [],
    power_notes: diagnosticsDoc.power_notes,
    value_of_null: diagnosticsDoc.value_of_null,
    reviewer_view: diagnosticsDoc.reviewer_view,
  };
  if (staggered) result.staggered_did_special = diagnosticsDoc.staggered_did_special;
  result.note =
    "排查顺序不要跳步：先把第一步的基础错误排除干净，再谈功效和设计问题。" +
    "forbidden_actions 里的动作不只是不体面——" +
    "涉及伪造、篡改或选择性隐瞒会触及科研失信。";
  return ok(result);
}

// ---------------------------------------------------------------------------
// 工具清单
// ---------------------------------------------------------------------------

const TOOLS = [
  {
    name: "list_topics",
    description:
      "列出海南公共管理实证研究的几个方向（政策文本量化、营商环境与数字政府、社会保障、应急管理、土地资源管理），以及每个方向下有多少个免费数据源。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "find_data_sources",
    description:
      "按方向、关键词、分析单位、数据范围查数据源。返回粒度、时间跨度、获取方式、注意事项数量。买来的二手数据包不在目录内。加 unit_of_analysis=city-county 可以只留下真能下到 19 个市县的源；加 scope=hainan 可以只留海南本地源（默认含国家级与国际源）。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        topic: {
          type: "string",
          description:
            "方向 id：policy-text / business-env / social-security / emergency / land / literature。不传或传 all 表示全部。",
        },
        keyword: { type: "string", description: "关键词，空格分隔时按 AND 匹配。" },
        unit_of_analysis: {
          type: "string",
          enum: [
            "individual", "household", "firm",
            "city-county", "district", "province", "country", "grid", "document", "mixed",
          ],
          description:
            "只返回能下到这个分析单位的源。city-county 是 19 个市县，district 是市辖区/乡镇/园区，country 是国家/经济体，grid 是遥感栅格像元。",
        },
        scope: {
          type: "string",
          enum: ["hainan", "national", "international"],
          description:
            "按数据范围筛：hainan 海南省内、national 中国国家级、international 国际。不传表示全部。",
        },
      },
    },
  },
  {
    name: "list_cities",
    description:
      "海南 19 个市、县、自治县名单，官方经济圈分组（海口经济圈/三亚经济圈/儋洋经济圈/滨海城市带/中部生态保育区，可直接当区域变量），以及哪些数据源真能下到市县级。做市县面板前先调这个。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "get_source",
    description:
      "按 id 取某个数据源的完整条目，含字段清单、适用选题、全部注意事项、口径警告、原始出处与核验日期。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        source_id: {
          type: "string",
          description: "数据源 id，例如 hnftp-policy-library、hainan-yearbook。",
        },
      },
      required: ["source_id"],
    },
  },
  {
    name: "list_pitfalls",
    description:
      "列出口径坑与数据陷阱：同一指标两套官方数字、初版与定稿数据混用、统计符号误读、样本过小、二手数据包不可核验等。默认返回精简列表（最多 30 条），传 detail=true 返回错误做法、正确做法和原始出处全文。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        topic: { type: "string", description: "方向 id，不传表示全部。" },
        severity: {
          type: "string",
          enum: ["high", "medium", "low"],
          description: "只列某一严重程度。",
        },
        keyword: { type: "string", description: "关键词，空格分隔按 AND 匹配。" },
        limit: {
          type: "integer", minimum: 1, maximum: 200,
          description: "最多返回几条，默认 30，上限 200。",
        },
        detail: {
          type: "boolean",
          description: "true 时返回每条全文（detail/wrong_way/right_way/evidence_url）；默认精简列表。",
        },
      },
    },
  },
  {
    name: "list_journals",
    description:
      "公共管理方向的 CSSCI（2025–2026）来源期刊。附现有开源期刊 skill 的覆盖缺口与投稿体例要求。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        category: {
          type: "string",
          description: "按类别筛：政治学 / 管理学。不传表示全部。",
        },
      },
    },
  },
  {
    name: "assess_feasibility",
    description:
      "开题前的数据可得性预判。给出想测的变量和期望的分析单位，返回能支撑的数据源、粒度不匹配的数据源、相关口径坑，以及明确拿不到的部分（例如个体层面数据在公开渠道不存在）。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        measures: {
          type: "string",
          description:
            "想测什么，一句话，例如「市县政务服务效能」「政策工具强度」「低保标准提高的政策效应」。",
        },
        topic: { type: "string", description: "方向 id，不传表示全部。" },
        unit_of_analysis: {
          type: "string",
          enum: [
            "individual", "household", "firm",
            "city-county", "district", "province", "country", "grid", "document", "mixed",
          ],
          description: "期望的分析单位。",
        },
      },
      required: ["measures"],
    },
  },
  {
    name: "recommend_method",
    description:
      "按研究问题类型、分析单位、是否分批实施推荐实证方法。每个方法给出样本量下限和海南特定提醒。返回前提假设数量与常见失败原因数量，完整条目用 get_method 查。政策分批实施时会给 TWFE 的警告。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        question_type: {
          type: "string",
          enum: [
            "causal-policy", "association", "description",
            "evaluation", "text-analysis", "mechanism", "qualitative",
          ],
          description:
            "研究问题类型：causal-policy 政策效应评估 / association 影响因素 / description 描述现状 / evaluation 指数构建 / text-analysis 文本量化 / mechanism 作用机制 / qualitative 定性案例。不传表示全部。",
        },
        unit_of_analysis: {
          type: "string",
          enum: [
            "individual", "household", "firm",
            "city-county", "district", "province", "country", "grid", "document", "mixed",
          ],
          description: "分析单位。个体/家庭/企业层面会额外提示海南覆盖与省级以下地址的限制。",
        },
        staggered_treatment: {
          type: "boolean",
          description:
            "政策是否分批、分地区先后实施。为 true 时会警告双向固定效应不能作为唯一结论。",
        },
        keyword: {
          type: "string",
          description: "可选关键词补充，空格分隔按 AND 匹配。",
        },
      },
    },
  },
  {
    name: "get_method",
    description:
      "按 id 取某个方法的完整条目：适用问题、需要的数据条件、样本量下限、前提假设、常见失败原因、不适用情形、海南特定提醒、软件命令、原始出处与核验日期。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        method_id: {
          type: "string",
          description:
            "方法 id，例如 panel-fe、did-staggered、mechanism-two-step、survey-sem。",
        },
      },
      required: ["method_id"],
    },
  },
  {
    name: "diagnose_insignificance",
    description:
      "结果不显著怎么查、怎么写。返回六步排查清单（先排除基础错误，再谈功效与设计）、三种证据状态的写法、禁止动作（涉及科研失信）、合规表述模板、统计功效要点与审稿人视角。传 staggered_treatment=true 会附交叠 DID 的特别提醒。",
    annotations: { readOnlyHint: true, openWorldHint: false },
    inputSchema: {
      type: "object",
      properties: {
        method: {
          type: "string",
          description:
            "正在用的方法 id 或常见叫法（如 did-staggered、TWFE、PSM-DID）。匹配上会附该方法自己的常见失败原因。",
        },
        staggered_treatment: {
          type: "boolean",
          description:
            "政策是否分批实施。为 true 时附交叠 DID 的特别提醒（TWFE 换 CS/SA 后标准误变宽导致不显著，是更诚实的推断而非算错）。",
        },
        keyword: {
          type: "string",
          description: "可选关键词，只保留相关的排查步骤，空格分隔按 AND 匹配。",
        },
      },
    },
  },
];

const HANDLERS = {
  list_topics: toolListTopics,
  find_data_sources: toolFindDataSources,
  list_cities: toolListCities,
  get_source: toolGetSource,
  list_pitfalls: toolListPitfalls,
  list_journals: toolListJournals,
  assess_feasibility: toolAssessFeasibility,
  recommend_method: toolRecommendMethod,
  get_method: toolGetMethod,
  diagnose_insignificance: toolDiagnoseInsignificance,
};

// ---------------------------------------------------------------------------
// JSON-RPC 分发
// ---------------------------------------------------------------------------

function rpcResult(id, result) {
  return { jsonrpc: "2.0", id, result };
}

function rpcError(id, code, message) {
  return { jsonrpc: "2.0", id, error: { code, message } };
}

/** 处理一条 JSON-RPC 消息。通知（没有 id）返回 null。 */
function dispatch(msg) {
  const method = msg.method;
  const id = msg.id;
  if (id === undefined || id === null) return null;

  if (method === "initialize") {
    const clientProto = msg.params?.protocolVersion;
    const proto = SUPPORTED_PROTOCOLS.includes(clientProto) ? clientProto : DEFAULT_PROTOCOL;
    return rpcResult(id, {
      protocolVersion: proto,
      capabilities: { tools: {} },
      serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
      instructions: INSTRUCTIONS,
    });
  }
  if (method === "ping") return rpcResult(id, {});
  if (method === "tools/list") return rpcResult(id, { tools: TOOLS });
  if (method === "resources/list") return rpcResult(id, { resources: [] });
  if (method === "prompts/list") return rpcResult(id, { prompts: [] });
  if (method === "tools/call") {
    const params = msg.params ?? {};
    const name = params.name;
    const handler = HANDLERS[name];
    if (!handler) return rpcError(id, -32602, `未知工具：${name}`);
    try {
      return rpcResult(id, handler(params.arguments ?? {}));
    } catch (exc) {
      return rpcResult(id, err(`${name} 执行出错：${exc?.name ?? "Error"}: ${exc?.message ?? exc}`));
    }
  }
  return rpcError(id, -32601, `不支持的方法：${method}`);
}

// ---------------------------------------------------------------------------
// HTTP
// ---------------------------------------------------------------------------

function jsonResponse(status, payload, extraHeaders = {}) {
  return new Response(payload === null ? null : JSON.stringify(payload), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      ...extraHeaders,
    },
  });
}

function allowedOrigin(request, env) {
  const origin = request.headers.get("origin");
  const list = (env?.ALLOWED_ORIGINS ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (list.length === 0) return origin ?? "*";
  return origin && list.includes(origin) ? origin : "";
}

function originOk(request, env) {
  const list = (env?.ALLOWED_ORIGINS ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (list.length === 0) return true;
  const origin = request.headers.get("origin");
  return origin === null || list.includes(origin);
}

function corsHeaders(request, env) {
  return {
    "access-control-allow-origin": allowedOrigin(request, env),
    "access-control-expose-headers": "Mcp-Session-Id",
  };
}

function handleOptions(request, env) {
  return new Response(null, {
    status: 204,
    headers: {
      allow: "GET, POST, DELETE, OPTIONS",
      "access-control-allow-origin": allowedOrigin(request, env),
      "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
      "access-control-allow-headers":
        "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version",
      "access-control-max-age": "86400",
    },
  });
}

function handleGet(request, env) {
  const path = new URL(request.url).pathname;
  const cors = corsHeaders(request, env);

  if (path === HEALTH_PATH) {
    return jsonResponse(
      200,
      {
        status: "ok",
        name: SERVER_NAME,
        version: SERVER_VERSION,
        transport: "streamable-http",
        runtime: "cloudflare-workers",
        mcp_endpoint: MCP_PATH,
        tool_count: TOOLS.length,
        source_count: SOURCES.length,
        pitfall_count: PITFALLS.length,
        method_count: METHODS.length,
      },
      cors,
    );
  }
  if (path === MCP_PATH || path === MCP_PATH + "/") {
    // 规范允许服务端不支持 GET 的 SSE 流，返回 405 即可。
    return new Response(null, { status: 405, headers: { allow: "POST, DELETE, OPTIONS" } });
  }
  return jsonResponse(404, { error: `未知路径 ${path}。MCP 端点是 ${MCP_PATH}。` }, cors);
}

async function handlePost(request, env) {
  const path = new URL(request.url).pathname;
  const cors = corsHeaders(request, env);

  if (path !== MCP_PATH && path !== MCP_PATH + "/") {
    return jsonResponse(404, { error: `未知路径。MCP 端点是 ${MCP_PATH}。` }, cors);
  }
  if (!originOk(request, env)) {
    return jsonResponse(403, { error: "Origin 不在白名单内。" }, cors);
  }

  let payload;
  try {
    payload = await request.json();
  } catch (exc) {
    return jsonResponse(400, rpcError(null, -32700, `JSON 解析失败：${exc?.message ?? exc}`), cors);
  }

  const batch = Array.isArray(payload);
  const messages = batch ? payload : [payload];
  if (!messages.every((m) => m !== null && typeof m === "object" && !Array.isArray(m))) {
    return jsonResponse(400, rpcError(null, -32600, "请求体必须是 JSON 对象或对象数组。"), cors);
  }

  const responses = [];
  let sessionId = null;
  for (const msg of messages) {
    const out = dispatch(msg);
    if (out !== null) {
      responses.push(out);
      if (msg.method === "initialize") sessionId = crypto.randomUUID().replace(/-/g, "");
    }
  }

  const headers = { ...cors };
  if (sessionId) headers["mcp-session-id"] = sessionId;

  // 只有通知没有请求 → 202，不带响应体
  if (responses.length === 0) {
    return new Response(null, { status: 202, headers });
  }
  return jsonResponse(200, batch ? responses : responses[0], headers);
}

export default {
  async fetch(request, env) {
    switch (request.method) {
      case "OPTIONS":
        return handleOptions(request, env);
      case "GET":
        return handleGet(request, env);
      case "POST":
        return handlePost(request, env);
      case "DELETE": {
        const path = new URL(request.url).pathname;
        if (path !== MCP_PATH && path !== MCP_PATH + "/") {
          return jsonResponse(404, { error: "未知路径" });
        }
        return new Response(null, { status: 204 });
      }
      default:
        return new Response(null, { status: 405, headers: { allow: "GET, POST, DELETE, OPTIONS" } });
    }
  },
};

// 导出给 test.mjs 用
export { TOOLS, HANDLERS, dispatch, SOURCES, PITFALLS, TOPICS, METHODS, QUESTION_TYPES, DIAG_STEPS, SERVER_VERSION };
