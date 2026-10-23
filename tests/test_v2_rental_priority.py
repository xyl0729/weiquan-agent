"""A6 follow-up: conditional priority-rental recall and wishlist cleanup (offline)."""
from pathlib import Path

import pytest

from app.agent.grounding import (
    GroundingPacket, GroundingStatute, build_local_answer, general_basis_refs,
)
from app.retrieval.database import rebuild_database
from app.retrieval.expansion import infer_topic
from app.retrieval.schema import load_seed_bundle
from app.retrieval.search import search_statutes
from scripts.statute_worklist import load_wishlist, render, split_by_presence

ROOT = Path(__file__).resolve().parents[1]
REF = "民法典.第七百三十四条"
MESSAGE = "房东把房子租给别人，我享有同等条件优先承租权吗"


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("rental-priority") / "statutes.db"
    rebuild_database(load_seed_bundle(ROOT / "data/seed_statutes.yaml"), path)
    return path


@pytest.mark.parametrize("message", [
    MESSAGE,
    "房东另租他人，我有优先承租权吗",
    "房东要出租房子，我可以优先租赁吗",
    "房东另找租客，我能同等条件优先续租吗",
])
def test_priority_question_selects_734_without_holdover_keywords(message):
    assert infer_topic(message) == "general_rental"
    assert general_basis_refs("general_rental", message) == (
        "民法典.第五百零九条", REF,
    )


@pytest.mark.parametrize("message", [
    "房东突然涨租", "房东把房子租给别人", "房东让我优先交房租",
    "租房押金什么时候退", "房东同等条件出租房子",
])
def test_generic_rental_words_do_not_imply_priority_right(message):
    assert REF not in general_basis_refs("general_rental", message)


@pytest.mark.parametrize("topic", [
    "product_quality", "service_contract", "labor_termination", "property_neighbor",
])
def test_priority_words_cannot_add_734_outside_rental(topic):
    assert REF not in general_basis_refs(topic, "商品有优先承租权、优先租赁、同等条件优先续租吗")


def test_priority_basis_reaches_answer_without_formal_entitlement(database):
    refs = general_basis_refs("general_rental", MESSAGE)
    hits = search_statutes(database, MESSAGE, limit=len(refs), forced_refs=refs)
    assert [hit.statute.ref for hit in hits] == ["民法典.第五百零九条", REF]
    assert all(hit.forced for hit in hits)
    statutes = [GroundingStatute.from_statute(hit.statute, basis_scope="general") for hit in hits]
    assert "租赁期限届满，房屋承租人享有以同等条件优先承租的权利。" in statutes[-1].verified_text
    assert "出租人没有提出异议" in statutes[-1].verified_text
    packet = GroundingPacket(
        current_message=MESSAGE, turn_intent="new_fact", case_summary=MESSAGE,
        coverage_mode="unverified_guidance", topic_id="general_rental",
        topic_label="一般租赁纠纷", verified_statutes=statutes,
        allowed_actions=["保存租赁合同及双方沟通记录。"],
        evidence_targets=["租赁约定及履行记录"],
        limitations=["是否适用仍需结合约定、履行情况和证据核对。"],
    )
    answer = build_local_answer(packet)
    assert answer.used_statute_ids == ["民法典.第五百零九条", REF]
    assert packet.formal_findings == []
    assert all(item.basis_scope == "general" for item in statutes)
    assert "是否适用于本案仍需" in statutes[-1].applicability_notice
    output = answer.model_dump_json()
    for claim in ("一定有权续租", "房东必须续租", "房东不得涨租"):
        assert claim not in output


def test_priority_and_holdover_only_select_734_once():
    refs = general_basis_refs("general_rental", MESSAGE + "，合同到期后还住着")
    assert refs.count(REF) == 1


def test_complete_734_is_not_reported_as_missing_paragraph(database):
    entries = load_wishlist(ROOT / "data/statute_wishlist.yaml")
    pending, done = split_by_presence(entries, database)
    assert REF not in [item["ref"] for item in pending]
    assert REF + "第二款" not in [item["ref"] for item in pending]
    assert REF in [item["ref"] for item in done]
    document = render(pending, done)
    assert REF + "第二款" not in document
    assert f"- [x] `{REF}`" in document
