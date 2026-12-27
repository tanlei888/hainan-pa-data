#!/usr/bin/env node
/**
 * hainan-pa-data — npm 入口（stdio）
 *
 *   npx -y hainan-pa-data
 *
 * 复用 Worker 版的 dispatch（同一套 10 个工具、同一份数据），
 * 只是把传输换成 stdio 的逐行 JSON-RPC。需要 Node.js 22+。
 */

import { createInterface } from "node:readline";
import { dispatch } from "../worker/src/index.js";

const rl = createInterface({ input: process.stdin, terminal: false });

rl.on("line", (line) => {
  const text = line.trim();
  if (!text) return;
  let msg;
  try {
    msg = JSON.parse(text);
  } catch {
    process.stdout.write(
      JSON.stringify({
        jsonrpc: "2.0",
        id: null,
        error: { code: -32700, message: "Parse error" },
      }) + "\n",
    );
    return;
  }
  const batch = Array.isArray(msg);
  const responses = [];
  for (const item of batch ? msg : [msg]) {
    const out = dispatch(item);
    if (out !== null) responses.push(out);
  }
  if (responses.length === 0) return;
  process.stdout.write(
    JSON.stringify(batch ? responses : responses[0]) + "\n",
  );
});
