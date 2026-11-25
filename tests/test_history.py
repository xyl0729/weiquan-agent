from __future__ import annotations

from copy import deepcopy
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest

from app.agent.errors import DataIntegrityError
from app.api.schemas import ConsultResponse
from app.attachments.models import ExtractionBlock, ExtractionResult
from app.attachments.store import AttachmentStore
from app.db.contracts import LOCAL_DEVELOPMENT_OWNER_ID
from app.db.session import SessionStore
from app.history.service import SessionHistoryService, history_title
from app.playbooks.registry import PlaybookRegistry
from tests.test_pipeline import make_pipeline, run


PROJECT_ROOT = Path(__file__).resolve().parent.parent
LEGACY_REPEAT_REPLY = "本轮未记录到新的方案变化，前一份方案仍然有效。"


def _public_response(
    session_id: str,
    turn_id: str,
) -> dict[str, object]:
    return {
        "session_id": session_id,
        "turn_id": turn_id,
        "audit_id": str(uuid4()),
        "followup_round": 1,
        "can_ask_more": True,
        "status": "need_more_facts",
        "verdict": None,
        "plan": None,
        "questions": ["请补充合同约定"],
        "limitations": [],
        "citations": [],
        "usage": {
            "provider": "fake",
            "model": "fake-extractor-v1",
            "request_id": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": None,
        },
    }


def _registry() -> PlaybookRegistry:
    return PlaybookRegistry.from_directory(
        PROJECT_ROOT / "app" / "playbooks"
    )


def _confirmed_attachment(
    store: AttachmentStore,
    *,
    name: str,
    text: str,
    warnings: tuple[str, ...] = (),
):
    processing = store.create_processing(
        original_name=name,
        media_type="application/pdf",
        size_bytes=1024,
        sha256="a" * 64,
    )
    store.save_extraction(
        processing.id,
        ExtractionResult(
            media_type="application/pdf",
            page_count=1,
            extraction_method="direct_text",
            blocks=(
                ExtractionBlock(
                    page_number=1,
                    block_index=0,
                    text=text,
                    confidence=0.82,
                ),
            ),
            warnings=warnings,
        ),
    )
    return store.confirm(processing.id, text)


def _bind_attachments(
    store: AttachmentStore,
    *,
    session_id: str,
    turn_id: str,
    attachment_ids: list[str],
) -> None:
    reservation_id = store.reserve(attachment_ids)
    store.bind_reserved(
        reservation_id,
        session_id=session_id,
        turn_id=turn_id,
        expected_ids=attachment_ids,
    )


def _history_with_bound_attachment(
    path: Path,
    *,
    confirmed_text: str = "OCR-SENSITIVE-正文",
) -> tuple[SessionStore, str, str, str]:
    store = SessionStore(path)
    store.initialize()
    attachments = AttachmentStore(store)
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="deposit_deduction",
        status="need_more_facts",
    )
    turn_id = str(uuid4())
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="请核对我上传的材料",
        facts={},
        rule_matches=[],
        response=_public_response(session.id, turn_id),
    )
    attachment = _confirmed_attachment(
        attachments,
        name="凭证.pdf",
        text=confirmed_text,
    )
    _bind_attachments(
        attachments,
        session_id=session.id,
        turn_id=turn_id,
        attachment_ids=[attachment.id],
    )
    return store, session.id, turn_id, attachment.id


def _plan_response(
    session_id: str,
    turn_id: str,
    *,
    summary: str,
    citations: list[dict[str, object]] | None = None,
    rendered_text: str | None = "旧版完整渲染文本",
) -> dict[str, object]:
    return {
        "session_id": session_id,
        "turn_id": turn_id,
        "audit_id": str(uuid4()),
        "followup_round": 0,
        "can_ask_more": False,
        "status": "ready",
        "verdict": {
            "code": "quality_remedies_available",
            "label": "质量不符合要求时可核对退换修等救济",
            "status": "ready",
            "rule_ids": ["quality_problem"],
            "key_point": "应按质量问题救济路径处理。",
        },
        "plan": {
            "summary": summary,
            "evidence_now": ["商品页面和订单记录"],
            "actions": ["保存商家拒绝处理的完整记录"],
            "communication_text": "请商家书面说明拒绝处理的理由。",
            "limitations": ["仍需结合商品和证据判断。"],
            "time_limit": None,
            "jurisdiction": {
                "code": "CN",
                "name": "中国大陆",
                "status": "supported",
                "small_claim_threshold_yuan": None,
                "notices": [],
            },
            "rendered_text": rendered_text,
            "evidence_request_text": "请提供订单和沟通记录。",
        },
        "questions": [],
        "limitations": [],
        "citations": citations or [],
        "usage": {
            "provider": "fake",
            "model": "legacy-fake-v1",
            "request_id": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": None,
        },
    }


def _citation(
    ref: str,
    *,
    law_name: str,
    article_no: str,
) -> dict[str, object]:
    return {
        "ref": ref,
        "law_name": law_name,
        "article_no": article_no,
        "content": "用于测试的法条正文。",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/statute",
    }


def test_history_title_normalizes_whitespace_and_unicode() -> None:
    assert history_title("  房东\n\n扣押金  ") == "房东 扣押金"

    source = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥天地玄黄"

    assert history_title(source) == f"{source[:24]}…"


def test_history_uses_recoverable_deletion_when_configured(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()

    class RecordingDeletionService:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def delete_session(
            self,
            session_id: str,
            *,
            owner_id: str,
        ) -> bool:
            self.calls.append((session_id, owner_id))
            return True

    deletion = RecordingDeletionService()
    SessionHistoryService(
        store,
        _registry(),
        deletion_service=deletion,
    ).delete_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    assert deletion.calls == [
        (session.id, LOCAL_DEVELOPMENT_OWNER_ID)
    ]
    assert store.get_session(session.id) is not None


def test_history_service_lists_and_restores_public_turns(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    turn_id = str(uuid4())
    store.update_session(
        session.id,
        scenario_id="deposit_deduction",
        status="need_more_facts",
    )
    stored_response = _public_response(session.id, turn_id)
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="房东扣了押金",
        facts={"private_fact": "not public"},
        rule_matches=[],
        response=stored_response,
    )
    service = SessionHistoryService(store, _registry())

    listed = service.list_sessions(owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    detail = service.get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    assert listed[0].title == "房东扣了押金"
    assert listed[0].scenario_id == "deposit_deduction"
    assert detail.session == listed[0]
    assert detail.turns[0].response.status == "need_more_facts"
    assert detail.turns[0].response.turn_kind == "fact_collection"
    assert detail.turns[0].response.attachments == []
    assert not hasattr(detail.session, "facts")
    assert store.list_turns(session.id)[0].response == stored_response


def test_history_list_skips_sessions_with_internal_statuses(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()

    for status in ("collecting", "error"):
        session = store.create_session()
        turn_id = str(uuid4())
        store.update_session(session.id, status=status)
        store.add_turn(
            session.id,
            turn_id=turn_id,
            user_message=f"{status} session",
            facts={},
            rule_matches=[],
            response=_public_response(session.id, turn_id),
        )

    public_session = store.create_session()
    public_turn_id = str(uuid4())
    store.update_session(
        public_session.id,
        status="need_more_facts",
    )
    store.add_turn(
        public_session.id,
        turn_id=public_turn_id,
        user_message="正常历史",
        facts={},
        rule_matches=[],
        response=_public_response(public_session.id, public_turn_id),
    )

    listed = SessionHistoryService(
        store,
        _registry(),
    ).list_sessions(owner_id=LOCAL_DEVELOPMENT_OWNER_ID)

    assert [session.session_id for session in listed] == [
        public_session.id
    ]


def test_history_uses_relational_attachments_per_turn_in_request_order(
    tmp_path: Path,
) -> None:
    path = tmp_path / "app.db"
    store = SessionStore(path)
    store.initialize()
    attachments = AttachmentStore(store)
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="deposit_deduction",
        status="need_more_facts",
    )

    first_turn_id = str(uuid4())
    forged_id = str(uuid4())
    first_response = _public_response(session.id, first_turn_id)
    first_response["attachments"] = [
        {
            "id": forged_id,
            "status": "bound",
            "original_name": "伪造附件.pdf",
            "media_type": "application/pdf",
            "size_bytes": 1,
            "page_count": 1,
            "extraction_method": "direct_text",
            "warnings": [],
            "confirmed_text": "伪造正文",
        }
    ]
    store.add_turn(
        session.id,
        turn_id=first_turn_id,
        user_message="第一轮材料",
        facts={},
        rule_matches=[],
        response=first_response,
    )
    first = _confirmed_attachment(
        attachments,
        name="合同.pdf",
        text="合同金额 299 元",
    )
    second = _confirmed_attachment(
        attachments,
        name="聊天记录.pdf",
        text="商家明确拒绝退款",
        warnings=("low_confidence",),
    )
    _bind_attachments(
        attachments,
        session_id=session.id,
        turn_id=first_turn_id,
        attachment_ids=[second.id, first.id],
    )

    second_turn_id = str(uuid4())
    store.add_turn(
        session.id,
        turn_id=second_turn_id,
        user_message="第二轮材料",
        facts={},
        rule_matches=[],
        response=_public_response(session.id, second_turn_id),
    )
    third = _confirmed_attachment(
        attachments,
        name="付款记录.pdf",
        text="付款时间为 2026 年 8 月 7 日",
    )
    _bind_attachments(
        attachments,
        session_id=session.id,
        turn_id=second_turn_id,
        attachment_ids=[third.id],
    )

    detail = SessionHistoryService(store, _registry()).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    restored = [
        turn.response.attachments
        for turn in detail.turns
    ]
    assert [
        str(item.id)
        for item in restored[0]
    ] == [second.id, first.id]
    assert [str(item.id) for item in restored[1]] == [third.id]
    assert all(
        set(item.model_dump()) == {
            "id",
            "status",
            "original_name",
            "media_type",
            "size_bytes",
            "page_count",
            "extraction_method",
            "warnings",
            "confirmed_text",
        }
        for turn_attachments in restored
        for item in turn_attachments
    )
    serialized = repr(
        [
            item.model_dump(mode="json")
            for turn_attachments in restored
            for item in turn_attachments
        ]
    )
    for internal_field in (
        "sha256",
        "extracted_blocks",
        "reservation_id",
        "created_at",
        "updated_at",
        "expires_at",
    ):
        assert internal_field not in serialized
    assert forged_id not in serialized
    assert store.list_turns(session.id)[0].response == first_response


def test_history_restores_new_response_without_changes(
    tmp_path: Path,
) -> None:
    pipeline, store = make_pipeline(tmp_path)
    result = run(
        pipeline.consult(
            message="网购商品有质量问题，商家拒绝退货，价款800元",
            jurisdiction="CN",
        )
    )
    expected = ConsultResponse.model_validate(result.public_payload())

    detail = SessionHistoryService(
        store,
        pipeline.registry,
    ).get_session(
        result.session_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    assert detail.turns[0].response == expected
    restored_plan = detail.turns[0].response.plan
    assert restored_plan is not None
    assert restored_plan.communication_guide is not None
    assert (
        restored_plan.communication_text
        == restored_plan.communication_guide.message
    )


@pytest.mark.parametrize(
    ("message", "expected_turn_kind", "expected_citation_refs"),
    [
        (
            "医院不肯给我病历，医疗收费涉及300元也说不清",
            "unverified_guidance",
            (
                "民法典.第一千二百二十五条",
                "民法典.第一千二百二十二条",
            ),
        ),
        (
            "孩子正在被打，未成年人正在受伤害",
            "emergency_guidance",
            (),
        ),
    ],
)
def test_history_restores_guidance_without_formal_projection_or_rewrite(
    tmp_path: Path,
    message: str,
    expected_turn_kind: str,
    expected_citation_refs: tuple[str, ...],
) -> None:
    pipeline, store = make_pipeline(tmp_path)
    result = run(pipeline.consult(message=message))
    stored_response = deepcopy(
        store.list_turns(result.session_id)[0].response
    )
    expected = ConsultResponse.model_validate(result.public_payload())

    restored = SessionHistoryService(
        store,
        pipeline.registry,
    ).get_session(
        result.session_id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    ).turns[0].response

    assert restored == expected
    assert restored.turn_kind == expected_turn_kind
    assert restored.coverage is not None
    assert restored.guidance is not None
    assert restored.plan is None
    assert restored.verdict is None
    assert [citation.ref for citation in restored.citations] == list(
        expected_citation_refs
    )
    assert all(
        citation.basis_scope == "general"
        and citation.applicability_notice
        for citation in restored.citations
    )
    assert store.list_turns(result.session_id)[0].response == stored_response


def test_history_projects_all_legacy_turn_kinds_in_order(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="return_refused",
        status="ready",
    )

    fact_turn = str(uuid4())
    initial_turn = str(uuid4())
    update_turn = str(uuid4())
    repeat_turn = str(uuid4())
    payloads = [
        (
            fact_turn,
            "我网购的商品有问题",
            _public_response(session.id, fact_turn),
        ),
        (
            initial_turn,
            "商品与描述不符，商家拒绝退款",
            _plan_response(
                session.id,
                initial_turn,
                summary="第一份方案",
            ),
        ),
        (
            update_turn,
            "补充：商品金额800元",
            _plan_response(
                session.id,
                update_turn,
                summary="金额补充后的方案",
            ),
        ),
        (
            repeat_turn,
            "他还是不配合怎么办",
            _plan_response(
                session.id,
                repeat_turn,
                summary="金额补充后的方案",
                rendered_text="这一轮重新生成的旧渲染文本",
            ),
        ),
    ]
    for turn_id, message, response in payloads:
        store.add_turn(
            session.id,
            turn_id=turn_id,
            user_message=message,
            facts={},
            rule_matches=[],
            response=response,
        )

    detail = SessionHistoryService(store, _registry()).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    assert [
        turn.response.turn_kind for turn in detail.turns
    ] == [
        "fact_collection",
        "initial_plan",
        "plan_update",
        "followup_answer",
    ]
    repeated = detail.turns[-1].response
    legacy_plan = detail.turns[1].response.plan
    assert legacy_plan is not None
    assert legacy_plan.communication_guide is None
    assert detail.turns[2].response.reply is None
    assert repeated.reply is not None
    assert repeated.reply.text == LEGACY_REPEAT_REPLY
    assert repeated.plan is None
    assert repeated.verdict is None
    assert repeated.citations == []


def test_history_preserves_explicit_plan_update_reply_and_full_plan(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="return_refused",
        status="ready",
    )
    initial_turn_id = str(uuid4())
    update_turn_id = str(uuid4())
    initial_response = _plan_response(
        session.id,
        initial_turn_id,
        summary="第一份方案",
    )
    initial_response.update(
        {
            "turn_kind": "initial_plan",
            "reply": None,
        }
    )
    update_response = _plan_response(
        session.id,
        update_turn_id,
        summary="金额变化后的完整方案",
    )
    update_response.update(
        {
            "turn_kind": "plan_update",
            "reply": {
                "text": "商品金额更正后，处理顺序已经更新。",
                "suggested_actions": ["先补充保存更正后的订单金额"],
                "citation_refs": [],
                "new_case": None,
            },
        }
    )
    stored_update = deepcopy(update_response)
    for turn_id, message, response in (
        (initial_turn_id, "商品有质量问题", initial_response),
        (update_turn_id, "商品金额更正为1200元", update_response),
    ):
        store.add_turn(
            session.id,
            turn_id=turn_id,
            user_message=message,
            facts={},
            rule_matches=[],
            response=response,
        )

    restored = SessionHistoryService(
        store,
        _registry(),
    ).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    ).turns[1].response

    assert restored.turn_kind == "plan_update"
    assert restored.reply is not None
    assert (
        restored.reply.text
        == "商品金额更正后，处理顺序已经更新。"
    )
    assert restored.reply.suggested_actions == [
        "先补充保存更正后的订单金额"
    ]
    assert restored.plan is not None
    assert restored.plan.summary == "金额变化后的完整方案"
    assert store.list_turns(session.id)[1].response == stored_update


def test_history_filters_legacy_citations_without_rewriting_storage(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="return_refused",
        status="ready",
    )
    turn_id = str(uuid4())
    allowed = _citation(
        "消费者权益保护法.第二十四条",
        law_name="中华人民共和国消费者权益保护法",
        article_no="第二十四条",
    )
    unrelated = _citation(
        "住房租赁条例.第十条",
        law_name="住房租赁条例",
        article_no="第十条",
    )
    stored_response = _plan_response(
        session.id,
        turn_id,
        summary="旧版混入跨场景法条的方案",
        citations=[allowed, unrelated],
        rendered_text="包含两条法条的旧版渲染文本",
    )
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="商品有问题，商家拒绝退款",
        facts={},
        rule_matches=[],
        response=stored_response,
    )

    detail = SessionHistoryService(store, _registry()).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    response = detail.turns[0].response
    assert [item.ref for item in response.citations] == [
        "消费者权益保护法.第二十四条"
    ]
    assert response.plan is not None
    assert response.plan.rendered_text is None
    assert store.list_turns(session.id)[0].response == stored_response


def test_history_filters_explicit_reply_citations_consistently(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="return_refused",
        status="ready",
    )
    turn_id = str(uuid4())
    response = _public_response(session.id, turn_id)
    response.update(
        {
            "status": "ready",
            "can_ask_more": False,
            "turn_kind": "followup_answer",
            "reply": {
                "text": "先固定商家拒绝处理的证据。",
                "suggested_actions": [],
                "citation_refs": [
                    "消费者权益保护法.第二十四条",
                    "住房租赁条例.第十条",
                ],
                "new_case": None,
            },
            "questions": [],
            "citations": [
                _citation(
                    "消费者权益保护法.第二十四条",
                    law_name="中华人民共和国消费者权益保护法",
                    article_no="第二十四条",
                ),
                _citation(
                    "住房租赁条例.第十条",
                    law_name="住房租赁条例",
                    article_no="第十条",
                ),
            ],
        }
    )
    original = deepcopy(response)
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="他还是不处理怎么办",
        facts={},
        rule_matches=[],
        response=response,
    )

    restored = SessionHistoryService(
        store,
        _registry(),
    ).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    ).turns[0].response

    assert restored.reply is not None
    assert restored.reply.citation_refs == [
        "消费者权益保护法.第二十四条"
    ]
    assert [item.ref for item in restored.citations] == [
        "消费者权益保护法.第二十四条"
    ]
    assert store.list_turns(session.id)[0].response == original


def test_history_restores_legacy_general_basis_scope_without_rewriting(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(session.id, status="need_more_facts")
    turn_id = str(uuid4())
    response = _public_response(session.id, turn_id)
    citation = _citation(
        "民法典.第五百七十七条",
        law_name="中华人民共和国民法典",
        article_no="第五百七十七条",
    )
    response.update(
        {
            "turn_kind": "followup_answer",
            "reply": {
                "text": "服务没有按约履行时，先固定订单和沟通记录。",
                "suggested_actions": [],
                "citation_refs": ["民法典.第五百七十七条"],
                "new_case": None,
            },
            "questions": [],
            "citations": [citation],
        }
    )
    original = deepcopy(response)
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="会员服务一直没有履行",
        facts={},
        rule_matches=[],
        response=response,
    )

    restored = SessionHistoryService(store, _registry()).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    ).turns[0].response

    assert len(restored.citations) == 1
    assert restored.citations[0].basis_scope == "general"
    assert store.list_turns(session.id)[0].response == original


def test_history_service_revalidates_stored_public_response(
    tmp_path: Path,
) -> None:
    path = tmp_path / "app.db"
    store = SessionStore(path)
    store.initialize()
    session = store.create_session()
    store.update_session(session.id, status="need_more_facts")
    turn = store.add_turn(
        session.id,
        user_message="房东扣了押金",
        facts={},
        rule_matches=[],
        response={"status": "need_more_facts"},
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE turns SET response_json = ? WHERE id = ?",
            ('{"status":"ready"}', turn.id),
        )

    with pytest.raises(
        DataIntegrityError,
        match="历史咨询数据未通过完整性检查",
    ):
        SessionHistoryService(store, _registry()).get_session(
            session.id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        )


@pytest.mark.parametrize(
    ("column", "invalid_json"),
    [
        ("extracted_blocks_json", '{"not":"a-list"}'),
        ("warnings_json", '{"not":"a-list"}'),
    ],
)
def test_history_rejects_corrupt_attachment_json_without_leaking_text(
    tmp_path: Path,
    column: str,
    invalid_json: str,
) -> None:
    path = tmp_path / "app.db"
    _, session_id, _, attachment_id = _history_with_bound_attachment(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            f"UPDATE attachments SET {column} = ? WHERE id = ?",
            (invalid_json, attachment_id),
        )

    with pytest.raises(DataIntegrityError) as caught:
        SessionHistoryService(
            SessionStore(path),
            _registry(),
        ).get_session(
            session_id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        )

    assert caught.value.code == "session_data_invalid"
    assert caught.value.safe_message == "历史咨询数据未通过完整性检查"
    assert "OCR-SENSITIVE-正文" not in caught.value.safe_message


def test_history_rejects_illegal_bound_status_safely(
    tmp_path: Path,
) -> None:
    path = tmp_path / "app.db"
    store, session_id, _, attachment_id = _history_with_bound_attachment(
        path
    )
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            """
            UPDATE attachments
            SET status = 'confirmed'
            WHERE id = ?
            """,
            (attachment_id,),
        )

    with pytest.raises(DataIntegrityError) as caught:
        SessionHistoryService(store, _registry()).get_session(
            session_id,
            owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
        )

    assert caught.value.code == "session_data_invalid"
    assert "OCR-SENSITIVE-正文" not in caught.value.safe_message


def test_history_rejects_cross_session_attachment_relationship(
    tmp_path: Path,
) -> None:
    path = tmp_path / "app.db"
    store, session_id, _, attachment_id = _history_with_bound_attachment(
        path
    )
    other_session = store.create_session()
    store.update_session(
        other_session.id,
        scenario_id="deposit_deduction",
        status="need_more_facts",
    )
    other_turn_id = str(uuid4())
    store.add_turn(
        other_session.id,
        turn_id=other_turn_id,
        user_message="另一个案件",
        facts={},
        rule_matches=[],
        response=_public_response(other_session.id, other_turn_id),
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            UPDATE attachments
            SET session_id = ?
            WHERE id = ?
            """,
            (other_session.id, attachment_id),
        )

    for requested_session in (session_id, other_session.id):
        with pytest.raises(DataIntegrityError) as caught:
            SessionHistoryService(
                store,
                _registry(),
            ).get_session(
                requested_session,
                owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
            )
        assert caught.value.code == "session_data_invalid"
        assert "OCR-SENSITIVE-正文" not in caught.value.safe_message


def test_ocr_text_is_confined_to_attachment_columns(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    marker = "OCR-ONLY-9f3d7a-消费者付款凭证"
    pipeline, store = make_pipeline(tmp_path)
    attachment = _confirmed_attachment(
        pipeline.attachments,
        name="付款凭证.pdf",
        text=marker,
    )

    result = run(
        pipeline.consult(
            message="请结合上传材料给我建议",
            jurisdiction="CN",
            attachment_ids=[attachment.id],
        )
    )

    with sqlite3.connect(store.path) as connection:
        connection.row_factory = sqlite3.Row
        attachment_row = connection.execute(
            "SELECT * FROM attachments WHERE id = ?",
            (attachment.id,),
        ).fetchone()
        assert attachment_row is not None
        assert marker in attachment_row["extracted_blocks_json"]
        assert attachment_row["confirmed_text"] == marker

        for table in (
            "sessions",
            "turns",
            "audit_records",
            "usage_daily",
            "rate_limit_daily",
        ):
            rows = connection.execute(f"SELECT * FROM {table}").fetchall()
            assert marker not in repr(
                [dict(row) for row in rows]
            )

    assert marker not in caplog.text
    assert result.attachments[0].confirmed_text == marker


def test_history_preserves_verified_expanded_and_core_context_citations(
    tmp_path: Path,
) -> None:
    from app.retrieval.database import rebuild_database
    from app.retrieval.schema import SeedBundle, StatuteSeed

    expanded_db = tmp_path / "expanded.db"
    expanded_statute = StatuteSeed(
        law_name="中华人民共和国旅游法",
        law_short="旅游法",
        article_no="第三十五条",
        article_num=35,
        content="第三十五条 旅行社不得以不合理的低价组织旅游活动。",
        effective_date="2013-10-01",
        source_url="https://flk.npc.gov.cn/detail?id=tour35",
    )
    rebuild_database(SeedBundle(statutes=[expanded_statute]), expanded_db)

    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(
        session.id,
        scenario_id="deposit_deduction",
        status="ready",
    )
    turn_id = str(uuid4())
    citations = [
        _citation(
            "住房租赁条例.第十条",
            law_name="住房租赁条例",
            article_no="第十条",
        ),
        {
            **_citation(
                "住房租赁条例.第二条",
                law_name="住房租赁条例",
                article_no="第二条",
            ),
            "basis_scope": "general",
            "applicability_notice": "适用条件说明。",
        },
        {
            **_citation(
                "民事诉讼法解释.第九十条",
                law_name="最高人民法院关于适用《中华人民共和国民事诉讼法》的解释",
                article_no="第九十条",
            ),
            "basis_scope": "general",
            "applicability_notice": "举证责任一般规则。",
        },
        {
            **_citation(
                "民法典.第一千二百零九条",
                law_name="中华人民共和国民法典",
                article_no="第一千二百零九条",
            ),
            "basis_scope": "general",
            "applicability_notice": "机动车使用人与所有人分离责任。",
        },
        {
            "ref": "旅游法.第三十五条",
            "law_name": expanded_statute.law_name,
            "article_no": expanded_statute.article_no,
            "content": expanded_statute.content,
            "effective_date": "2013-10-01",
            "source_url": str(expanded_statute.source_url),
            "basis_scope": "general",
            "applicability_notice": "这是该类纠纷的一般法律依据。",
        },
    ]
    response = _plan_response(
        session.id,
        turn_id,
        summary="含扩充库和上下文条文的方案",
        citations=citations,
        rendered_text="完整渲染文本必须保留",
    )
    response["turn_kind"] = "plan_update"
    response["reply"] = {
        "text": "请核对相关法条。",
        "suggested_actions": [],
        "citation_refs": [c["ref"] for c in citations],
        "new_case": None,
    }
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="请说明相关举证责任与扩展法条",
        facts={},
        rule_matches=[],
        response=response,
    )

    detail = SessionHistoryService(
        store,
        _registry(),
        statute_db_paths=[expanded_db],
    ).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )

    restored = detail.turns[0].response
    expected_refs = [c["ref"] for c in citations]
    assert [c.ref for c in restored.citations] == expected_refs
    assert restored.reply is not None
    assert restored.reply.citation_refs == expected_refs
    assert restored.plan is not None
    assert restored.plan.rendered_text == "完整渲染文本必须保留"


def test_history_rejects_tampered_expanded_citation_even_with_general_scope(
    tmp_path: Path,
) -> None:
    from app.retrieval.database import rebuild_database
    from app.retrieval.schema import SeedBundle, StatuteSeed

    expanded_db = tmp_path / "expanded.db"
    rebuild_database(
        SeedBundle(
            statutes=[
                StatuteSeed(
                    law_name="中华人民共和国旅游法",
                    law_short="旅游法",
                    article_no="第三十五条",
                    article_num=35,
                    content="第三十五条 旅行社不得以不合理的低价组织旅游活动。",
                    effective_date="2013-10-01",
                    source_url="https://flk.npc.gov.cn/detail?id=tour35",
                )
            ]
        ),
        expanded_db,
    )
    store = SessionStore(tmp_path / "app.db")
    store.initialize()
    session = store.create_session()
    store.update_session(session.id, scenario_id="return_refused", status="ready")
    turn_id = str(uuid4())
    valid = _citation(
        "消费者权益保护法.第二十四条",
        law_name="中华人民共和国消费者权益保护法",
        article_no="第二十四条",
    )
    tampered = {
        "ref": "旅游法.第三十五条",
        "law_name": "中华人民共和国旅游法",
        "article_no": "第三十五条",
        "content": "第三十五条 被篡改的虚假正文。",
        "effective_date": "2013-10-01",
        "source_url": "https://flk.npc.gov.cn/detail?id=tour35",
        "basis_scope": "general",
        "applicability_notice": "伪造说明。",
    }
    response = _plan_response(
        session.id,
        turn_id,
        summary="混入被篡改扩展条文的方案",
        citations=[valid, tampered],
        rendered_text="应当被清空的旧文本",
    )
    store.add_turn(
        session.id,
        turn_id=turn_id,
        user_message="商品质量有问题",
        facts={},
        rule_matches=[],
        response=response,
    )

    restored = SessionHistoryService(
        store,
        _registry(),
        statute_db_paths=[expanded_db],
    ).get_session(
        session.id,
        owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    ).turns[0].response

    assert [c.ref for c in restored.citations] == ["消费者权益保护法.第二十四条"]
    assert restored.plan is not None
    assert restored.plan.rendered_text is None
