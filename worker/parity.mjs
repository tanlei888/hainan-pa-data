/**
 * hainan-pa-data — Worker 版与 Python 版的一致性对照
 *
 *   node worker/parity.mjs
 *
 * 这个仓库有两份实现：server.py（本地 stdio / 自建 HTTP）和
 * worker/src/index.js（Cloudflare Worker）。数据文件是共用的，
 * 但筛选、排序、匹配、打分、报错文案都在各自的代码里，
 * 改了一边忘了另一边就会漂移。这个脚本对同一组输入分别调两边的
 * 10 个工具，逐字比较输出（含错误信息），不一致就以非零码退出。
 *
 * 需要本机有 Python 3.9+。不在 PATH 里就用环境变量指：
 *   $env:PYTHON = "C:/path/to/python.exe"; node worker/parity.mjs
 */

import { execFileSync } from "node:child_process";
import { writeFileSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { HANDLERS as JS } from "./src/index.js";

const PY = process.env.PYTHON || "python";
const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");

/** 覆盖 10 个工具的正常路径、筛选组合和各类报错。 */
const CASES = [
  ["list_topics", {}],
  ["find_data_sources", { topic: "policy-text" }],
  ["find_data_sources", { keyword: "政务服务效能" }],
  ["find_data_sources", { keyword: "市县 政务服务" }],
  ["find_data_sources", { unit_of_analysis: "city-county" }],
  ["find_data_sources", { unit_of_analysis: "individual" }],
  ["find_data_sources", { topic: "emergency", unit_of_analysis: "province" }],
  ["find_data_sources", { unit_of_analysis: "nonsense" }],
  ["find_data_sources", { topic: "nonexistent" }],
  ["find_data_sources", { keyword: "完全不存在的东西zzz" }],
  ["find_data_sources", { topic: "literature" }],
  ["find_data_sources", { scope: "hainan" }],
  ["find_data_sources", { scope: "national" }],
  ["find_data_sources", { scope: "international" }],
  ["find_data_sources", { scope: "national", unit_of_analysis: "individual" }],
  ["find_data_sources", { scope: "hainan", unit_of_analysis: "individual" }],
  ["find_data_sources", { scope: "nonsense" }],
  ["find_data_sources", { unit_of_analysis: "country" }],
  ["find_data_sources", { unit_of_analysis: "grid" }],
  ["find_data_sources", { unit_of_analysis: "firm" }],
  ["list_cities", {}],
  ["get_source", { source_id: "hainan-yearbook" }],
  ["get_source", { source_id: "cgss" }],
  ["get_source", { source_id: "wgi" }],
  ["get_source", { source_id: "nope" }],
  ["list_pitfalls", {}],
  ["list_pitfalls", { severity: "high" }],
  ["list_pitfalls", { topic: "business-env" }],
  ["list_pitfalls", { keyword: "12345 满意率" }],
  ["list_pitfalls", { keyword: "海南 覆盖" }],
  ["list_pitfalls", { severity: "nonsense" }],
  ["list_pitfalls", { limit: 5 }],
  ["list_pitfalls", { limit: 500 }],
  ["list_pitfalls", { limit: 0 }],
  ["list_pitfalls", { limit: "5" }],
  ["list_pitfalls", { keyword: "12345", detail: true }],
  ["get_source", { source_id: "yearbook" }],
  ["list_journals", {}],
  ["list_journals", { category: "政治学" }],
  ["assess_feasibility", { measures: "政策工具强度", unit_of_analysis: "individual" }],
  ["assess_feasibility", { measures: "市县政务服务效能", unit_of_analysis: "city-county" }],
  ["assess_feasibility", { measures: "生产安全事故起数", topic: "emergency" }],
  ["assess_feasibility", { measures: "完全不存在的指标xyz" }],
  ["assess_feasibility", { measures: "" }],
  ["recommend_method", { question_type: "causal-policy", unit_of_analysis: "city-county" }],
  ["recommend_method", { question_type: "causal-policy", staggered_treatment: true }],
  ["recommend_method", { unit_of_analysis: "individual" }],
  ["recommend_method", { question_type: "mechanism" }],
  ["recommend_method", { keyword: "问卷" }],
  ["recommend_method", { question_type: "nonsense" }],
  ["recommend_method", { unit_of_analysis: "nonsense" }],
  ["get_method", { method_id: "did-staggered" }],
  ["get_method", { method_id: "survey-sem" }],
  ["get_method", { method_id: "nope" }],
  ["diagnose_insignificance", {}],
  ["diagnose_insignificance", { method: "TWFE", staggered_treatment: true }],
  ["diagnose_insignificance", { method: "PSM-DID" }],
  ["diagnose_insignificance", { keyword: "功效" }],
  ["diagnose_insignificance", { method: "nope" }],
];

const pySrc = `import json, sys
sys.path.insert(0, ${JSON.stringify(ROOT)})
import server
CASES = json.loads(${JSON.stringify(JSON.stringify(CASES))})
out = []
for name, args in CASES:
    out.append(server.HANDLERS[name](args))
sys.stdout.write(json.dumps(out, ensure_ascii=False))
`;

const tmp = join(tmpdir(), `hainan-pa-parity-${process.pid}.py`);
writeFileSync(tmp, pySrc);

let pyOut;
try {
  pyOut = JSON.parse(
    execFileSync(PY, [tmp], { encoding: "utf8", cwd: ROOT, maxBuffer: 1 << 28 }),
  );
} catch (e) {
  console.error(`调 Python 失败（${PY}）。用环境变量 PYTHON 指定解释器路径。`);
  console.error(String(e.stderr || e.message).slice(0, 2000));
  process.exit(2);
} finally {
  try { unlinkSync(tmp); } catch {}
}

/** 取出可比载荷：成功就解 text 里的 JSON，失败就比错误信息原文。 */
function payload(result) {
  if (result.isError) return { __error: result.content[0].text };
  return JSON.parse(result.content[0].text);
}

/** 对象键排序，消除两边键序差异。 */
function norm(v) {
  if (Array.isArray(v)) return v.map(norm);
  if (v && typeof v === "object") {
    const out = {};
    for (const k of Object.keys(v).sort()) out[k] = norm(v[k]);
    return out;
  }
  return v;
}

/** 打印第一处不同的键路径，方便定位。 */
function firstDiff(x, y, path) {
  if (typeof x !== "object" || x === null || typeof y !== "object" || y === null) {
    console.log(`        ${path || "(根)"}`);
    console.log(`          Worker: ${JSON.stringify(x).slice(0, 300)}`);
    console.log(`          Python: ${JSON.stringify(y).slice(0, 300)}`);
    return;
  }
  for (const k of new Set([...Object.keys(x), ...Object.keys(y)])) {
    if (JSON.stringify(norm(x[k])) !== JSON.stringify(norm(y[k]))) {
      firstDiff(x[k], y[k], path ? `${path}.${k}` : k);
      return;
    }
  }
}

let diffs = 0;
for (let i = 0; i < CASES.length; i++) {
  const [name, args] = CASES[i];
  const label = `${name}(${JSON.stringify(args)})`;
  let jsP, pyP;
  try {
    jsP = payload(JS[name](args));
  } catch (e) {
    jsP = { __threw: String(e) };
  }
  try {
    pyP = payload(pyOut[i]);
  } catch (e) {
    pyP = { __threw: String(e) };
  }
  if (JSON.stringify(norm(jsP)) === JSON.stringify(norm(pyP))) {
    console.log(`  一致  ${label}`);
  } else {
    diffs++;
    console.log(`  差异  ${label}`);
    firstDiff(norm(jsP), norm(pyP), "");
  }
}

console.log("");
console.log(
  diffs === 0
    ? `全部一致（${CASES.length} 个用例）`
    : `有 ${diffs} 处差异，共 ${CASES.length} 个用例`,
);
process.exit(diffs === 0 ? 0 : 1);
