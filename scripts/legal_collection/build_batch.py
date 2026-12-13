#!/usr/bin/env python3
"""把 collect_local.mjs 的 raw 采集结果拆条打包为候选数据 v1 批次。

复用 collect_flk.py 的拆条/校验逻辑（docx 解析、条号转换、内容树交叉校验），
保证与服务器批次同一套拆分语义。用法：
    python3 build_batch.py --raw-dir <out-dir> --targets targets_*.json
输出（写入 --raw-dir 同级）：documents.jsonl / articles.jsonl / manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_flk import (  # noqa: E402
    docx_paragraphs, split_articles, tree_article_titles, now_iso,
)

BASE = "https://flk.npc.gov.cn"


def build_one(raw: dict, src_dir: Path) -> tuple[dict | None, list[dict], dict]:
    target = raw["target"]
    result = raw["result"]
    if result.get("error"):
        return None, [], {"error": result["error"]}

    law_name = target["law_name"]
    bbbs = result["bbbs"]
    chosen = result["chosen"]
    detail = result.get("detail") or {}
    files = result.get("files") or {}
    formats = result.get("formats") or {}
    detail_failed = result.get("detailFailed")

    docx_entry = files.get("docx") if files.get("docx", {}).get("detected_format") == "docx" else None
    if docx_entry is None:
        # 无法用 docx 管线拆分（老 .doc / 扫描 PDF / 未取到文件）：按交接要求
        # 保留原始材料并标记待人工处理，不强行拆分正文。
        src_entry = files.get("docx") or files.get("pdf") or {}
        document = {
            "document_id": "flkdoc-" + hashlib.sha256(law_name.encode("utf-8")).hexdigest()[:12],
            "version_id": "flkv-" + bbbs,
            "law_name": law_name,
            "law_short": target.get("law_short") or law_name,
            "document_type": target.get("document_type") or "unknown",
            "issuer": detail.get("zdjgName") or chosen.get("zdjgName") or None,
            "document_number": None,
            "jurisdiction": "全国",
            "publication_date": detail.get("gbrq") or chosen.get("gbrq"),
            "effective_date": detail.get("sxrq") or chosen.get("sxrq"),
            "expiry_date": None,
            "amendment_date": None,
            "validity_status": "effective" if str(detail.get("sxx", chosen.get("sxx"))) == "3" else f"unknown_sxx_{detail.get('sxx', chosen.get('sxx'))}",
            "validity_basis": "flk 接口 sxx=3（有效）",
            "source_url": BASE + "/detail?" + urllib.parse.urlencode({"title": chosen.get("title") or law_name, "id": bbbs}),
            "canonical_url": BASE + "/detail?" + urllib.parse.urlencode({"title": chosen.get("title") or law_name, "id": bbbs}),
            "source_file": src_entry.get("file"),
            "source_sha256": src_entry.get("sha256"),
            "source_pdf": (files.get("pdf") or {}).get("file"),
            "source_pdf_sha256": (files.get("pdf") or {}).get("sha256"),
            "retrieved_at": now_iso(),
            "review_status": "pending_human_review",
            "extraction_method": "raw_file_only_no_text_split",
            "quality_flags": ["legacy_doc_format_no_text_split"] if files else ["download_unavailable_raw_only"],
            "priority": target.get("priority"),
            "expected_id_match": None,
            "other_versions_seen": result.get("other_versions_seen") or [],
        }
        return document, [], {"no_articles": True, "bbbs": bbbs}

    docx_name = formats["docx"]
    docx_path = src_dir / docx_name
    paras = docx_paragraphs(docx_path)
    articles, issues = split_articles(paras)
    tree_titles = tree_article_titles(detail.get("content") or {})
    docx_nos = [a["article_no"] for a in articles]
    if tree_titles:
        tree_only = [t for t in tree_titles if t not in docx_nos]
        docx_only = [t for t in docx_nos if t not in tree_titles]
    else:
        tree_only = []
        docx_only = []

    detail_url = BASE + "/detail?" + urllib.parse.urlencode({"title": chosen.get("title") or law_name, "id": bbbs})
    row_meta = {
        "issuer": chosen.get("zdjgName"),
        "publication_date": chosen.get("gbrq"),
        "effective_date": chosen.get("sxrq"),
        "sxx": chosen.get("sxx"),
    }
    document = {
        "document_id": "flkdoc-" + hashlib.sha256(law_name.encode("utf-8")).hexdigest()[:12],
        "version_id": "flkv-" + bbbs,
        "law_name": law_name,
        "law_short": target.get("law_short") or law_name,
        "document_type": target.get("document_type") or "unknown",
        "issuer": detail.get("zdjgName") or row_meta["issuer"] or None,
        "document_number": None,
        "jurisdiction": "全国",
        "publication_date": detail.get("gbrq") or row_meta["publication_date"],
        "effective_date": detail.get("sxrq") or row_meta["effective_date"],
        "expiry_date": None,
        "amendment_date": None,
        "validity_status": "effective" if str(detail.get("sxx", row_meta["sxx"])) == "3" else f"unknown_sxx_{detail.get('sxx', row_meta['sxx'])}",
        "validity_basis": "flk 接口 sxx=3（有效）；公布/施行日期取详情接口（详情不可用时取搜索行）",
        "source_url": detail_url,
        "canonical_url": detail_url,
        "source_file": docx_name,
        "source_sha256": files["docx"]["sha256"],
        "source_pdf": (files.get("pdf") or {}).get("file"),
        "source_pdf_sha256": (files.get("pdf") or {}).get("sha256"),
        "retrieved_at": now_iso(),
        "review_status": "pending_human_review",
        "extraction_method": "flk_official_docx_download+structure_split_v1",
        "quality_flags": [],
        "priority": target.get("priority"),
        "expected_id_match": (target.get("expected_id") == bbbs) if target.get("expected_id") else None,
        "other_versions_seen": result.get("other_versions_seen") or [],
    }
    for para in paras[:10]:
        import re
        m = re.search(r"(?:中华人民共和国主席令|主席令|国务院令|法释)[^，。；\n]{0,30}号", para)
        if m:
            document["document_number"] = m.group(0)
            break

    flags: list[str] = []
    if detail_failed:
        flags.append("detail_unavailable_metadata_from_search")
    if tree_only:
        flags.append(f"tree_only_articles:{len(tree_only)}")
    if docx_only:
        flags.append(f"docx_only_articles:{len(docx_only)}")
    nums = [a["article_num"] for a in articles if a["article_num"]]
    if len(nums) != len(set(nums)):
        flags.append("duplicate_article_num")
    if any(not a["content"].strip() for a in articles):
        flags.append("empty_content")
    if any(a.get("has_suffix") for a in articles):
        flags.append("has_x一_suffix_articles")
    document["quality_flags"] = flags

    article_rows = []
    for a in articles:
        article_rows.append({
            "document_id": document["document_id"],
            "version_id": document["version_id"],
            "article_id": f'{document["version_id"]}:{a["article_no"]}',
            "law_name": law_name,
            "law_short": target.get("law_short") or law_name,
            "article_no": a["article_no"],
            "article_num": a["article_num"],
            "content": a["content"],
            "chapter": a.get("chapter"),
            "effective_date": document["effective_date"],
            "source_url": detail_url,
            "source_locator": f"docx://{docx_name}#{a['article_no']}",
            "source_sha256": files["docx"]["sha256"],
            "review_status": "pending_human_review",
            "quality_flags": list(flags),
        })
    stats = {
        "bbbs": bbbs, "articles_docx": len(articles), "articles_tree": len(tree_titles),
        "tree_only": tree_only[:10], "docx_only": docx_only[:10], "issues": issues[:10],
    }
    return document, article_rows, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", required=True, help="collect_local.mjs 的 out-dir")
    ap.add_argument("--targets", required=True)
    args = ap.parse_args()
    out_dir = Path(args.raw_dir)
    src_dir = out_dir / "sources"
    spec = json.loads(Path(args.targets).read_text(encoding="utf-8"))
    targets = {t["law_name"]: t for t in spec["targets"]}

    manifest = {
        "format_version": 1,
        "batch_id": spec.get("batch_id"),
        "collected_at": now_iso(),
        "collector_version": "collect_local.mjs v1 (本机 Node fetch, 官方 docx 原文拆分)",
        "source_endpoints": [BASE + "/law-search/search/list", BASE + "/law-search/search/flfgDetails", BASE + "/law-search/download/pc"],
        "rate_limit": {"concurrency": 1, "interval_seconds": 1.5, "retries": 4},
        "documents": 0, "versions": 0, "articles": 0, "source_files": 0,
        "failures": [], "targets_status": [],
    }
    docs_path = out_dir / "documents.jsonl"
    arts_path = out_dir / "articles.jsonl"
    for raw_file in sorted((out_dir / "raw").glob("*.json")):
        raw = json.loads(raw_file.read_text(encoding="utf-8"))
        law = raw["target"]["law_name"]
        try:
            document, article_rows, stats = build_one(raw, src_dir)
        except Exception as exc:  # noqa: BLE001
            manifest["failures"].append({"law_name": law, "error": str(exc)[:200]})
            print(f"[FAIL] {law}: {exc}", flush=True)
            continue
        if document is None:
            manifest["failures"].append({"law_name": law, "error": stats.get("error", "unknown")})
            manifest["targets_status"].append({"law_name": law, "status": "failed"})
            print(f"[MISS] {law}: {stats.get('error')}", flush=True)
            continue
        with docs_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(document, ensure_ascii=False) + "\n")
        with arts_path.open("a", encoding="utf-8") as fh:
            for row in article_rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        manifest["documents"] += 1
        manifest["versions"] += 1
        manifest["articles"] += len(article_rows)
        manifest["source_files"] += len(raw["result"].get("files") or {})
        manifest["targets_status"].append({"law_name": law, "status": "collected", "stats": stats})
        tag = "RAW" if stats.get("no_articles") else "OK"
        print(f"[{tag}] {law}: 条文 {stats.get('articles_docx', 0)}(树 {stats.get('articles_tree', 0)})", flush=True)

    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: documents={manifest['documents']} articles={manifest['articles']} failures={len(manifest['failures'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
