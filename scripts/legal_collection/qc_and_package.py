#!/usr/bin/env python3
"""批次候选数据自动 QC 与交付打包（本地运行）。

输入：批次目录（含 manifest.json / documents.jsonl / articles.jsonl / sources/）
输出（写回批次目录）：
- review-report.md   自动检查结果、种子对照、异常清单、抽样记录、待人工核验项
- samples.jsonl      10 条分散抽样完整记录
- checksums.sha256   批次内全部交付文件 SHA256（不含本清单自身）

只做机器检查；未取得人工逐条核验前，数据保持 pending_human_review 状态。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import yaml

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GARBLED = re.compile(r"[\ufffd]|锟斤拷|烫烫|å|æ|ç")

DOC_REQUIRED = [
    "document_id", "version_id", "law_name", "law_short", "document_type",
    "issuer", "document_number", "jurisdiction", "publication_date",
    "effective_date", "expiry_date", "amendment_date", "validity_status",
    "source_url", "canonical_url", "source_file", "source_sha256",
    "retrieved_at", "review_status", "extraction_method", "quality_flags",
]
ART_REQUIRED = [
    "document_id", "version_id", "article_id", "law_name", "law_short",
    "article_no", "article_num", "content", "chapter", "effective_date",
    "source_url", "source_locator", "source_sha256", "review_status",
    "quality_flags",
]


def norm(text: str) -> str:
    return re.sub(r"[\s\u3000]+", "", text or "")


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--seed", default="data/seed_statutes.yaml")
    ap.add_argument("--wishlist", default="data/statute_wishlist.yaml")
    args = ap.parse_args()

    batch = Path(args.batch_dir)
    docs = load_jsonl(batch / "documents.jsonl")
    arts = load_jsonl(batch / "articles.jsonl")
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    repo = batch
    while not (repo / "data" / "seed_statutes.yaml").exists() and repo.parent != repo:
        repo = repo.parent
    seed_path = repo / "data" / "seed_statutes.yaml"
    wishlist_path = repo / "data" / "statute_wishlist.yaml"

    report: list[str] = []
    add = report.append
    add("# 批次审核报告（自动检查部分）")
    add("")
    add(f"批次：{manifest.get('batch_id')}；采集时间：{manifest.get('collected_at')}；"
        f"采集器：{manifest.get('collector_version')}")
    add("")

    issues: list[str] = []

    # ---- schema 检查 ----
    for d in docs:
        for f in DOC_REQUIRED:
            if f not in d:
                issues.append(f"{d.get('law_name')} documents.jsonl 缺字段 {f}")
        for f in ("publication_date", "effective_date"):
            v = d.get(f)
            if v is not None and not (isinstance(v, str) and ISO_DATE.match(v)):
                issues.append(f"{d.get('law_name')} {f} 非ISO日期: {v}")
        if d.get("source_sha256") and not SHA256_RE.match(d["source_sha256"]):
            issues.append(f"{d.get('law_name')} source_sha256 格式错误")
        if d.get("review_status") != "pending_human_review":
            issues.append(f"{d.get('law_name')} review_status 异常: {d.get('review_status')}")
        src = batch / "sources" / (d.get("source_file") or "!!")
        if not src.exists():
            issues.append(f"{d.get('law_name')} 原始文件缺失: {d.get('source_file')}")
        elif hashlib.sha256(src.read_bytes()).hexdigest() != d.get("source_sha256"):
            issues.append(f"{d.get('law_name')} docx sha256 与记录不符")
    for a in arts:
        for f in ART_REQUIRED:
            if f not in a:
                issues.append(f"{a.get('law_name')}.{a.get('article_no')} articles.jsonl 缺字段 {f}")
        if not norm(a.get("content", "")):
            issues.append(f"{a.get('law_name')}.{a.get('article_no')} 正文为空")
        if GARBLED.search(a.get("content", "")):
            issues.append(f"{a.get('law_name')}.{a.get('article_no')} 疑似乱码")

    # ---- 唯一性与来源一致性 ----
    ids = [a.get("article_id") for a in arts]
    dup_ids = [k for k, v in Counter(ids).items() if v > 1]
    if dup_ids:
        issues.append(f"article_id 重复 {len(dup_ids)} 组: {dup_ids[:5]}")
    doc_ids = {d["document_id"] for d in docs}
    orphan = {a.get("document_id") for a in arts} - doc_ids
    if orphan:
        issues.append(f"articles 引用了不存在的 document_id: {orphan}")
    for a in arts:
        d = next((x for x in docs if x["document_id"] == a["document_id"]), None)
        if d and a.get("source_sha256") != d.get("source_sha256"):
            issues.append(f"{a.get('law_name')}.{a.get('article_no')} 条文哈希与文档不符")

    # ---- 条号连续性（信息项，修正删除条号属正常）----
    seq_notes: list[str] = []
    by_doc: dict[str, list[dict]] = defaultdict(list)
    for a in arts:
        by_doc[a["document_id"]].append(a)
    for d in docs:
        nums = sorted(a["article_num"] for a in by_doc[d["document_id"]] if a["article_num"])
        gaps = [n for n in range(1, max(nums) + 1) if n not in set(nums)] if nums else []
        if gaps:
            seq_notes.append(
                f"{d['law_short']}: 最大条号 {max(nums)}，缺号 {len(gaps)} 个"
                f"（{gaps[:8]}{'…' if len(gaps) > 8 else ''}）；修正版本删条属正常，已记录")

    # ---- 种子 97 条对照 ----
    seed_rows = []
    if seed_path.exists():
        seed = yaml.safe_load(seed_path.read_text(encoding="utf-8"))
        seed_rows = seed.get("statutes") or []
    batch_index = {(a["law_short"], a["article_no"]): a for a in arts}
    same = differs = missing = 0
    diff_list: list[str] = []
    for s in seed_rows:
        key = (s["law_short"], s["article_no"])
        a = batch_index.get(key)
        if a is None:
            missing += 1
            diff_list.append(f"未找到: {key[0]}.{key[1]}")
            continue
        if norm(s["content"]) == norm(a["content"]):
            same += 1
        else:
            differs += 1
            diff_list.append(f"文本不同: {key[0]}.{key[1]}（种子施行 {s.get('effective_date')} vs 现行施行 {a.get('effective_date')}）")
    add("## 与已核验种子 97 条对照")
    add("")
    add(f"种子 {len(seed_rows)} 条；与现行官方文本逐字一致（规范化空白后）{same} 条；"
        f"文本不同 {differs} 条；未找到 {missing} 条。")
    for line in diff_list:
        add(f"- {line}")
    add("")
    add("说明：文本不同通常代表种子条文对应旧版本、或拆分边界差异，需人工对照核验，不得自动覆盖种子。")
    add("")

    # ---- wishlist 覆盖检查 ----
    wl_refs = []
    if wishlist_path.exists():
        wl = yaml.safe_load(wishlist_path.read_text(encoding="utf-8"))
        for s in (wl.get("statutes") or []):
            ref = s.get("ref", "")
            wl_refs.append(ref)
    wl_check = []
    for ref in wl_refs:
        if ref.startswith("民法典."):
            short, no = "民法典", ref.split(".", 1)[1]
            a = batch_index.get((short, no))
            wl_check.append((ref, bool(a and norm(a["content"]))))
    add("## 案情缺口（wishlist）覆盖")
    add("")
    for ref, ok in wl_check:
        add(f"- {'已包含于现行民法典全文' if ok else '未包含'}：{ref}")
    add("")
    add("注意：包含全文不等于完成入库与咨询接线；接线由 Codex 按交接文档后续执行。")
    add("")

    # ---- 领域/类型统计 ----
    add("## 数量统计")
    add("")
    add(f"法规 {len(docs)} 部（版本 {len(docs)} 个）；条文 {len(arts)} 条；原始文件 "
        f"{len(list((batch / 'sources').glob('*'))) if (batch / 'sources').exists() else 0} 个。")
    add("")
    type_counter = Counter(d["document_type"] for d in docs)
    add("按类型：" + "；".join(f"{k} {v} 部" for k, v in sorted(type_counter.items())))
    add("")
    add("| 法规 | 类型 | 制定机关 | 公布 | 施行 | 条文数 | 效力状态 | 质量标记 |")
    add("|---|---|---|---|---|---:|---|---|")
    for d in sorted(docs, key=lambda x: (x.get("priority", ""), x.get("law_name", ""))):
        n = len(by_doc[d["document_id"]])
        add(f"| {d['law_name']} | {d['document_type']} | {d.get('issuer') or '—'} | "
            f"{d.get('publication_date') or '—'} | {d.get('effective_date') or '—'} | "
            f"{n} | {d['validity_status']} | {'、'.join(d['quality_flags']) or '无'} |")
    add("")
    if seq_notes:
        add("## 条号连续性备注")
        add("")
        for line in seq_notes:
            add(f"- {line}")
        add("")

    # ---- 抽样 ----
    rng = random.Random(20261025)
    sampled = sorted(rng.sample(range(len(arts)), min(10, len(arts))))
    samples = [arts[i] for i in sampled]
    (batch / "samples.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in samples), encoding="utf-8")
    add("## 抽样记录（10 条分散样本，供人工对照，不代替全量核验）")
    add("")
    for s in samples:
        add(f"- `{s['law_short']}.{s['article_no']}` {s['source_locator']} "
            f"原文SHA256={s['source_sha256'][:16]}…")
    add("")
    add("人工核验方式：打开 source_url 官方详情页下载 Word，与本条 content 逐字对照；"
        "对照方法与 docs/legal-data-verification-checklist.md 一致。")
    add("")

    # ---- 异常与待人工核验 ----
    add("## 自动检查异常清单")
    add("")
    if issues:
        for line in sorted(set(issues)):
            add(f"- {line}")
    else:
        add("- 无（自动检查全部通过）")
    add("")
    add("## 待人工核验项")
    add("")
    add("- 全部 100% 条文保持 pending_human_review；机器检查（结构、树交叉校验、哈希、去重、乱码）"
        "不能替代人工逐条对照。")
    add("- document_number：flk 官方 docx 未包含文号/题注段落，本批保留 null；文号需从官方公布"
        "文件（常委会公报/国务院公报/最高法公告）补充核验。")
    add("- 其他版本（other_versions_seen）仅记录搜索所见元数据，未采集其正文；历史版本使用前必须单独核验。")
    add("- 法条 SQLite 现库无地域/版本字段，本批候选保留完整版本信息，入库升级由 Codex 负责。")
    add("")

    (batch / "review-report.md").write_text("\n".join(report), encoding="utf-8")

    # ---- checksums ----
    lines = []
    for p in sorted(batch.rglob("*")):
        if p.is_file() and p.name != "checksums.sha256":
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            lines.append(f"{digest}  {p.relative_to(batch).as_posix()}")
    (batch / "checksums.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"QC done: {len(docs)} documents, {len(arts)} articles, "
          f"seed same/differs/missing = {same}/{differs}/{missing}, issues={len(set(issues))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
