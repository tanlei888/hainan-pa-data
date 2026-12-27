/**
 * hainan-pa-data — Worker 版自检（不需要装 wrangler）
 *
 *   node worker/test.mjs
 *
 * 直接 import worker/src/index.js，在 Node 里跑：
 *   - JSON import 语法能不能被 Node 解析（wrangler 用 esbuild，语法相同）
 *   - 10 个工具逐个调，校验关键行为与 Python 版一致
 *   - fetch 处理器端到端（healthz / 单条 / 批量 / 只含通知的 202 / 405 / 204 / 404 / Origin 白名单）
 *   - 逐个工具测 CPU 耗时，对照 Workers 免费版每请求 10ms 的预算
 *
 * 关于 CPU：这里测的是本机 Node 的耗时。Workers 的机器通常比桌面慢，
 * 所以实测值要留余量，不能贴着 10ms 用。
 */

import worker, {
  TOOLS, HANDLERS, dispatch, SOURCES, PITFALLS, TOPICS,
  METHODS, QUESTION_TYPES, DIAG_STEPS, SERVER_VERSION,
} from "./src/index.js";

let passed = 0;
let failed = 0;

function check(label, cond) {
  if (cond) {
    passed++;
    console.log("  PASS  " + label);
  } else {
    failed++;
    console.log("  FAIL  " + label);
  }
}

/** 工具返回的 content[0].text 是 JSON 字符串，解出来。 */
function parse(result) {
  return JSON.parse(result.content[0].text);
}

function isError(result) {
  return result.isError === true;
}

// ---------------------------------------------------------------------------
console.log("模块导入");
check("JSON import 语法被 Node 解析", Array.isArray(SOURCES) && SOURCES.length > 0);
check(`数据源 ${SOURCES.length} 个`, SOURCES.length === 120);
check(`口径坑 ${PITFALLS.length} 条`, PITFALLS.length === 197);
check(`方向 ${TOPICS.length} 个`, TOPICS.length === 6);
check(`方法 ${METHODS.length} 个`, METHODS.length === 16);
check(`问题类型 ${QUESTION_TYPES.length} 个`, QUESTION_TYPES.length === 7);
check("六步排查序号连续", DIAG_STEPS.map((s) => s.step).join(",") === "1,2,3,4,5,6");
check(`注册 ${TOOLS.length} 个工具`, TOOLS.length === 10);
check("工具数与处理器数一致", TOOLS.length === Object.keys(HANDLERS).length);
check("每个工具都有处理器", TOOLS.every((t) => typeof HANDLERS[t.name] === "function"));
check("每个工具都有 description", TOOLS.every((t) => typeof t.description === "string" && t.description.length > 0));
check("每个工具都有 inputSchema", TOOLS.every((t) => t.inputSchema && t.inputSchema.type === "object"));
check("default 导出有 fetch", typeof worker.fetch === "function");

// ---------------------------------------------------------------------------
console.log("数据完整性");
check("每个数据源都有 evidence_url", SOURCES.every((s) => s.evidence_url));
check("每个数据源都有 verified", SOURCES.every((s) => s.verified));
const SCOPE_SET = new Set(["hainan", "national", "international"]);
const MICRO = new Set(["individual", "household", "firm"]);
check("每个数据源都有合法 scope", SOURCES.every((s) => SCOPE_SET.has(s.scope)));
check("三种 scope 都有源", new Set(SOURCES.map((s) => s.scope)).size === 3);
check(
  "海南本地源不含微观单位",
  !SOURCES.some((s) => s.scope === "hainan" && (s.unit_levels ?? []).some((u) => MICRO.has(u))),
);
check(
  "国家级源里有微观单位",
  SOURCES.some((s) => s.scope === "national" && (s.unit_levels ?? []).some((u) => MICRO.has(u))),
);
check("每个口径坑都有 right_way", PITFALLS.every((p) => p.right_way));
check("每个方法都有 evidence_url", METHODS.every((m) => m.evidence_url));
check("每个方法都有 key_assumptions", METHODS.every((m) => (m.key_assumptions ?? []).length > 0));
check("每个方法都有 common_failures", METHODS.every((m) => (m.common_failures ?? []).length > 0));
check("每个方法都有 not_for", METHODS.every((m) => (m.not_for ?? []).length > 0));
const qids = new Set(QUESTION_TYPES.map((q) => q.id));
check(
  "方法的 question_types 都指向已定义类型",
  METHODS.every((m) => (m.question_types ?? []).every((q) => qids.has(q))),
);
check("方法 id 无重复", new Set(METHODS.map((m) => m.id)).size === METHODS.length);

// ---------------------------------------------------------------------------
console.log("JSON-RPC 分发");
let d = dispatch({
  jsonrpc: "2.0", id: 1, method: "initialize",
  params: { protocolVersion: "2025-06-18" },
});
check("initialize 回请求的协议版本", d.result.protocolVersion === "2025-06-18");
check("initialize 回 serverInfo", d.result.serverInfo.name === "hainan-pa-data");
check("initialize 回 tools 能力", Boolean(d.result.capabilities.tools));
check("initialize 回 instructions", typeof d.result.instructions === "string" && d.result.instructions.length > 0);
d = dispatch({
  jsonrpc: "2.0", id: 2, method: "initialize",
  params: { protocolVersion: "1999-01-01" },
});
check("未知协议版本回默认版本", d.result.protocolVersion === "2025-06-18");
check("通知返回 null", dispatch({ jsonrpc: "2.0", method: "notifications/initialized" }) === null);
d = dispatch({ jsonrpc: "2.0", id: 3, method: "ping" });
check("ping 回空对象", JSON.stringify(d.result) === "{}");
d = dispatch({ jsonrpc: "2.0", id: 4, method: "tools/list" });
check("tools/list 回 10 个工具", d.result.tools.length === 10);
d = dispatch({ jsonrpc: "2.0", id: 5, method: "resources/list" });
check("resources/list 回空数组", Array.isArray(d.result.resources));
d = dispatch({ jsonrpc: "2.0", id: 6, method: "prompts/list" });
check("prompts/list 回空数组", Array.isArray(d.result.prompts));
d = dispatch({
  jsonrpc: "2.0", id: 7, method: "tools/call",
  params: { name: "nope", arguments: {} },
});
check("未知工具返回 -32602", d.error.code === -32602);
d = dispatch({ jsonrpc: "2.0", id: 8, method: "nope" });
check("未知方法返回 -32601", d.error.code === -32601);

// ---------------------------------------------------------------------------
console.log("工具行为");
let r = parse(HANDLERS.list_topics({}));
check("list_topics 返回 6 个方向", r.topics.length === 6);
check("每个方向都有数据源", r.topics.every((t) => t.source_count > 0));

r = parse(HANDLERS.find_data_sources({ topic: "policy-text" }));
check("find_data_sources(policy-text) 有结果", r.match_count > 0);

r = parse(HANDLERS.find_data_sources({ keyword: "政务服务效能" }));
check("中文长词能匹配到数据源", r.match_count > 0);

r = parse(HANDLERS.find_data_sources({ unit_of_analysis: "city-county" }));
check("按 city-county 筛选有结果", r.match_count >= 5);
check(
  "city-county 结果全是市县级",
  r.sources.every((s) => s.unit_levels.includes("city-county")),
);
check(
  "结果按 match_score 降序",
  r.sources.every((s, i, a) => i === 0 || a[i - 1].match_score >= s.match_score),
);

r = parse(HANDLERS.find_data_sources({ scope: "hainan" }));
check("按 scope=hainan 筛选有结果", r.match_count > 0);
check("scope=hainan 结果全是海南源", r.sources.every((s) => s.scope === "hainan"));

r = parse(HANDLERS.find_data_sources({ scope: "international" }));
check("按 scope=international 筛选有结果", r.match_count > 0);
check(
  "scope=international 结果全是国际源",
  r.sources.every((s) => s.scope === "international"),
);

r = parse(HANDLERS.find_data_sources({ scope: "national", unit_of_analysis: "individual" }));
check("国家级个体层面源有结果", r.match_count > 0);

check("非法 scope 返回 isError", isError(HANDLERS.find_data_sources({ scope: "nonsense" })));

for (const u of ["country", "grid"]) {
  r = parse(HANDLERS.find_data_sources({ unit_of_analysis: u }));
  check(`按 ${u} 筛选有结果`, r.match_count > 0);
}

r = parse(HANDLERS.find_data_sources({ unit_of_analysis: "individual" }));
check(
  "个体层面筛选给出警告",
  typeof r.warning === "string" && r.warning.includes("海南本地的公开数据里没有这个层面的微观数据源"),
);

check(
  "非法 unit_of_analysis 返回 isError",
  isError(HANDLERS.find_data_sources({ unit_of_analysis: "nonsense" })),
);
check("未知方向返回 isError", isError(HANDLERS.find_data_sources({ topic: "nonexistent" })));
check("未知 source_id 返回 isError", isError(HANDLERS.get_source({ source_id: "nope" })));

r = parse(HANDLERS.list_cities({}));
check("list_cities 返回 19 个市县", r.cities.length === 19);
check("list_cities 返回经济圈分组", r.regions.length >= 4);

r = parse(HANDLERS.list_pitfalls({ severity: "high" }));
check("list_pitfalls 按严重程度筛", r.pitfalls.every((p) => p.severity === "high"));
check(
  "非法 severity 返回 isError",
  isError(HANDLERS.list_pitfalls({ severity: "nonsense" })),
);
r = parse(HANDLERS.list_pitfalls({}));
check("list_pitfalls 默认限 30 条精简列表",
  r.returned_count === 30 && r.match_count > 30 && !("detail" in r.pitfalls[0]));
r = parse(HANDLERS.list_pitfalls({ keyword: "12345", detail: true }));
check("list_pitfalls detail=true 给全文",
  r.pitfalls.length > 0 && typeof r.pitfalls[0].right_way === "string");
check("非法 limit 返回 isError", isError(HANDLERS.list_pitfalls({ limit: 0 })));
check("工具都标 readOnlyHint",
  TOOLS.every((t) => t.annotations?.readOnlyHint === true));

r = parse(HANDLERS.list_journals({}));
check("list_journals 有期刊", r.journals.length > 0);

r = parse(HANDLERS.assess_feasibility({ measures: "政策工具强度", unit_of_analysis: "individual" }));
check(
  "个体层面触发「海南本地没有微观源」警告",
  r.warnings.some((w) => w.includes("海南本地的公开数据里没有这个层面的微观数据源")),
);

r = parse(HANDLERS.assess_feasibility({ measures: "市县政务服务效能", unit_of_analysis: "city-county" }));
check("市县层面可行性判断有支撑源", r.supporting_sources.length > 0);

check("空 measures 返回 isError", isError(HANDLERS.assess_feasibility({ measures: "" })));

r = parse(HANDLERS.recommend_method({ question_type: "causal-policy", unit_of_analysis: "city-county" }));
check("recommend_method(因果+市县) 有结果", r.match_count > 0);
check(
  "recommend_method 结果全含 city-county",
  r.methods.every((m) => m.unit_levels.includes("city-county")),
);
check("recommend_method 带出报告要求", Boolean(r.reporting_requirements));

r = parse(HANDLERS.recommend_method({ question_type: "causal-policy", staggered_treatment: true }));
check("分批实施触发 TWFE 警告", r.warnings.some((w) => w.includes("双向固定效应")));

r = parse(HANDLERS.recommend_method({ unit_of_analysis: "individual" }));
check("个体层面方法推荐给警告", r.warnings.some((w) => w.includes("全国性调查能提供这个层面的数据")));

check(
  "非法 question_type 返回 isError",
  isError(HANDLERS.recommend_method({ question_type: "nonsense" })),
);
check(
  "非法 unit_of_analysis 返回 isError",
  isError(HANDLERS.recommend_method({ unit_of_analysis: "nonsense" })),
);

r = parse(HANDLERS.get_method({ method_id: "did-staggered" }));
check("get_method(did-staggered) 有完整条目", r.common_failures.length > 0);
check("get_method 带出关键实证发现", Boolean(r.key_empirical_finding));
check("未知 method_id 返回 isError", isError(HANDLERS.get_method({ method_id: "nope" })));

r = parse(HANDLERS.diagnose_insignificance({ method: "TWFE", staggered_treatment: true }));
check("diagnose_insignificance 返回六步", r.six_steps.length === 6);
check("diagnose_insignificance 匹配上方法", r.matched_method !== null);
check("分批实施附交叠 DID 特别提醒", Boolean(r.staggered_did_special));
check("带出禁止动作", r.forbidden_actions.length > 0);
check("带出合规表述模板", r.compliant_phrases.length > 0);

r = parse(HANDLERS.diagnose_insignificance({}));
check("不传参数也能返回六步", r.six_steps.length === 6);
check("不传参数不附交叠 DID 提醒", r.staggered_did_special === undefined);
check("不传参数 matched_method 为 null", r.matched_method === null);

// ---------------------------------------------------------------------------
console.log("HTTP 传输");

const BASE = "https://example.workers.dev";

function get(path, env = {}) {
  return worker.fetch(new Request(BASE + path, { method: "GET" }), env);
}

async function post(body, env = {}, extraHeaders = {}) {
  return worker.fetch(
    new Request(BASE + "/mcp", {
      method: "POST",
      headers: { "content-type": "application/json", ...extraHeaders },
      body: JSON.stringify(body),
    }),
    env,
  );
}

let res = await get("/healthz");
check("GET /healthz 返回 200", res.status === 200);
let health = await res.json();
check("healthz status 为 ok", health.status === "ok");
check("healthz 标注 runtime", health.runtime === "cloudflare-workers");
check("healthz tool_count 为 10", health.tool_count === 10);
check(`healthz source_count 为 ${SOURCES.length}`, health.source_count === SOURCES.length);
check(`healthz pitfall_count 为 ${PITFALLS.length}`, health.pitfall_count === PITFALLS.length);
check("healthz method_count 为 16", health.method_count === METHODS.length);
check(`healthz version 为 ${SERVER_VERSION}`, health.version === SERVER_VERSION);

res = await post({
  jsonrpc: "2.0", id: 1, method: "initialize",
  params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "0" } },
});
check("POST initialize 返回 200", res.status === 200);
let body = await res.json();
check("POST initialize 回 serverInfo", body.result.serverInfo.name === "hainan-pa-data");
check("initialize 带 Mcp-Session-Id", Boolean(res.headers.get("mcp-session-id")));
check("响应带 CORS 头", Boolean(res.headers.get("access-control-allow-origin")));

res = await post({ jsonrpc: "2.0", id: 2, method: "tools/list" });
body = await res.json();
check("POST tools/list 回 10 个工具", body.result.tools.length === 10);

res = await post({
  jsonrpc: "2.0", id: 3, method: "tools/call",
  params: { name: "list_cities", arguments: {} },
});
body = await res.json();
check("POST tools/call(list_cities) 回 19 个市县", parse(body.result).city_count === 19);

res = await post([
  { jsonrpc: "2.0", id: 4, method: "ping" },
  { jsonrpc: "2.0", id: 5, method: "ping" },
]);
body = await res.json();
check("批量请求回数组且长度 2", Array.isArray(body) && body.length === 2);

res = await post({ jsonrpc: "2.0", method: "notifications/initialized" });
check("只含通知返回 202", res.status === 202);
check("202 不带响应体", (await res.text()) === "");

res = await post({ jsonrpc: "2.0", id: 6, method: "nope" });
body = await res.json();
check("未知方法返回 -32601", body.error.code === -32601);

res = await post("这不是 JSON");
check("非法 JSON 返回 400", res.status === 400);

res = await get("/mcp");
check("GET /mcp 返回 405", res.status === 405);

res = await get("/nope");
check("未知路径返回 404", res.status === 404);

res = await worker.fetch(new Request(BASE + "/mcp", { method: "DELETE" }), {});
check("DELETE /mcp 返回 204", res.status === 204);

res = await worker.fetch(new Request(BASE + "/mcp", { method: "OPTIONS" }), {});
check("OPTIONS 返回 204", res.status === 204);
check("OPTIONS 声明允许的方法", (res.headers.get("access-control-allow-methods") ?? "").includes("POST"));

// Origin 白名单
res = await post(
  { jsonrpc: "2.0", id: 7, method: "ping" },
  { ALLOWED_ORIGINS: "https://claude.ai" },
  { origin: "https://evil.example" },
);
check("Origin 不在白名单返回 403", res.status === 403);

res = await post(
  { jsonrpc: "2.0", id: 8, method: "ping" },
  { ALLOWED_ORIGINS: "https://claude.ai" },
  { origin: "https://claude.ai" },
);
check("Origin 在白名单正常返回", res.status === 200);
check(
  "回显白名单里的 Origin",
  res.headers.get("access-control-allow-origin") === "https://claude.ai",
);

// ---------------------------------------------------------------------------
console.log("CPU 预算（Workers 免费版每请求 10ms）");

const CASES = [
  ["list_topics", {}],
  ["find_data_sources", { keyword: "政务服务效能" }],
  ["find_data_sources", { unit_of_analysis: "city-county" }],
  ["list_cities", {}],
  ["get_source", { source_id: "hainan-yearbook" }],
  ["list_pitfalls", {}],
  ["list_journals", {}],
  ["assess_feasibility", { measures: "市县政务服务效能", unit_of_analysis: "city-county" }],
  ["recommend_method", { question_type: "causal-policy", unit_of_analysis: "city-county" }],
  ["get_method", { method_id: "did-staggered" }],
  ["diagnose_insignificance", { method: "TWFE", staggered_treatment: true }],
];

const ROUNDS = 200;
const cpu = [];
for (const [name, args] of CASES) {
  const handler = HANDLERS[name];
  // 预热
  for (let i = 0; i < 20; i++) handler(args);
  const t0 = performance.now();
  for (let i = 0; i < ROUNDS; i++) handler(args);
  const ms = (performance.now() - t0) / ROUNDS;
  cpu.push([name, ms]);
}

const worst = cpu.reduce((a, b) => (b[1] > a[1] ? b : a));
for (const [name, ms] of cpu) {
  console.log(`    ${ms.toFixed(3)} ms  ${name}`);
}
console.log(`    最慢：${worst[0]} ${worst[1].toFixed(3)} ms`);

// 3 倍余量：Workers 的 CPU 通常比桌面慢，留够空间。
check(`最慢工具也低于 10ms 预算的 1/3（最慢 ${worst[1].toFixed(3)} ms）`, worst[1] < 10 / 3);

// ---------------------------------------------------------------------------
console.log("");
console.log(failed === 0 ? `全部通过（${passed} 项）` : `有失败项：通过 ${passed}，失败 ${failed}`);
process.exit(failed === 0 ? 0 : 1);
