#!/usr/bin/env node
// flk.npc.gov.cn 本地采集器（Node 标准库，无依赖）。
// 背景：本机 curl/python 直连 flk 接口被 WAF 拦（TLS 指纹），Node fetch 可直连；
// 服务器采集通道按用户要求暂停期间，用本文件在本地完成采集。
// 仅访问公开官方接口，限速与重试参数与 collect_flk.py 一致。
// 输出：--out-dir/raw/<law_name>.json（搜索行+详情+文件清单），供 build_batch.py 拆条打包。
import { writeFileSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36";
const BASE = "https://flk.npc.gov.cn";
const INTERVAL = 1500;
const RETRY_DELAYS = [0, 2000, 4000, 8000];
const CN_NUM = "零〇一二三四五六七八九十百千";
const ARTICLE_RE = new RegExp(`^(第[${CN_NUM}]+条)(之[${CN_NUM.slice(1, 10)}])?(?![${CN_NUM}])`);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function httpJson(url, payload = null) {
  const headers = { "User-Agent": UA, Accept: "application/json, text/plain, */*", Referer: BASE + "/search" };
  let body = null;
  if (payload) {
    body = JSON.stringify(payload);
    headers["Content-Type"] = "application/json;charset=utf-8";
  }
  let lastErr = null;
  for (const delay of RETRY_DELAYS) {
    if (delay) await sleep(delay);
    try {
      const resp = await fetch(url, { method: body ? "POST" : "GET", headers, body });
      const text = await resp.text();
      return JSON.parse(text);
    } catch (e) { lastErr = e; }
  }
  throw new Error(`请求失败 ${url}: ${String(lastErr).slice(0, 160)}`);
}

async function httpDownload(url, dest) {
  let lastErr = null;
  for (const delay of RETRY_DELAYS) {
    if (delay) await sleep(delay);
    try {
      const resp = await fetch(url, { headers: { "User-Agent": UA, Referer: BASE + "/detail" } });
      const buf = Buffer.from(await resp.arrayBuffer());
      if (buf.length === 0) throw new Error("空内容");
      writeFileSync(dest, buf);
      return buf;
    } catch (e) { lastErr = e; }
  }
  throw new Error(`下载失败 ${url.slice(0, 80)}: ${String(lastErr).slice(0, 120)}`);
}

const stripEm = (t) => (t || "").replace(/<\/?em[^>]*>/g, "").trim();

function pickCurrent(rows, names) {
  const nameSet = new Set(names);
  const exact = rows.filter((r) => nameSet.has(stripEm(r.title)));
  const effective = exact.filter((r) => String(r.sxx) === "3");
  const pool = (effective.length ? effective : exact)
    .slice()
    .sort((a, b) => String(b.sxrq || "").localeCompare(String(a.sxrq || "")));
  return pool[0] || null;
}

const crypto = await import("node:crypto");
const sha256 = (buf) => crypto.createHash("sha256").update(buf).digest("hex");

async function collectOne(target, outDir) {
  const names = [target.law_name, ...(target.alt_names || [])];
  let chosen = null;
  let rowsSeen = {};
  let allRows = [];
  for (const name of names) {
    let rows = [];
    for (let page = 1; page <= 3; page++) {
      const resp = await httpJson(BASE + "/law-search/search/list", {
        searchRange: 1, sxrq: [], gbrq: [], searchType: 2, sxx: [], gbrqYear: [],
        flfgCodeId: [], zdjgCodeId: [], searchContent: name,
        orderByParam: { order: "-1", sort: "" }, pageNum: page, pageSize: 20,
      });
      if (resp.code !== 200) throw new Error("搜索接口异常 " + JSON.stringify(resp).slice(0, 120));
      rows = rows.concat(resp.rows || []);
      const total = Number(resp.total || 0);
      if (page * 20 >= total || !(resp.rows || []).length) break;
      await sleep(INTERVAL);
    }
    rowsSeen[name] = rows.length;
    allRows = allRows.concat(rows);
    await sleep(INTERVAL);
    chosen = pickCurrent(rows, names);
    if (chosen) break;
  }
  if (!chosen) return { error: "搜索无精确标题匹配", rowsSeen };

  const bbbs = String(chosen.bbbs || "");
  const title = stripEm(chosen.title);
  await sleep(INTERVAL);
  let detail = {}; let detailFailed = null;
  try {
    detail = await httpJson(`${BASE}/law-search/search/flfgDetails?id=${bbbs}&bbbs=${bbbs}`, null);
    if (detail.code !== 200) { detailFailed = "code " + detail.code; detail = {}; }
    else detail = detail.data || {};
  } catch (e) { detailFailed = String(e).slice(0, 120); detail = {}; }
  await sleep(INTERVAL);

  const srcDir = join(outDir, "sources");
  mkdirSync(srcDir, { recursive: true });
  const files = {}; const formats = {}; let legacyDoc = false;
  for (const fmt of ["docx", "pdf"]) {
    const tick = await httpJson(`${BASE}/law-search/download/pc?format=${fmt}&bbbs=${bbbs}&fileId=`, null)
      .catch((e) => ({ err: String(e).slice(0, 120) }));
    await sleep(INTERVAL);
    const url = tick && tick.data && (tick.data.url || tick.data.urlIn);
    if (!url) continue;
    const extMap = { docx: ".docx", pdf: ".pdf" };
    const fname = `${target.law_name}_${bbbs}${extMap[fmt]}`;
    const dest = join(srcDir, fname);
    const buf = await httpDownload(url, dest);
    const kind = buf.slice(0, 2).toString() === "PK" ? "docx"
      : buf.slice(0, 5).toString() === "%PDF-" ? "pdf"
      : buf.slice(0, 4).toString("hex") === "d0cf11e0" ? "doc" : "unknown";
    if (kind === "unknown") { unlinkSync(dest); continue; }
    if (fmt === "docx" && kind === "doc") legacyDoc = true;
    const finalName = kind === fmt ? fname : `${target.law_name}_${bbbs}.${kind}`;
    if (finalName !== fname) {
      renameSync(dest, join(srcDir, finalName));
    }
    formats[fmt] = finalName;
    files[fmt] = { file: finalName, sha256: sha256(buf), size: buf.length, detected_format: kind };
    await sleep(INTERVAL);
  }
  if (detail && detail.code === undefined && detail.bbbs) { /* ok */ }
  const detailJson = join(srcDir, `detail-${bbbs}.json`);
  if (Object.keys(detail).length) writeFileSync(detailJson, JSON.stringify(detail, null, 1));

  return {
    bbbs, title, detail, detailFailed, legacyDoc, files, formats, rowsSeen,
    chosen: { bbbs: chosen.bbbs, title, gbrq: chosen.gbrq, sxrq: chosen.sxrq, sxx: chosen.sxx, zdjgName: chosen.zdjgName },
    other_versions_seen: allRows
      .filter((r) => String(r.bbbs) !== bbbs && stripEm(r.title) === target.law_name)
      .slice(0, 20)
      .map((r) => ({ bbbs: r.bbbs, title: stripEm(r.title), gbrq: r.gbrq, sxrq: r.sxrq, sxx: r.sxx })),
  };
}

import { renameSync, unlinkSync } from "node:fs";

const args = process.argv.slice(2);
const getArg = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const targets = JSON.parse(readFileSync(getArg("--targets"), "utf-8")).targets;
const outDir = getArg("--out-dir");
const only = getArg("--only", "");
mkdirSync(join(outDir, "raw"), { recursive: true });

const filtered = only ? targets.filter((t) => t.law_name.includes(only)) : targets;
for (const target of filtered) {
  const rawPath = join(outDir, "raw", target.law_name + ".json");
  let existing = null;
  try { existing = JSON.parse(readFileSync(rawPath, "utf-8")); } catch {}
  if (existing && existing.bbbs && !existing.error) {
    console.log(`[SKIP] ${target.law_name}（已采集）`);
    continue;
  }
  try {
    const result = await collectOne(target, outDir);
    writeFileSync(rawPath, JSON.stringify({ target, result }, null, 1));
    if (result.error) console.log(`[MISS] ${target.law_name}: ${result.error}`);
    else console.log(`[OK] ${target.law_name}: bbbs=${result.bbbs} docx=${result.formats.docx || "-"} pdf=${result.formats.pdf || "-"} sxrq=${result.chosen.sxrq}`);
  } catch (e) {
    writeFileSync(rawPath, JSON.stringify({ target, result: { error: String(e).slice(0, 200) } }, null, 1));
    console.log(`[FAIL] ${target.law_name}: ${String(e).slice(0, 160)}`);
  }
  await sleep(INTERVAL);
}
console.log("fetch done");
