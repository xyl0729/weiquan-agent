from tests.test_pipeline import make_pipeline, run
from app.history.service import SessionHistoryService
from app.auth.principal import LOCAL_DEVELOPMENT_OWNER_ID


def test_fact_summary_is_owner_scoped_and_contains_only_curated_fields(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    result=run(pipeline.consult(message='押金2000元，房东扣2000元，没有理由，合同没写可以扣。'))
    payload=result.public_payload()
    facts={row['key']:row['value'] for row in payload['case_facts']}
    assert facts['deposit_amount']=='2000 元'
    assert facts['withheld_amount']=='2000 元'
    assert facts['contract_has_deduction_term']=='否'
    detail=SessionHistoryService(store,pipeline.registry).get_session(result.session_id,owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    assert detail.turns[-1].response.case_facts
    import pytest
    from uuid import uuid4
    from app.agent.errors import SessionNotFoundError
    with pytest.raises(SessionNotFoundError):
        SessionHistoryService(store,pipeline.registry).get_session(result.session_id,owner_id=str(uuid4()))


def test_fact_projection_ignores_unknown_fields_and_optional_defaults(tmp_path):
    from app.agent.fact_summary import summarize_case_facts
    pipeline,_=make_pipeline(tmp_path)
    rows=summarize_case_facts(pipeline.registry,'deposit_deduction',{'deposit_amount':2000,'private_identity':'secret','has_checkout_photos':False})
    assert len(rows)==1
    assert rows[0]['key']=='deposit_amount'
    assert 'secret' not in str(rows)
    assert summarize_case_facts(pipeline.registry,None,{'private_identity':'secret'})==()


def test_summary_preserves_exact_amount_and_rejects_invalid_values(tmp_path):
    from app.agent.fact_summary import summarize_case_facts
    pipeline, _ = make_pipeline(tmp_path)
    rows = summarize_case_facts(pipeline.registry, 'deposit_deduction', {
        'deposit_amount': 1234567.89, 'withheld_amount': float('nan'),
        'contract_has_deduction_term': 'false', 'landlord_reason': 'private text'})
    assert len(rows) == 1
    assert rows[0]['value'].split()[0] == '1234567.89'
    assert summarize_case_facts(pipeline.registry, 'deposit_deduction', {'deposit_amount': None}) == ()


def test_legacy_emergency_history_does_not_inherit_formal_case_facts(tmp_path):
    import json
    import sqlite3
    pipeline, store = make_pipeline(tmp_path)
    initial = run(pipeline.consult(message='\u62bc\u91d12000\u5143\uff0c\u623f\u4e1c\u62632000\u5143\uff0c\u6ca1\u6709\u7406\u7531\uff0c\u5408\u540c\u6ca1\u5199\u53ef\u4ee5\u6263\u3002'))
    emergency = run(pipeline.consult(session_id=initial.session_id,
        message='\u6211\u73b0\u5728\u547c\u5438\u56f0\u96be\uff0c\u9700\u8981\u6025\u6551'))
    assert emergency.turn_kind == 'emergency_guidance'
    assert emergency.public_payload()['case_facts'] == []
    # Simulate history created before the optional public case_facts field existed.
    with sqlite3.connect(tmp_path / 'app.db') as connection:
        for turn in store.list_turns(initial.session_id):
            payload = dict(turn.response)
            payload.pop('case_facts', None)
            connection.execute('UPDATE turns SET response_json = ? WHERE id = ?', (json.dumps(payload), turn.id))
    detail = SessionHistoryService(store, pipeline.registry).get_session(initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    assert detail.turns[0].response.case_facts
    assert detail.turns[-1].response.case_facts == []


def test_fact_correction_and_history_keep_each_turn_snapshot(tmp_path):
    from app.providers.fake import FakeProvider
    from app.agent.models import CaseContinuationResult
    provider = FakeProvider(continuation_responses=[CaseContinuationResult(
        route='same_case', scenario_id='return_refused', facts={'purchase_amount': 1200},
        answer='\u91d1\u989d\u5df2\u7ecf\u8865\u5145\u3002', confidence=0.99,
        provider='fake', model='fake-deterministic-v1')])
    pipeline, store = make_pipeline(tmp_path, provider=provider)
    initial = run(pipeline.consult(message='\u7f51\u8d2d\u5546\u54c1\u6709\u8d28\u91cf\u95ee\u9898\uff0c\u5546\u5bb6\u62d2\u7edd\u9000\u8d27\uff0c\u4ef7\u6b3e800\u5143', jurisdiction='CN'))
    updated = run(pipeline.consult(session_id=initial.session_id, message='\u66f4\u6b63\u4e00\u4e0b\uff0c\u5546\u54c1\u4ef7\u6b3e\u662f1200\u5143'))
    assert updated.turn_kind == 'plan_update'
    detail = SessionHistoryService(store, pipeline.registry).get_session(initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    assert [turn.response.case_facts[0].value.split()[0] for turn in detail.turns] == ['800', '1200']


def test_fact_projection_remains_bounded_for_extreme_numbers(tmp_path):
    from app.agent.fact_summary import summarize_case_facts
    from app.api.schemas import CaseFactResponse
    pipeline, _ = make_pipeline(tmp_path)
    for value in (1e308, 1e-308, 10**400):
        rows = summarize_case_facts(pipeline.registry, 'deposit_deduction', {'deposit_amount': value})
        for row in rows:
            CaseFactResponse.model_validate(row)


def test_deleted_and_expired_history_never_exposes_fact_summary(tmp_path):
    from datetime import UTC, datetime, timedelta
    import pytest
    from app.agent.errors import SessionNotFoundError
    pipeline, store = make_pipeline(tmp_path)
    initial = run(pipeline.consult(message='\u62bc\u91d12000\u5143\uff0c\u623f\u4e1c\u62632000\u5143\uff0c\u5408\u540c\u6ca1\u5199\u53ef\u4ee5\u6263'))
    history = SessionHistoryService(store, pipeline.registry)
    store.delete_session(initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    with pytest.raises(SessionNotFoundError):
        history.get_session(initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)
    second = run(pipeline.consult(message='\u62bc\u91d12000\u5143\uff0c\u623f\u4e1c\u62632000\u5143\uff0c\u5408\u540c\u6ca1\u5199\u53ef\u4ee5\u6263'))
    with store.transaction(immediate=True) as connection:
        connection.execute('UPDATE sessions SET expires_at=? WHERE id=?', ((datetime.now(UTC)-timedelta(days=1)).isoformat(), second.session_id))
    with pytest.raises(SessionNotFoundError):
        history.get_session(second.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID)


def _strip_legacy_case_facts(store, session_id):
    import json

    with store.transaction(immediate=True) as connection:
        for turn in store.list_turns(session_id):
            payload = dict(turn.response)
            payload.pop('case_facts', None)
            connection.execute(
                'UPDATE turns SET response_json = ? WHERE id = ?',
                (json.dumps(payload), turn.id),
            )


def test_legacy_repeated_emergency_does_not_inherit_formal_case_facts(tmp_path):
    pipeline, store = make_pipeline(tmp_path)
    initial = run(pipeline.consult(
        message='网购商品有质量问题，商家拒绝退货，价款800元',
        jurisdiction='CN',
    ))
    assert initial.turn_kind == 'initial_plan'
    emergency = run(pipeline.consult(
        session_id=initial.session_id,
        message='孩子正在被打，未成年人正在受伤害',
    ))
    repeated = run(pipeline.consult(
        session_id=initial.session_id,
        message='孩子还是正在被打',
    ))
    assert emergency.turn_kind == 'emergency_guidance'
    assert repeated.turn_kind == 'followup_answer'
    assert repeated.coverage is None
    assert repeated.public_payload()['case_facts'] == []
    assert store.list_turns(initial.session_id)[-1].facts['purchase_amount'] == 800

    _strip_legacy_case_facts(store, initial.session_id)
    detail = SessionHistoryService(store, pipeline.registry).get_session(
        initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )
    assert detail.turns[0].response.case_facts[0].value == '800 元'
    assert detail.turns[1].response.case_facts == []
    assert detail.turns[2].response.case_facts == []


def test_legacy_formal_followups_keep_facts_before_and_after_emergency(tmp_path):
    import json

    pipeline, store = make_pipeline(tmp_path)
    initial = run(pipeline.consult(
        message='网购商品有质量问题，商家拒绝退货，价款800元', jurisdiction='CN',
    ))
    normal = run(pipeline.consult(
        session_id=initial.session_id, message='商家还是不配合怎么办',
    ))
    emergency = run(pipeline.consult(
        session_id=initial.session_id, message='孩子正在被打，未成年人正在受伤害',
    ))
    resumed = run(pipeline.consult(
        session_id=initial.session_id, message='商家还是不配合怎么办',
    ))
    continued = run(pipeline.consult(
        session_id=initial.session_id, message='继续',
    ))
    assert emergency.turn_kind == 'emergency_guidance'
    for result in (normal, resumed, continued):
        assert result.turn_kind == 'followup_answer'
        assert result.coverage.mode == 'formal'
        assert result.public_payload()['case_facts']

    _strip_legacy_case_facts(store, initial.session_id)
    # Missing coverage alone is not guidance; explicit formal coverage on the
    # resumed turn must also end the preceding emergency lineage.
    with store.transaction(immediate=True) as connection:
        for turn in store.list_turns(initial.session_id):
            if turn.id in {normal.turn_id, continued.turn_id}:
                payload = dict(turn.response)
                payload.pop('coverage', None)
                connection.execute(
                    'UPDATE turns SET response_json = ? WHERE id = ?',
                    (json.dumps(payload), turn.id),
                )
    detail = SessionHistoryService(store, pipeline.registry).get_session(
        initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )
    assert [
        [fact.value for fact in turn.response.case_facts] for turn in detail.turns
    ] == [['800 元'], ['800 元'], [], ['800 元'], ['800 元']]


def test_legacy_unverified_followups_respect_lineage_and_later_plan(tmp_path):
    import json

    pipeline, store = make_pipeline(tmp_path)
    guidance = run(pipeline.consult(message='医院不肯给我病历，医疗收费也说不清'))
    assert guidance.turn_kind == 'unverified_guidance'
    repeats = [run(pipeline.consult(
        session_id=guidance.session_id, message='继续',
    )) for _ in range(2)]
    for result in repeats:
        assert result.turn_kind == 'unverified_guidance'
        assert result.coverage.mode == 'unverified_guidance'
        assert result.public_payload()['case_facts'] == []
    formal = run(pipeline.consult(
        session_id=guidance.session_id,
        message='另外一件事，网购商品有质量问题，商家拒绝退货，价款800元',
        jurisdiction='CN',
    ))
    assert formal.turn_kind == 'initial_plan'
    continued = run(pipeline.consult(
        session_id=guidance.session_id, message='商家还是不配合怎么办',
    ))
    assert continued.turn_kind == 'followup_answer'

    _strip_legacy_case_facts(store, guidance.session_id)
    with store.transaction(immediate=True) as connection:
        # Model legacy retained private facts. Without these, the guidance
        # assertion would pass vacuously because generic slots are not curated.
        for result in repeats:
            connection.execute(
                'UPDATE turns SET facts_json = ? WHERE id = ?',
                (json.dumps({'purchase_amount': 800}), result.turn_id),
            )
        # Old full plans identify formal lineage even without coverage/kind.
        for turn in store.list_turns(guidance.session_id):
            if turn.id in {formal.turn_id, continued.turn_id}:
                payload = dict(turn.response)
                payload.pop('coverage', None)
                if turn.id == formal.turn_id:
                    payload.pop('turn_kind', None)
                connection.execute(
                    'UPDATE turns SET response_json = ? WHERE id = ?',
                    (json.dumps(payload), turn.id),
                )
    detail = SessionHistoryService(store, pipeline.registry).get_session(
        guidance.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )
    assert [
        [fact.value for fact in turn.response.case_facts] for turn in detail.turns
    ] == [[], [], [], ['800 元'], ['800 元']]


def test_explicit_case_facts_remain_authoritative_in_mixed_history(tmp_path):
    import json

    pipeline, store = make_pipeline(tmp_path)
    initial = run(pipeline.consult(
        message='网购商品有质量问题，商家拒绝退货，价款800元', jurisdiction='CN',
    ))
    emergency = run(pipeline.consult(
        session_id=initial.session_id, message='孩子正在被打，未成年人正在受伤害',
    ))
    repeated = run(pipeline.consult(
        session_id=initial.session_id, message='孩子还是正在被打',
    ))
    explicit = [{'key': 'purchase_amount', 'label': '购买金额', 'value': '123 元'}]
    with store.transaction(immediate=True) as connection:
        for turn in store.list_turns(initial.session_id):
            payload = dict(turn.response)
            if turn.id == initial.turn_id:
                payload['case_facts'] = []
            elif turn.id == emergency.turn_id:
                payload['case_facts'] = explicit
            else:
                assert turn.id == repeated.turn_id
                payload.pop('case_facts', None)
            connection.execute(
                'UPDATE turns SET response_json = ? WHERE id = ?',
                (json.dumps(payload), turn.id),
            )
    detail = SessionHistoryService(store, pipeline.registry).get_session(
        initial.session_id, owner_id=LOCAL_DEVELOPMENT_OWNER_ID,
    )
    assert detail.turns[0].response.case_facts == []
    assert [fact.model_dump() for fact in detail.turns[1].response.case_facts] == explicit
    # An explicit snapshot must not prevent the guidance turn establishing
    # lineage for a subsequent legacy follow-up that lacks the field.
    assert detail.turns[2].response.case_facts == []
