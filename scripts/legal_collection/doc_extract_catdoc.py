#!/usr/bin/env python3
"""对官方老版 .doc（OLE2）用 catdoc 提取文本并拆条。

背景：flk 对 2020 修正批司法解释只提供旧版 .doc/扫描 PDF，无法用 docx 管线拆分。
本脚本在一次性 Docker 容器（ubuntu:22.04 + catdoc）中提取 UTF-8 文本，复用
collect_flk.split_articles 的拆条逻辑，输出到独立文件（不与主 articles.jsonl 合并），
全部记录标记 quality_flags=[legacy_doc_catdoc_extraction] 且 review_status=
pending_human_review；catdoc 对 fast-saved 文档可能丢失部分信息，需人工核验。

用法（在装有 docker 的环境运行，如采集服务器）：
    python3 doc_extract_catdoc.py --batch-dir batch-20261025-02 [--law-name 民间借贷]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_flk import split_articles  # noqa: E402


def catdoc_extract(doc_path: Path, batch_dir: Path) -> str:
    """在一次性 Ubuntu 容器内用 catdoc 提取 doc 文本，返回 UTF-8 字符串。"""
    rel = doc_path.relative_to(batch_dir)
    result = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{batch_dir}:/work", "ubuntu:22.04",
         "bash", "-c",
         f'apt-get update -qq 2>/dev/null; apt-get install -y -qq catdoc >/dev/null 2>&1; '
         f'catdoc -d utf-8 "/work/{rel.as_posix()}"'],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(f"catdoc 失败: {result.stderr[-200:]}")
    return result.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--law-name", default="")
    args = ap.parse_args()
    batch = Path(args.batch_dir)
    src = batch / "sources"

    docs = [json.loads(l) for l in (batch / "documents.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    targets = [d for d in docs
               if "legacy_doc_format_no_text_split" in (d.get("quality_flags") or [])
               and (not args.law_name or args.law_name in d["law_name"])]

    docs_out = batch / "documents-catdoc-extracted.jsonl"
    arts_out = batch / "articles-catdoc-extracted.jsonl"
    extracted = 0
    for d in targets:
        doc_file = next((src / d["source_file"]).parent.glob(d["law_name"] + "_*.doc"), None)
        if doc_file is None or not doc_file.exists():
            print(f"[SKIP] 无 .doc 文件: {d['law_name']}", flush=True)
            continue
        try:
            text = catdoc_extract(doc_file, batch)
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {d['law_name']}: {exc}", flush=True)
            continue
        txt_name = doc_file.stem + ".catdoc.txt"
        (src / txt_name).write_text(text, encoding="utf-8")
        txt_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()

        paras = [ln.strip() for ln in text.splitlines() if ln.strip()]
        articles, issues = split_articles(paras)
        flags = ["legacy_doc_catdoc_extraction", "pending_verbatim_check"]
        doc_row = dict(d)
        doc_row.update({
            "source_file": d["source_file"],
            "source_txt": txt_name,
            "source_txt_sha256": txt_sha,
            "extraction_method": "flk_official_doc_catdoc_v1",
            "quality_flags": flags,
            "articles_docx": len(articles),
            "extraction_issues": issues[:10],
        })
        with docs_out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(doc_row, ensure_ascii=False) + "\n")
        with arts_out.open("a", encoding="utf-8") as fh:
            for a in articles:
                fh.write(json.dumps({
                    "document_id": d["document_id"],
                    "version_id": d["version_id"],
                    "article_id": f'{d["version_id"]}:{a["article_no"]}',
                    "law_name": d["law_name"],
                    "law_short": d["law_short"],
                    "article_no": a["article_no"],
                    "article_num": a["article_num"],
                    "content": a["content"],
                    "chapter": a.get("chapter"),
                    "effective_date": d.get("effective_date"),
                    "source_url": d.get("source_url"),
                    "source_locator": f"catdoc://{doc_file.name}#{a['article_no']}",
                    "source_sha256": txt_sha,
                    "review_status": "pending_human_review",
                    "quality_flags": flags,
                }, ensure_ascii=False) + "\n")
        extracted += 1
        first = articles[0]["content"][:60] if articles else "(无条文)"
        print(f"[OK] {d['law_name']}: {len(articles)} 条 | 首条: {first}", flush=True)
    print(f"done: {extracted} documents extracted", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
