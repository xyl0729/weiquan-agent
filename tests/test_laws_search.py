"""Focused unit & behavioral tests for FTS5 law search, effective-date gating, and facet caching."""
from __future__ import annotations

from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3

import pytest

from app.retrieval.database import rebuild_database
from app.retrieval.machine_release import install_machine_bundle
from app.retrieval.schema import SeedBundle, StatuteSeed
from app.tools import laws as laws_module
from app.tools.laws import browse_laws


ROOT = Path(__file__).resolve().parents[1]
CORE_DB = ROOT / "data" / "statutes.db"
BUNDLE_DIR = ROOT / "data" / "legal_library" / "2026-10-25"


@pytest.fixture(scope="module")
def expanded_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("laws-search") / "expanded.db"
    install_machine_bundle(BUNDLE_DIR, target, as_of=date(2026, 10, 25))
    return target


@pytest.mark.parametrize(
    ("query", "expected_law_markers"),
    [
        ("公司不发工资", ("劳动法", "劳动合同法")),
        ("公司拖欠两个月工资怎么办", ("劳动法", "劳动合同法")),
        ("加班费不给", ("劳动法", "劳动合同法")),
        ("房东不退押金", ("住房租赁条例", "民法典")),
        ("健身房跑路退卡", ("消费者权益保护法", "预付式消费")),
    ],
)
def test_colloquial_queries_lead_with_expected_laws_on_core_and_expanded(
    expanded_db: Path,
    query: str,
    expected_law_markers: tuple[str, ...],
) -> None:
    for corpus in (CORE_DB, expanded_db):
        result = browse_laws(corpus, query=query, law=None, offset=0, limit=5)
        assert result["total"] > 0, (corpus.name, query)
        assert result["items"], (corpus.name, query)
        top_law = result["items"][0]["law_name"]
        assert any(marker in top_law for marker in expected_law_markers), (
            corpus.name,
            query,
            [item["ref"] for item in result["items"][:3]],
        )


def test_browse_laws_enforces_effective_date_not_in_future(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "effective.db"
    bundle = SeedBundle(
        statutes=[
            StatuteSeed(
                law_name="中华人民共和国劳动法",
                law_short="劳动法",
                article_no="第五十条",
                article_num=50,
                content="第五十条 工资应当以货币形式按月支付给劳动者本人。不得克扣或者无故拖欠劳动者的工资。",
                effective_date="1995-01-01",
                source_url="https://flk.npc.gov.cn/detail?id=labor50",
            ),
            StatuteSeed(
                law_name="未来生效测试法",
                law_short="未来法",
                article_no="第一条",
                article_num=1,
                content="第一条 未来生效的工资拖欠条款不应在生效前展示。",
                effective_date="2099-01-01",
                source_url="https://flk.npc.gov.cn/detail?id=future1",
            ),
        ]
    )
    rebuild_database(bundle, db_path)

    as_of = date(2026, 11, 24)
    all_rows = browse_laws(db_path, query="", law=None, offset=0, limit=10, today=as_of)
    assert all_rows["total"] == 1
    assert all_rows["total_statutes"] == 1
    assert [law["law_short"] for law in all_rows["laws"]] == ["劳动法"]
    assert [item["ref"] for item in all_rows["items"]] == ["劳动法.第五十条"]

    literal_hits = browse_laws(db_path, query="未来生效", law=None, offset=0, limit=10, today=as_of)
    assert literal_hits["total"] == 0

    fts_hits = browse_laws(db_path, query="公司拖欠两个月工资怎么办", law=None, offset=0, limit=10, today=as_of)
    assert [item["ref"] for item in fts_hits["items"]] == ["劳动法.第五十条"]


def test_browse_laws_caches_facets_across_repeated_requests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "cached.db"
    rebuild_database(
        SeedBundle(
            statutes=[
                StatuteSeed(
                    law_name="中华人民共和国民法典",
                    law_short="民法典",
                    article_no="第五百七十七条",
                    article_num=577,
                    content="第五百七十七条 当事人一方不履行合同义务的，应当承担违约责任。",
                    effective_date="2021-01-01",
                    source_url="https://flk.npc.gov.cn/detail?id=civil577",
                )
            ]
        ),
        db_path,
    )
    with laws_module._FACET_CACHE_LOCK:
        laws_module._FACET_CACHE.clear()

    group_by_calls = 0
    real_connect = sqlite3.connect

    class CountingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            nonlocal group_by_calls
            if "GROUP BY" in str(sql).upper():
                group_by_calls += 1
            return super().execute(sql, *args, **kwargs)

    def tracked_connect(*args, **kwargs):
        kwargs["factory"] = CountingConnection
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(laws_module.sqlite3, "connect", tracked_connect)

    first = browse_laws(db_path, query="", law=None, offset=0, limit=10)
    second = browse_laws(db_path, query="合同", law=None, offset=0, limit=10)
    assert first["laws"] == second["laws"]
    assert group_by_calls == 1


def test_browse_laws_falls_back_gracefully_without_fts5_table(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "no-fts.db"
    rebuild_database(
        SeedBundle(
            statutes=[
                StatuteSeed(
                    law_name="中华人民共和国民法典",
                    law_short="民法典",
                    article_no="第五百零九条",
                    article_num=509,
                    content="第五百零九条 当事人应当按照约定全面履行自己的义务。",
                    effective_date="2021-01-01",
                    source_url="https://flk.npc.gov.cn/detail?id=civil509",
                )
            ]
        ),
        db_path,
    )
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("DROP TABLE statutes_fts")

    result = browse_laws(db_path, query="全面履行", law=None, offset=0, limit=10)
    assert result["total"] == 1
    assert result["items"][0]["ref"] == "民法典.第五百零九条"


@pytest.mark.parametrize("nonsense", ["不存在的原文词语", "' OR 1=1 --", "_"])
def test_expanded_corpus_rejects_nonsense_and_injection_queries(
    expanded_db: Path,
    nonsense: str,
) -> None:
    result = browse_laws(expanded_db, query=nonsense, law=None, offset=0, limit=10)
    assert result["total"] == 0
    assert result["items"] == []
