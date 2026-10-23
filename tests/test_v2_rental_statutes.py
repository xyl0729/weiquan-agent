"""A6: verified rental texts, fact-specific recall, and unchanged deposit rulings.

Official NPC Word text rechecked 2026-09-29; source and SHA-256 are recorded
in docs/v2-a6-report.md. Tests are offline and never load application settings.
"""
from datetime import date
from pathlib import Path

import pytest
import yaml

from app.agent.grounding import (
    GENERAL_BASIS_REF_SET,
    GroundingPacket,
    GroundingStatute,
    build_local_answer,
    general_basis_refs,
)
from app.playbooks.evaluator import evaluate_playbook
from app.playbooks.schema import Playbook
from app.retrieval.database import rebuild_database
from app.retrieval.expansion import infer_topic
from app.retrieval.schema import load_seed_bundle
from app.retrieval.search import search_statutes


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://flk.npc.gov.cn/detail?id=ff808081729d1efe01729d50b5c500bf"
RENTAL_TEXTS = {
    "民法典.第七百零三条": (
        "第七百零三条　租赁合同是出租人将租赁物交付承租人使用、收益，"
        "承租人支付租金的合同。"
    ),
    "民法典.第七百二十一条": (
        "第七百二十一条　承租人应当按照约定的期限支付租金。对支付租金的期限"
        "没有约定或者约定不明确，依据本法第五百一十条的规定仍不能确定，"
        "租赁期限不满一年的，应当在租赁期限届满时支付；租赁期限一年以上的，"
        "应当在每届满一年时支付，剩余期限不满一年的，应当在租赁期限届满时支付。"
    ),
    "民法典.第七百三十四条": (
        "第七百三十四条　租赁期限届满，承租人继续使用租赁物，出租人没有提出"
        "异议的，原租赁合同继续有效，但是租赁期限为不定期。\n"
        "租赁期限届满，房屋承租人享有以同等条件优先承租的权利。"
    ),
}
GENERAL_REF = "民法典.第五百零九条"
RENTAL_CASES = [
    ("没签合同但一直给房东交钱，房东说我不是租客", "民法典.第七百零三条"),
    ("二房东转租给我，房东不承认我租了这间房", "民法典.第七百零三条"),
    ("房东要我提前交租，合同约定的交租时间还没到", "民法典.第七百二十一条"),
    ("租房没说什么时候交，房东催我交租", "民法典.第七百二十一条"),
    ("房东知道合同到期后还住着，此前没提异议，现在要收房", "民法典.第七百三十四条"),
    ("租期届满房东还要出租，我想以同等条件续租但房东不让续租", "民法典.第七百三十四条"),
]


@pytest.fixture(scope="module")
def seed_bundle():
    return load_seed_bundle(ROOT / "data" / "seed_statutes.yaml")


@pytest.fixture(scope="module")
def rental_database(tmp_path_factory, seed_bundle):
    path = tmp_path_factory.mktemp("a6-rental") / "statutes.db"
    rebuild_database(seed_bundle, path)
    return path


@pytest.mark.parametrize("ref,number", [
    ("民法典.第七百零三条", 703),
    ("民法典.第七百二十一条", 721),
    ("民法典.第七百三十四条", 734),
])
def test_seed_preserves_complete_official_rental_article(seed_bundle, ref, number):
    matches = [statute for statute in seed_bundle.statutes if statute.ref == ref]
    assert len(matches) == 1
    statute = matches[0]
    assert seed_bundle.placeholder_data is False
    assert statute.content == RENTAL_TEXTS[ref]
    assert statute.law_name == "中华人民共和国民法典"
    assert statute.article_num == number
    assert statute.chapter == "第十四章　租赁合同"
    assert statute.effective_date == date(2021, 1, 1)
    assert str(statute.source_url) == SOURCE


@pytest.mark.parametrize("message,expected_ref", RENTAL_CASES)
def test_rental_facts_reach_verified_general_basis_and_local_answer(
    rental_database, message, expected_ref,
):
    # Losing a trigger, whitelist entry, seed paragraph, or forced recall breaks
    # the actual topic -> selection -> SQLite -> grounding -> answer chain.
    topic = infer_topic(message)
    assert topic == "general_rental"
    refs = general_basis_refs(topic, message)
    assert refs == (GENERAL_REF, expected_ref)
    assert set(refs) <= GENERAL_BASIS_REF_SET
    hits = search_statutes(rental_database, message, limit=len(refs), forced_refs=refs)
    assert [hit.statute.ref for hit in hits] == [GENERAL_REF, expected_ref]
    assert all(hit.forced for hit in hits)
    assert hits[1].statute.content == RENTAL_TEXTS[expected_ref]

    statutes = [GroundingStatute.from_statute(hit.statute, basis_scope="general") for hit in hits]
    packet = GroundingPacket(
        current_message=message,
        turn_intent="new_fact",
        case_summary=message,
        coverage_mode="unverified_guidance",
        topic_id=topic,
        topic_label="一般租赁纠纷",
        allowed_actions=["保存合同、支付凭证和双方沟通记录。"],
        evidence_targets=["租赁约定及履行记录"],
        verified_statutes=statutes,
        limitations=["是否适用仍需结合约定、履行情况和证据核对。"],
    )
    answer = build_local_answer(packet)
    assert answer.used_statute_ids == [GENERAL_REF, expected_ref]
    assert packet.formal_findings == []
    assert all(statute.basis_scope == "general" for statute in statutes)
    assert all("是否适用于本案仍需" in statute.applicability_notice for statute in statutes)


def test_priority_rental_right_is_searchable_in_full_text_index(rental_database):
    hits = search_statutes(rental_database, "房屋承租人同等条件优先承租", limit=5)
    assert hits[0].statute.ref == "民法典.第七百三十四条"
    assert hits[0].statute.content == RENTAL_TEXTS["民法典.第七百三十四条"]
    assert hits[0].forced is False


@pytest.mark.parametrize("message,existing_refs", [
    ("房东突然涨租", (GENERAL_REF,)),
    ("房东扣押金说墙面有划痕", (GENERAL_REF,)),
    ("房东一直不给修漏水", (GENERAL_REF, "民法典.第七百一十三条")),
    ("租房甲醛超标住进去头痛咳嗽", (GENERAL_REF, "民法典.第七百三十一条")),
    ("房子被水淹了不能住，还要交租吗", (GENERAL_REF, "民法典.第七百三十一条", "民法典.第七百二十九条")),
])
def test_other_rental_disputes_do_not_gain_unrelated_articles(message, existing_refs):
    assert infer_topic(message) == "general_rental"
    assert general_basis_refs("general_rental", message) == existing_refs


@pytest.mark.parametrize("topic,message", [
    ("service_contract", "培训机构没签合同，课程合同到期了"),
    ("labor_termination", "单位没签合同，现在合同到期不续签"),
    ("property_neighbor", "楼上漏水影响房东的房子"),
])
def test_non_rental_topics_do_not_receive_rental_articles(topic, message):
    assert not (set(general_basis_refs(topic, message)) & RENTAL_TEXTS.keys())


def test_combined_rental_issues_are_deduplicated_and_all_forced(rental_database):
    message = "租房没签合同，只是口头约定，房东要提前交租，合同到期后还住着"
    refs = general_basis_refs("general_rental", message)
    expected = [GENERAL_REF, "民法典.第七百零三条", "民法典.第七百二十一条", "民法典.第七百三十四条"]
    assert list(refs) == expected
    hits = search_statutes(rental_database, message, limit=len(refs), forced_refs=refs)
    assert [hit.statute.ref for hit in hits] == expected
    assert all(hit.forced for hit in hits)


@pytest.mark.parametrize("reason,receipt,verdict,rule,status", [
    ("normal_wear", False, "normal_wear_not_compensable", "normal_wear", "ready"),
    ("no_reason", False, "deduction_lacks_stated_basis", "no_reason_outside_contract", "ready"),
    ("real_damage", True, "documented_damage_may_support_deduction", "documented_real_damage", "ready"),
    ("unpaid_bill", False, "need_more_facts", "default_conservative", "need_more_facts"),
    ("early_exit", False, "need_more_facts", "default_conservative", "need_more_facts"),
    ("minor_scuff", False, "need_more_facts", "default_conservative", "need_more_facts"),
])
def test_deposit_verdicts_and_rule_basis_stay_scoped(reason, receipt, verdict, rule, status):
    playbook = Playbook.model_validate(yaml.safe_load(
        (ROOT / "app" / "playbooks" / "deposit_deduction.yaml").read_text(encoding="utf-8")
    ))
    result = evaluate_playbook(playbook, {
        "deposit_amount": 2000,
        "withheld_amount": 500,
        "landlord_reason": reason,
        "contract_has_deduction_term": False,
        "landlord_has_receipt": receipt,
    })
    assert (result.verdict, result.selected_rule_id, result.status) == (verdict, rule, status)
    assert not (set(playbook.legal_refs_for_rule(result.selected_rule_id)) & RENTAL_TEXTS.keys())
