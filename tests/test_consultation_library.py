"""Expanded articles must reach the actual consultation grounding boundary."""
import asyncio
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from app.agent.errors import DataIntegrityError
from app.retrieval.machine_release import install_machine_bundle
from tests.test_pipeline import make_pipeline


@pytest.fixture(scope='module')
def library(tmp_path_factory):
    output = tmp_path_factory.mktemp('consultation-library') / 'expanded.db'
    install_machine_bundle(Path('data/legal_library/2026-10-25'), output, as_of=date(2026, 10, 25))
    return output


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
