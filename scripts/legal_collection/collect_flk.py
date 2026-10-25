#!/usr/bin/env python3
"""国家法律法规数据库（flk.npc.gov.cn）公开法规采集器。

设计约定（对应 docs/zcode-statute-collection-handoff-2026-10-24.md 阶段 B）：
- 仅访问公开官方接口：搜索 /law-search/search/list、详情 /law-search/search/flfgDetails、
  官方 Word/PDF 下载 /law-search/download/pc（返回带签名的 OSS 直链）。
- 低并发（串行）、请求间隔默认 1.5 秒、每请求最多重试 3 次（2/4/8 秒退避）。
- 只写独立输出目录，不触碰线上应用数据卷与 data/statutes.db。
- 正文仅做可解释的排版拆分（编/章/节、条、款项），不改写任何文字。
- 输出候选数据约定 v1：manifest.json / documents.jsonl / articles.jsonl / sources/。

用法（在可直连 flk 的环境运行，如境内服务器）：
    python3 collect_flk.py --targets targets_2026-10-25-batch-01.json --out-dir batch-20261025

Python 3 标准库实现，无第三方依赖。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
BASE = "https://flk.npc.gov.cn"
SEARCH_URL = BASE + "/law-search/search/list"
DETAIL_URL = BASE + "/law-search/search/flfgDetails"
DOWNLOAD_URL = BASE + "/law-search/download/pc"

REQUEST_INTERVAL_SECONDS = 1.5
RETRY_DELAYS = (2, 4, 8)
REQUEST_TIMEOUT = 40

EM_TAG = re.compile(r"</?em[^>]*>")
CN_NUM = "零〇一二三四五六七八九十百千"
ARTICLE_RE = re.compile(
    r"^(第[" + CN_NUM + r"]+条)(之[" + CN_NUM[1:10] + r"])?(?!["
    + CN_NUM + r"])"
)
HEADING_RE = re.compile(r"^(第[" + CN_NUM + r"]+)(编|章|节)(?!["
                        + CN_NUM + r"])")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_json(url: str, payload: dict | None = None, referer: str = BASE + "/search") -> dict:
    body = None
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": referer,
    }
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json;charset=utf-8"
    last_err: Exception | None = None
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST" if body else "GET")
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - 记录后重试
            last_err = exc
    raise RuntimeError(f"请求失败 {url}: {last_err}")


def detect_format(data: bytes) -> str:
    """识别下载内容的真实格式。"""
    if data[:2] == b"PK" and data.endswith(b"\x00\x00"):
        return "docx"
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "doc"  # 旧版 Word 二进制（OLE2），stdlib 无法可靠拆分
    return "unknown"


def http_download(url: str, dest: Path, referer: str = BASE + "/detail") -> None:
    headers = {"User-Agent": UA, "Referer": referer}
    last_err: Exception | None = None
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
            if dest.stat().st_size == 0:
                raise RuntimeError("下载内容为空")
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if dest.exists():
                dest.unlink()
    raise RuntimeError(f"下载失败 {url}: {last_err}")


def search_law(title: str, pages: int = 3, page_size: int = 20) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, pages + 1):
        payload = {
            "searchRange": 1,
            "sxrq": [],
            "gbrq": [],
            "searchType": 2,
            "sxx": [],
            "gbrqYear": [],
            "flfgCodeId": [],
            "zdjgCodeId": [],
            "searchContent": title,
            "orderByParam": {"order": "-1", "sort": ""},
            "pageNum": page,
            "pageSize": page_size,
        }
        resp = http_json(SEARCH_URL, payload)
        if resp.get("code") != 200:
            raise RuntimeError(f"搜索接口异常: {str(resp)[:200]}")
        batch = resp.get("rows") or []
        rows.extend(batch)
        total = int(resp.get("total") or 0)
        if page * page_size >= total or not batch:
            break
        time.sleep(REQUEST_INTERVAL_SECONDS)
    return rows


def strip_highlight(title: str) -> str:
    return EM_TAG.sub("", title or "").strip()


def pick_current(rows: list[dict], names: list[str]) -> tuple[dict | None, list[dict]]:
    """选出现行有效版本：标题与任一名称精确匹配 + sxx==3（有效），施行日期最新。"""
    name_set = set(names)
    exact = [r for r in rows if strip_highlight(r.get("title", "")) in name_set]
    effective = [r for r in exact if str(r.get("sxx")) == "3"]
    pool = effective or exact
    if not pool:
        return None, exact
    pool_sorted = sorted(pool, key=lambda r: r.get("sxrq") or "", reverse=True)
    return pool_sorted[0], exact


def fetch_detail(bbbs: str) -> dict:
    resp = http_json(DETAIL_URL + "?" + urllib.parse.urlencode({"id": bbbs, "bbbs": bbbs}),
                     referer=BASE + "/detail")
    if resp.get("code") != 200:
        raise RuntimeError(f"详情接口异常: {str(resp)[:200]}")
    return resp.get("data") or {}


def fetch_download(bbbs: str, fmt: str) -> str:
    resp = http_json(
        DOWNLOAD_URL + "?" + urllib.parse.urlencode({"format": fmt, "bbbs": bbbs, "fileId": ""}),
        referer=BASE + "/detail",
    )
    if resp.get("code") != 200:
        raise RuntimeError(f"下载接口异常({fmt}): {str(resp)[:200]}")
    data = resp.get("data") or {}
    url = data.get("url") or data.get("urlIn") or ""
    if not url:
        raise RuntimeError(f"下载接口未返回地址({fmt})")
    return url


def docx_paragraphs(path: Path) -> list[str]:
    """从官方 docx 提取段落文本（仅做排版级整理）。"""
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    paras: list[str] = []
    for pm in re.finditer(r"<w:p[ >].*?</w:p>", xml, re.S):
        # 只匹配真正的 <w:t> 文本节点（<w:t> 或 <w:t attr>），
        # 不能用 <w:t[^>]*>，否则会误匹配 <w:tab/>、<w:tabs> 等元素
        texts = re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", pm.group(0), re.S)
        text = "".join(texts)
        text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        text = re.sub(r"[\u00a0]+", "　", text).strip()
        if text:
            paras.append(text)
    return paras


def cn_to_int(num: str) -> int | None:
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000}
    s = num.strip()
    if not s or any(ch not in digits and ch not in units for ch in s):
        return None
    total, section, value = 0, 0, 0
    for ch in s:
        if ch in digits:
            value = digits[ch]
        elif ch in units:
            unit = units[ch]
            if value == 0:
                value = 1
            if unit == 10:
                section += value * 10
            else:
                section += value * unit
                total += section
                section = 0
            value = 0
    total += section + value
    return total if total > 0 else None


def split_articles(paras: list[str]) -> tuple[list[dict], list[str]]:
    """把段落拆分为条（含款/项），并按阅读顺序挂接编/章/节标题。"""
    issues: list[str] = []
    articles: list[dict] = []
    current: dict | None = None
    part = section = node = ""  # 编 / 章 / 节
    for para in paras:
        hm = HEADING_RE.match(para)
        if hm:
            kind = hm.group(2)
            if kind == "编":
                part, section, node = para, "", ""
            elif kind == "章":
                section, node = para, ""
            else:
                node = para
            continue
        am = ARTICLE_RE.match(para)
        if am:
            if current is not None:
                current["content"] = "\n\n".join(current.pop("_lines")).strip()
                articles.append(current)
            suffix = am.group(2) or ""
            article_no = am.group(1) + suffix
            num = cn_to_int(am.group(1)[1:-1])
            if num is None:
                issues.append(f"条号无法解析: {para[:30]}")
                num = 0
            labels = [x for x in (part, section, node) if x]
            current = {
                "article_no": article_no,
                "article_num": num,
                "has_suffix": bool(suffix),
                "chapter": " / ".join(labels) if labels else None,
                "_lines": [para],
            }
            continue
        if current is not None:
            current["_lines"].append(para)
    if current is not None:
        current["content"] = "\n\n".join(current.pop("_lines")).strip()
        articles.append(current)
    # 目录页可能重复列出条号：同名条号只保留正文最长的一条，并记录
    by_no: dict[str, list[dict]] = {}
    for art in articles:
        by_no.setdefault(art["article_no"], []).append(art)
    deduped: list[dict] = []
    toc_resolved = 0
    seen: set[str] = set()
    for art in articles:
        if art["article_no"] in seen:
            continue
        group = by_no[art["article_no"]]
        if len(group) > 1:
            best = max(group, key=lambda a: len(a["content"]))
            toc_resolved += len(group) - 1
            if len(best["content"]) == len(min(group, key=lambda a: len(a["content"]))["content"]):
                issues.append(f"同号条文内容长度相同: {art['article_no']}")
        else:
            best = art
        seen.add(art["article_no"])
        deduped.append(best)
    if toc_resolved:
        issues.append(f"目录页重复条号已去重: {toc_resolved} 处")
    return deduped, issues


def tree_article_titles(content_tree: dict) -> list[str]:
    """官方内容树里的条号列表（按阅读顺序），用于与 docx 拆分结果交叉校验。

    只匹配“第X条（之X）”形态，避免“第四节 民事法律行为的附条件和附期限”
    这类含“条”字的节标题被误判为条文。
    """
    titles: list[str] = []
    pattern = re.compile(r"^第[" + CN_NUM + r"]+条(之[" + CN_NUM[1:10] + r"])?$")

    def walk(node: dict) -> None:
        for child in node.get("children") or []:
            t = (child.get("title") or "").strip()
            if pattern.match(t):
                titles.append(t)
            walk(child)

    walk(content_tree)
    return titles


def collect_one(target: dict, out_dir: Path, src_dir: Path) -> tuple[dict | None, dict]:
    law_name = target["law_name"]
    names = [law_name] + list(target.get("alt_names") or [])
    all_rows: list[dict] = []
    search_meta: dict = {}
    chosen: dict | None = None
    for name in names:
        rows = search_law(name)
        search_meta[name] = len(rows)
        all_rows.extend(rows)
        time.sleep(REQUEST_INTERVAL_SECONDS)
        chosen, _exact = pick_current(rows, names)
        if chosen is not None:
            break
    if chosen is None:
        return None, {"error": "搜索无精确标题匹配", "rows_seen": search_meta}

    bbbs = str(chosen.get("bbbs") or "")
    title = strip_highlight(chosen.get("title", ""))
    detail_failed: str | None = None
    try:
        detail = fetch_detail(bbbs)
    except RuntimeError as exc:
        # 个别文档详情接口持续超时：降级为搜索行元数据 + 直接下载官方文件
        detail_failed = str(exc)[:160]
        detail = {}
    time.sleep(REQUEST_INTERVAL_SECONDS)

    document_id = "flkdoc-" + hashlib.sha256(law_name.encode("utf-8")).hexdigest()[:12]
    # 用完整 bbbs（flk 各文档 id 有长公共前缀，截断会碰撞）
    version_id = "flkv-" + bbbs

    source_files: dict[str, dict] = {}
    formats: dict[str, str] = {}
    legacy_doc = False
    for fmt in ("docx", "pdf"):
        try:
            url = fetch_download(bbbs, fmt)
        except RuntimeError as exc:
            search_meta["download_error_" + fmt] = str(exc)
            continue
        # 官方接口可能对老文档返回 OLE2 .doc；按真实格式落盘
        real_ext = {"docx": ".docx", "pdf": ".pdf", "doc": ".doc", "unknown": ".bin"}
        fname = f"{law_name}_{bbbs}{real_ext[fmt]}"
        dest = src_dir / fname
        http_download(url, dest)
        kind = detect_format(dest.read_bytes())
        if kind == "unknown":
            dest.unlink()
            search_meta["invalid_download_" + fmt] = "unrecognized content"
            continue
        if kind != fmt:
            if fmt == "docx" and kind == "doc":
                legacy_doc = True
            if dest.suffix != "." + kind:
                new_name = dest.with_name(dest.stem + "." + kind)
                dest.rename(new_name)
                dest = new_name
        formats[fmt] = dest.name
        source_files[fmt] = {
            "file": dest.name,
            "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
            "size": dest.stat().st_size,
            "origin_url": url.split("?")[0],
            "detected_format": kind,
        }
        time.sleep(REQUEST_INTERVAL_SECONDS)

    (src_dir / f"detail-{bbbs}.json").write_text(
        json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8")

    docx_file = next((v for k, v in formats.items()
                      if source_files[k]["detected_format"] == "docx"), None)
    if docx_file is None:
        # 无法用 stdlib 可靠拆分（旧版 .doc / 仅 PDF）：按交接要求保留原始材料，
        # 记录文档元数据并标记待人工处理，不强行拆分正文。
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
            "source_url": BASE + "/detail?" + urllib.parse.urlencode(
                {"title": strip_highlight(chosen.get("title", "")), "id": bbbs}),
            "canonical_url": BASE + "/detail?" + urllib.parse.urlencode(
                {"title": strip_highlight(chosen.get("title", "")), "id": bbbs}),
            "source_file": formats.get("docx") or formats.get("pdf"),
            "source_sha256": (source_files.get("docx") or source_files.get("pdf") or {}).get("sha256"),
            "source_pdf": source_files.get("pdf", {}).get("file"),
            "source_pdf_sha256": source_files.get("pdf", {}).get("sha256"),
            "retrieved_at": now_iso(),
            "review_status": "pending_human_review",
            "extraction_method": "raw_file_only_no_text_split",
            "quality_flags": ["legacy_doc_format_no_text_split"],
            "priority": target.get("priority"),
            "expected_id_match": None,
            "other_versions_seen": [],
        }
        stats = {
            "bbbs": bbbs, "title": strip_highlight(chosen.get("title", "")),
            "issuer": document["issuer"], "gbrq": document["publication_date"],
            "sxrq": document["effective_date"], "sxx": detail.get("sxx"),
            "document_number": None, "articles_docx": 0, "articles_tree": 0,
            "tree_only": [], "docx_only": [], "issues": ["官方文件为旧版 .doc，未拆分正文"],
            "files": source_files, "search_rows_seen": search_meta,
        }
        return document, {"stats": stats, "articles": [], "no_articles": True}

    paras = docx_paragraphs(src_dir / formats["docx"])
    articles, issues = split_articles(paras)
    tree_titles = tree_article_titles(detail.get("content") or {})
    docx_nos = [a["article_no"] for a in articles]
    if tree_titles:
        tree_only = [t for t in tree_titles if t not in docx_nos]
        docx_only = [t for t in docx_nos if t not in tree_titles]
    else:
        # 部分文档类型（如行政法规）详情接口不提供内容树，跳过交叉校验
        tree_only = []
        docx_only = []

    detail_url = BASE + "/detail?" + urllib.parse.urlencode({"title": title, "id": bbbs})
    row_meta = {
        "issuer": chosen.get("zdjgName"),
        "publication_date": chosen.get("gbrq"),
        "effective_date": chosen.get("sxrq"),
        "sxx": chosen.get("sxx"),
    }
    document = {
        "document_id": "flkdoc-" + hashlib.sha256(law_name.encode("utf-8")).hexdigest()[:12],
        "version_id": "flkv-" + bbbs[:16],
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
        "source_file": formats.get("docx"),
        "source_sha256": source_files.get("docx", {}).get("sha256"),
        "source_pdf": source_files.get("pdf", {}).get("file"),
        "source_pdf_sha256": source_files.get("pdf", {}).get("sha256"),
        "retrieved_at": now_iso(),
        "review_status": "pending_human_review",
        "extraction_method": "flk_official_docx_download+structure_split_v1",
        "quality_flags": [],
        "priority": target.get("priority"),
        "expected_id_match": (target.get("expected_id") == bbbs) if target.get("expected_id") else None,
        "other_versions_seen": [
            {"bbbs": r.get("bbbs"), "title": strip_highlight(r.get("title", "")),
             "gbrq": r.get("gbrq"), "sxrq": r.get("sxrq"), "sxx": r.get("sxx")}
            for r in all_rows
            if str(r.get("bbbs")) != bbbs and strip_highlight(r.get("title", "")) == law_name
        ][:20],
    }
    for para in paras[:10]:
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
            "document_id": document_id,
            "version_id": version_id,
            "article_id": f"{version_id}:{a['article_no']}",
            "law_name": law_name,
            "law_short": target.get("law_short") or law_name,
            "article_no": a["article_no"],
            "article_num": a["article_num"],
            "content": a["content"],
            "chapter": a.get("chapter"),
            "effective_date": document["effective_date"],
            "source_url": detail_url,
            "source_locator": f"docx://{formats.get('docx')}#{a['article_no']}",
            "source_sha256": source_files.get("docx", {}).get("sha256"),
            "review_status": "pending_human_review",
            "quality_flags": list(flags),
        })

    stats = {
        "bbbs": bbbs,
        "title": title,
        "issuer": document["issuer"],
        "gbrq": document["publication_date"],
        "sxrq": document["effective_date"],
        "sxx": detail.get("sxx"),
        "document_number": document["document_number"],
        "articles_docx": len(articles),
        "articles_tree": len(tree_titles),
        "tree_only": tree_only[:10],
        "docx_only": docx_only[:10],
        "issues": issues[:10],
        "files": source_files,
        "search_rows_seen": search_meta,
    }
    return document, {"stats": stats, "articles": article_rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--targets", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--only", default="", help="只采集 law_name 包含该子串的目标（调试用）")
    args = ap.parse_args()

    spec = json.loads(Path(args.targets).read_text(encoding="utf-8"))
    targets = spec["targets"]
    out_dir = Path(args.out_dir)
    src_dir = out_dir / "sources"
    src_dir.mkdir(parents=True, exist_ok=True)
    if args.only:
        targets = [t for t in targets if args.only in t["law_name"]]

    manifest = {
        "format_version": 1,
        "batch_id": spec.get("batch_id"),
        "collected_at": now_iso(),
        "collector_version": "collect_flk.py v1 (flk.npc.gov.cn 公开接口, 官方 docx 原文拆分)",
        "source_endpoints": [SEARCH_URL, DETAIL_URL, DOWNLOAD_URL],
        "rate_limit": {"concurrency": 1, "interval_seconds": REQUEST_INTERVAL_SECONDS,
                       "retries": 3, "retry_backoff_seconds": list(RETRY_DELAYS)},
        "documents": 0,
        "versions": 0,
        "articles": 0,
        "source_files": 0,
        "failures": [],
        "targets_status": [],
    }
    documents_path = out_dir / "documents.jsonl"
    articles_path = out_dir / "articles.jsonl"

    for target in targets:
        label = target["law_name"]
        try:
            document, extra = collect_one(target, out_dir, src_dir)
        except Exception as exc:  # noqa: BLE001 - 单目标失败不中断整批
            manifest["failures"].append({"law_name": label, "error": str(exc)[:300]})
            manifest["targets_status"].append({"law_name": label, "status": "failed"})
            print(f"[FAIL] {label}: {exc}", flush=True)
            time.sleep(REQUEST_INTERVAL_SECONDS)
            continue
        if document is None:
            manifest["failures"].append({"law_name": label, "error": extra.get("error", "unknown")})
            manifest["targets_status"].append(
                {"law_name": label, "status": "failed", "detail": extra.get("rows_seen")})
            print(f"[MISS] {label}: {extra.get('error')}", flush=True)
            time.sleep(REQUEST_INTERVAL_SECONDS)
            continue
        with documents_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(document, ensure_ascii=False) + "\n")
        with articles_path.open("a", encoding="utf-8") as fh:
            for row in extra["articles"]:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        manifest["documents"] += 1
        manifest["versions"] += 1
        manifest["articles"] += len(extra["articles"])
        manifest["source_files"] += len(extra["stats"]["files"])
        manifest["targets_status"].append(
            {"law_name": label, "status": "collected", "stats": extra["stats"]})
        s = extra["stats"]
        tag = "RAW" if extra.get("no_articles") else "OK"
        print(f"[{tag}] {label}: bbbs={s['bbbs']} 条文 {s['articles_docx']}(树 {s['articles_tree']}) "
              f"sxrq={s['sxrq']} 文号={s['document_number']}", flush=True)
        time.sleep(REQUEST_INTERVAL_SECONDS)

    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done: documents={manifest['documents']} articles={manifest['articles']} "
          f"failures={len(manifest['failures'])}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
