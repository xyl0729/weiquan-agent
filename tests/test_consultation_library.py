"""Expanded articles must reach the actual consultation grounding boundary."""
import asyncio
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from app.agent.errors import DataIntegrityError
from app.retrieval.machine_release import install_machine_bundle
from tests.test_pipeline import make_pipeline


def test_expansion_keeps_curated_training_and_rental_sources(tmp_path, library):
    from app.providers.fake import FakeProvider
    messages = [
        '报名职业培训后授课质量严重不符，申请退费被扣70%违约金。',
        '押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。',
    ]
    for message in messages:
        pipeline, _ = make_pipeline(tmp_path, provider=FakeProvider())
        asyncio.run(pipeline.consult(message=message))
        original = pipeline.provider.composition_packet_calls[-1].verified_statutes
        pipeline.provider = FakeProvider()
        pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
        asyncio.run(pipeline.consult(message=message))
        expanded = pipeline.provider.composition_packet_calls[-1].verified_statutes
        assert {s.statute_id for s in expanded} == {s.statute_id for s in original}


@pytest.mark.parametrize('message,expected', [
    ('网站收集我的个人信息，没有告知处理目的和保存期限。', '个人信息保护法.第十七条'),
    ('小区物业服务合同约定的服务没做好，物业费争议怎么办？', '物业管理条例.第三十五条'),
    ('跟团旅游被导游要求额外购物，不买就不让上车怎么办？', '旅游法.第三十五条'),
])
def test_expansion_adds_specific_domain_alongside_general_core_sources(tmp_path, library, message, expected):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
    result = asyncio.run(pipeline.consult(message=message))
    packet = pipeline.provider.composition_packet_calls[-1]
    assert expected in {s.statute_id for s in packet.verified_statutes}
    assert any(s['ref'] == expected and s['basis_scope'] == 'general' for s in result.public_payload()['citations'])


@pytest.mark.parametrize('content,accepted', [
    ('第十三条\u3000处理个人信息应当依法进行。', True),
    ('第十三条 处理个人信息可以不依法进行。', False),
])
def test_duplicate_expanded_article_distinguishes_layout_from_content(tmp_path, library, monkeypatch, content, accepted):
    from app.agent.models import CoverageResult
    from app.retrieval.database import StatuteRecord
    core = StatuteRecord(1, '中华人民共和国个人信息保护法', '个人信息保护法',
        '第十三条', 13, '第十三条 处理个人信息应当依法进行。', None, '2021-11-01',
        'https://flk.npc.gov.cn/')
    candidate = StatuteRecord(2, core.law_name, core.law_short, core.article_no,
        core.article_num, content, core.chapter, core.effective_date, core.source_url)
    monkeypatch.setattr('app.retrieval.consultation.retrieve_expanded_statutes', lambda *args, **kwargs: [candidate])
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
    args = dict(message='个人信息保护法第十三条规定什么？',
        coverage=CoverageResult(mode='unverified_guidance', topic_id='unknown', topic_label='待核实', notice='仅供核对'),
        facts={}, turns=[], actions=[], evidence=[], limitations=[], statutes=[core])
    if accepted:
        packet = pipeline._build_grounding_packet(**args)
        assert len(packet.verified_statutes) == 1
        assert packet.verified_statutes[0].verified_text == core.content
    else:
        with pytest.raises(DataIntegrityError) as caught:
            pipeline._build_grounding_packet(**args)
        assert caught.value.code == 'consultation_library_conflict'


@pytest.mark.parametrize('message', [
    '家电维修服务约定：检测费80元，用户确认报价后方可维修。任何争议均不得退款。门店可不通知用户自行更换零件。本段为待签草稿。',
    '摄影服务草稿写任何情况下不退款，店里可以自行变更项目，我还没签字，哪些条款需要核对？',
])
def test_colloquial_contract_terms_retrieve_core_format_clause_rules(message):
    from app.retrieval.consultation import retrieve_expanded_statutes
    laws = retrieve_expanded_statutes(Path('data/statutes.db'), message, limit=6, require_machine_verification=False)
    assert any(l.ref in {'民法典.第四百九十六条', '民法典.第四百九十七条', '消费者权益保护法.第二十六条'} for l in laws)


def test_maintained_core_corpus_is_usable_without_mislabeling_it_machine_verified(tmp_path):
    from app.retrieval.consultation import retrieve_expanded_statutes
    pipeline, _ = make_pipeline(tmp_path)
    import shutil
    path = tmp_path / 'maintained.db'
    shutil.copyfile(pipeline.settings.statute_database_path, path)
    records = retrieve_expanded_statutes(path, '民法典第五百八十五条', require_machine_verification=False)
    assert records and records[0].ref == '民法典.第五百八十五条'
    with pytest.raises(DataIntegrityError):
        retrieve_expanded_statutes(path, '民法典第五百八十五条')
    with sqlite3.connect(path) as c:
        c.execute("UPDATE metadata SET value='true' WHERE key='placeholder_data'")
    with pytest.raises(DataIntegrityError):
        retrieve_expanded_statutes(path, '民法典第五百八十五条', require_machine_verification=False)


@pytest.fixture(scope='module')
def library(tmp_path_factory):
    output = tmp_path_factory.mktemp('consultation-library') / 'expanded.db'
    install_machine_bundle(Path('data/legal_library/2026-10-25'), output, as_of=date(2026, 10, 25))
    return output


@pytest.mark.parametrize('message', [
    '指出需要核对的条款、适用条件和待询问事项，不将草稿当已同意合同。\n家电维修服务约定：检测费80元，用户确认报价后方可维修。维修报价以书面报价单为准。任何争议均不得退款。门店可不通知用户自行更换零件。本段为待签草稿，用户尚未付款或签字。',
    '摄影服务草稿写任何情况下不退款，店里可以自行变更项目，我还没签字，合同成立了吗？',
    '微信约定翻译服务，没签字没盖章，但我交了译稿对方也收了，能说没有合同吗？',
])
@pytest.mark.parametrize('expanded', [False, True])
def test_contract_form_and_formation_basis_reaches_six_article_packet(tmp_path, library, message, expanded):
    from app.retrieval.consultation import retrieve_expanded_statutes
    from app.retrieval.database import rebuild_database
    from app.retrieval.schema import load_seed_bundle
    path = library
    if not expanded:
        path = tmp_path / 'maintained.db'
        rebuild_database(load_seed_bundle(Path('data/seed_statutes.yaml')), path)
    laws = retrieve_expanded_statutes(path, message, limit=6, require_machine_verification=expanded)
    refs = {law.ref for law in laws}
    assert {'民法典.第四百六十九条', '民法典.第四百九十条'} <= refs, refs
    if '不退款' in message or '不得退款' in message:
        assert {'民法典.第四百九十六条', '民法典.第四百九十七条', '消费者权益保护法.第二十六条'} <= refs


@pytest.mark.parametrize('message', [
    '快递签收单没签字，包裹下落不明，只核对签收记录。',
    '不问合同成立，也不讨论草稿，我只问个人信息保护法中保存期限和告知义务。',
])
def test_unrelated_signature_and_excluded_formation_do_not_add_contract_law(library, message):
    from app.retrieval.consultation import retrieve_expanded_statutes
    refs = {law.ref for law in retrieve_expanded_statutes(library, message, limit=6)}
    assert not refs & {'民法典.第四百六十九条', '民法典.第四百九十条'}


def test_explicit_new_article_is_sent_to_provider_and_public_citation(tmp_path, library):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
    result = asyncio.run(pipeline.consult(message='请解释个人信息保护法第十三条，处理个人信息需要什么条件？'))
    packets = pipeline.provider.composition_packet_calls
    assert packets
    records = [s for s in packets[-1].verified_statutes if s.statute_id == '个人信息保护法.第十三条']
    assert records and records[0].basis_scope == 'general'
    public = result.public_payload()
    assert any(item['ref'] == records[0].statute_id for item in public['citations'])


@pytest.mark.parametrize('message,law', [
    ('保险公司拒绝赔付，我想核对保险合同中的免责条款和提示说明义务。', '保险法'),
    ('小区物业服务合同约定的服务没做好，物业费争议怎么办？', '物业管理条例'),
    ('我准备起诉，想了解民事诉讼的举证责任和证据提交。', '民事诉讼法'),
    ('用人单位不配合申请工伤认定，我有哪些材料需要准备？', '工伤保险条例'),
    ('网站收集我的个人信息，没有告知处理目的和保存期限。', '个人信息保护法'),
])
def test_actual_new_selector_retrieves_colloquial_domains(library, message, law):
    from app.retrieval.consultation import retrieve_expanded_statutes
    records = retrieve_expanded_statutes(library, message)
    assert any(item.law_short == law for item in records), [(item.ref, item.content[:40]) for item in records]


def test_no_match_does_not_force_arbitrary_articles(library):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert retrieve_expanded_statutes(library, '你好，谢谢，晚饭吃什么？') == []


def test_configured_missing_library_fails_instead_of_core_fallback(tmp_path):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': tmp_path / 'missing.db'})
    with pytest.raises(DataIntegrityError):
        asyncio.run(pipeline.consult(message='请解释个人信息保护法第十三条'))


def test_unverified_library_is_rejected(library, tmp_path):
    from app.retrieval.consultation import retrieve_expanded_statutes
    import shutil
    bad = tmp_path / 'bad.db'; shutil.copyfile(library, bad)
    with sqlite3.connect(bad) as c:
        c.execute("UPDATE metadata SET value='true' WHERE key='placeholder_data'")
    with pytest.raises(DataIntegrityError):
        retrieve_expanded_statutes(bad, '保险合同免责条款')


@pytest.mark.parametrize('message', [
    '刑法第一百三十三条之一规定了什么？',
    '不是保险理赔纠纷，我想问公司法中股东查阅会计凭证的权利。',
])
def test_missing_named_law_never_returns_another_laws_same_article(library, message):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert retrieve_expanded_statutes(library, message) == []


def test_negated_topic_does_not_select_its_law(library):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert all(item.law_short != '工伤保险条例' for item in retrieve_expanded_statutes(library, '我不是咨询工伤，单位没有支付加班工资怎么办？'))


def test_each_named_law_uses_its_own_article_number(library):
    from app.retrieval.consultation import retrieve_expanded_statutes
    records = retrieve_expanded_statutes(library, '保险法第二条和个人信息保护法第十三条分别是什么意思？')
    assert {r.ref for r in records} == {'保险法.第二条', '个人信息保护法.第十三条'}


def test_expanded_formal_plan_can_continue_without_upgrading_general_scope(tmp_path, library):
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={'law_library_db_path': library})
    first = asyncio.run(pipeline.consult(message='押金2000元，房东扣500元，理由是正常损耗，合同没有约定扣款。'))
    assert first.draft is not None
    assert any(item['basis_scope'] == 'general' for item in first.public_payload()['citations'])
    second = asyncio.run(pipeline.consult(message='接下来应该怎么和房东沟通？', session_id=first.session_id))
    assert second.public_payload()['reply']


@pytest.mark.parametrize('message,expected', [
    ('我准备起诉，想了解民事诉讼的举证责任和证据提交。', '民事诉讼法.第六十七条'),
    ('用人单位不配合申请工伤认定，我有哪些材料需要准备？', '工伤保险条例.第十八条'),
    ('小区物业服务合同约定的服务没做好，物业费争议怎么办？', '物业管理条例.第三十五条'),
])
def test_specific_relevant_article_not_only_law_name(library, message, expected):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert expected in {r.ref for r in retrieve_expanded_statutes(library, message)}


@pytest.mark.parametrize('message,expected', [
    ('最高人民法院关于适用《中华人民共和国民事诉讼法》的解释第一条规定了什么？', '民诉法司法解释.第一条'),
    ('最高人民法院关于适用《中华人民共和国保险法》若干问题的解释（二）第一条规定了什么？', '保险法司法解释（二）.第一条'),
])
def test_official_judicial_title_does_not_select_its_embedded_parent_law(library, message, expected):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert [r.ref for r in retrieve_expanded_statutes(library, message)] == [expected]


def test_missing_outer_judicial_title_cannot_fall_back_to_embedded_insurance_law(library):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert retrieve_expanded_statutes(library, '最高人民法院关于适用《中华人民共和国保险法》若干问题的解释（五）第一条规定了什么？') == []
    assert retrieve_expanded_statutes(library, '保险法司法解释（五）第一条规定了什么？') == []


@pytest.mark.parametrize('message,expected', [
    ('保险法第十七条是不是要求保险公司明确说明免责条款？', '保险法.第十七条'),
    ('不是保险法第二条而是个人信息保护法第十三条规定了什么？', '个人信息保护法.第十三条'),
])
def test_yes_no_question_and_same_clause_correction_are_not_dropped(library, message, expected):
    from app.retrieval.consultation import retrieve_expanded_statutes
    assert [r.ref for r in retrieve_expanded_statutes(library, message)] == [expected]
