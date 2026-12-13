"""Grounded material analysis: real compatible transport plus isolated API."""
import asyncio
import copy
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.errors import ProviderOutputError
from app.agent.models import UsageInfo
from app.main import create_app
from app.providers.fake import FakeProvider
from app.providers.qwen import QwenProvider
from app.providers.material_analysis import MaterialAnalysisComposition, validate_material_analysis
from app.tools.ai_materials import prepare_material_analysis, build_analysis_response
from tests.test_pipeline import make_pipeline
from tests.test_providers import deepseek_response

TEXT = '租赁约定押金3200元，退房核对后返还。\n李四已交接房屋，张三说必须扣500元，否则押金不退。\n李四要求说明扣款依据，张三尚未提供维修凭据。'


def source(text=TEXT):
    return [dict(source_id='pasted-text', attachment_id=None, name='粘贴的材料', origin='pasted_text', text=text)]


def prose(packet):
    s = packet.sources[0]
    return dict(summary='材料涉及押金返还及扣款依据的分歧，需核对交接与付款原件。',
        sources=[dict(source_id=s.source_id, title='押金约定与交接沟通记录', purpose='拟证明押金约定、交接情况及扣款理由，需对照原件核实。', paragraphs=[1])],
        findings=[dict(source_id=s.source_id, paragraph=2, kind='dispute', title='扣款理由和依据尚待说明',
            explanation='材料记载双方对押金扣款存在分歧，现有内容不足以确认扣款责任。',
            question='是否有交接照片、费用凭据及双方确认记录？', suggestion='请对方书面列明扣款事项及凭据，并保存交接和沟通原件。', statute_refs=[])],
        next_steps=['核对付款凭证和退房交接材料，再补充对方的具体扣款依据。'])


def task(kind='materials'):
    return prepare_material_analysis(source(), task=kind)


def test_material_retry_identifies_invalid_finding_locator_without_echoing_it():
    packet, _ = task()
    invalid = prose(packet)
    invalid['findings'][0]['source_id'] = 'untrusted-model-value'
    with pytest.raises(ProviderOutputError) as err:
        validate_material_analysis(json.dumps(invalid), packet)
    assert 'source_id' in err.value.retry_hint and 'paragraph' in err.value.retry_hint
    assert 'untrusted-model-value' not in err.value.retry_hint


def test_complete_multisection_material_may_reference_all_22_real_paragraphs():
    text = '\n'.join(f'材料原文段落{i}：付款凭证或交接沟通，待核对原件。' for i in range(1,23))
    packet, local = prepare_material_analysis(source(text), task='materials')
    raw = prose(packet)
    raw['sources'][0]['paragraphs'] = list(range(1,23))
    result = validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)
    assert result.sources[0].paragraphs == list(range(1,23))
    response = build_analysis_response(local,MaterialAnalysisComposition(**raw),packet)
    assert response['evidence_outline'][0]['description'] == raw['sources'][0]['purpose']


def test_outline_numbering_and_positive_amount_separator_are_not_fabricated_facts():
    packet,_=prepare_material_analysis(source('押金3200元，提出500元清洁费和1200元维修费。\n应核对原始凭证。'),task='materials')
    raw=prose(packet)
    raw['summary']='材料整理：1. 押金3200元；2. 对方提出500元清洁费+1200元维修费；3. 费用依据待核对。'
    assert validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet).summary==raw['summary']


def test_material_retry_requests_removing_inline_numbering_without_changing_original_values():
    packet, _ = task()
    raw = prose(packet)
    raw['findings'][0]['suggestion'] = '1. 核对交接记录。2. 保存沟通原文。'
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 2 and '清单序号' in body['messages'][-1]['content']:
            raw['findings'][0]['suggestion'] = '核对交接记录，并保存沟通原文。'
        return deepseek_response(json.dumps(raw, ensure_ascii=False))

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = QwenProvider(api_key='fixture', client=client, content_review_enabled=False)
            return await provider.analyze_materials(packet)

    result = asyncio.run(exercise())
    assert len(calls) == 2
    assert result.findings[0].suggestion == '核对交接记录，并保存沟通原文。'


@pytest.mark.parametrize('text', ['应退1元。','实际损失为3.5元。','应于8月21日退款。','应退-1200元。'])
def test_number_format_normalization_does_not_accept_new_values(text):
    packet,_=prepare_material_analysis(source('2026年8月14日交接，约定7日内退款，争议费用1200元。\n原始凭证待核对。'),task='materials')
    raw=prose(packet);raw['summary']=text
    with pytest.raises(ProviderOutputError):validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)


@pytest.mark.parametrize('indices', [list(range(1,24)), list(range(1,23))+[22]])
def test_long_source_references_still_reject_unknown_or_duplicate_paragraphs(indices):
    packet,_=prepare_material_analysis(source('\n'.join(['原始材料。']*22)),task='materials')
    raw=prose(packet); raw['sources'][0]['paragraphs']=indices
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)


def test_date_computed_from_contract_duration_is_not_an_original_fact():
    packet,_=prepare_material_analysis(source('2026年8月14日交接，约定7日内退款。\n截至2026年8月26日尚未退款。'),task='materials')
    raw=prose(packet);raw['findings'][0]['explanation']='合同退款期限为8月21日。'
    with pytest.raises(ProviderOutputError):
        validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)


def test_provider_omits_one_unverified_numeric_finding_with_visible_warning():
    async def run():
        packet,_=task();raw=prose(packet)
        invalid=copy.deepcopy(raw['findings'][0])
        invalid['explanation']='应于8月21日退款。'
        raw['findings'].append(invalid)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:deepseek_response(json.dumps(raw,ensure_ascii=False)))) as client:
            provider=QwenProvider(api_key='fixture',model='fixture',client=client)
            result=await provider.analyze_materials(packet)
        assert len(result.findings)==1
        assert '已整项省略' in result.summary and '并非完整审查' in result.summary
        assert '21' not in result.model_dump_json()
        assert result.usage.total_tokens>0
    asyncio.run(run())


def test_reviewed_analysis_repairs_numeric_finding_instead_of_omitting_it():
    packet, _ = task('contracts'); raw = prose(packet)
    invalid = copy.deepcopy(raw['findings'][0]); invalid['explanation'] = '原文提出维修费五百元，费用是否实际发生待核对。'
    raw['findings'].append(invalid); calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        if len(calls) == 2: raw['findings'][1]['explanation'] = '原文提出维修费500元，费用是否实际发生待核对。'
        return deepseek_response(json.dumps(raw, ensure_ascii=False))
    class Provider(QwenProvider):
        async def _review_candidate(self, task, packet, candidate, measured_usage):
            assert len(candidate.findings) == 2
            assert '500元' in candidate.findings[1].explanation
            return candidate
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await Provider(api_key='fixture', client=client, content_review_enabled=True).analyze_materials(packet)
            assert '省略' not in result.summary
    asyncio.run(run())
    assert len(calls) == 2


@pytest.mark.parametrize('bad', ['应退9999元。','保证胜诉，应退9999元。','根据虚构押金法，应退9999元。'])
def test_provider_does_not_turn_entirely_unverified_output_into_success(bad):
    async def run():
        packet,_=task();raw=prose(packet);raw['findings'][0]['explanation']=bad
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:deepseek_response(json.dumps(raw,ensure_ascii=False)))) as client:
            provider=QwenProvider(api_key='fixture',model='fixture',client=client)
            with pytest.raises(ProviderOutputError) as exc:
                await provider.analyze_materials(packet)
            assert exc.value.usage.total_tokens>0
    asyncio.run(run())


def test_assembly_has_useful_outline_and_exact_original_location():
    packet, local = task()
    composition = MaterialAnalysisComposition(**prose(packet), usage=UsageInfo(input_tokens=8, output_tokens=9))
    result = build_analysis_response(local, composition, packet)
    assert result['mode'] == 'local_review' and result['analysis_mode'] == 'ai'
    assert result['evidence_outline'][0]['name'] == '押金约定与交接沟通记录'
    assert result['evidence_outline'][0]['description'].startswith('拟证明押金')
    assert result['sources'][0]['paragraphs'][1]['text'] == result['findings'][0]['quote']
    assert result['findings'][0]['statutes'] == []
    assert '关键词' not in result['notice']


def test_contract_detects_non_keyword_dispute_and_preserves_legacy_shape():
    packet, local = task('contracts')
    result = build_analysis_response(local, MaterialAnalysisComposition(**prose(packet)), packet)
    finding = result['sources'][0]['findings'][0]
    assert finding['issue'] == '扣款理由和依据尚待说明'
    assert finding['paragraph'] == 2 and '必须扣500元' in finding['quote']
    assert finding['explanation'] and finding['suggestion'] and finding['question']


@pytest.mark.parametrize('mutation', ['unknown_source','bad_paragraph','missing_source','duplicate_source','invented_law','invented_amount','html','url','secret','guarantee','extra_key'])
def test_reject_ungrounded_or_unsafe_model_content(mutation):
    packet,_=task(); raw=prose(packet)
    if mutation=='unknown_source':raw['findings'][0]['source_id']='another'
    if mutation=='bad_paragraph':raw['findings'][0]['paragraph']=99
    if mutation=='missing_source':raw['sources']=[]
    if mutation=='duplicate_source':raw['sources']*=2
    if mutation=='invented_law':raw['findings'][0]['statute_refs']=['民法典.第九百九十九条']
    if mutation=='invented_amount':raw['summary']='应当退还9999元。'
    if mutation=='html':raw['summary']='<script>alert(1)</script>'
    if mutation=='url':raw['summary']='访问https://example.test'
    if mutation=='secret':raw['summary']='sk-secretfixture12345678901234567890'
    if mutation=='guarantee':raw['summary']='保证胜诉。'
    if mutation=='extra_key':raw['verdict']='胜诉'
    with pytest.raises(ProviderOutputError):validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)


def test_trusted_statute_is_hydrated_only_from_packet():
    law=dict(ref='住房租赁条例.第十条',law_name='住房租赁条例',article_no='第十条',content='押金返还约定。',source_url='https://xzfg.moj.gov.cn/front/law/detail?LawID=1774',effective_date='2025-09-15')
    packet,local=prepare_material_analysis(source(),task='contracts',statutes=[law])
    raw=prose(packet);raw['findings'][0]['statute_refs']=[law['ref']]
    result=build_analysis_response(local,MaterialAnalysisComposition(**raw),packet)
    assert result['sources'][0]['findings'][0]['statutes']==[law]


def test_excess_finding_citations_report_actionable_limit_without_echoing_content():
    from pathlib import Path
    from app.retrieval.schema import load_seed_bundle
    laws = [
        {'ref': f'{s.law_short}.{s.article_no}', **json.loads(s.model_dump_json())}
        for s in load_seed_bundle(Path('data/seed_statutes.yaml')).statutes[:4]
    ]
    fields = ('ref', 'law_name', 'article_no', 'content', 'source_url', 'effective_date')
    packet, _ = prepare_material_analysis(source(), task='contracts', statutes=[
        {k: s[k] for k in fields} for s in laws])
    raw = prose(packet)
    raw['findings'][0]['statute_refs'] = [s['ref'] for s in laws]
    with pytest.raises(ProviderOutputError) as exc:
        validate_material_analysis(json.dumps(raw, ensure_ascii=False), packet)
    assert str(exc.value) == '单项法条引用超过3条，请保留直接支持该项分析的依据后重新生成完整稿件'


@pytest.mark.parametrize('text',['根据《虚构押金管理法》第九十九条，对方应提供扣款依据。','根据虚构押金管理法，对方应提供扣款依据。','民法典规定应退还押金。',
    '依据虚构押金条例规定，对方应提供扣款依据。','依据消费者权益保护法规定，请保留付款记录。',
    '按照虚构押金条例的要求，对方应提供扣款依据。'])
def test_inline_invented_legal_citations_cannot_bypass_ref_validation(text):
    packet,_=task();raw=prose(packet);raw['findings'][0]['explanation']=text
    with pytest.raises(ProviderOutputError):validate_material_analysis(json.dumps(raw,ensure_ascii=False),packet)


def test_sensitive_filename_never_enters_model_packet():
    from fastapi import HTTPException
    sources=source();sources[0]['name']='sk-secretfixture12345678901234567890.txt'
    with pytest.raises(HTTPException) as exc:prepare_material_analysis(sources,task='materials')
    assert exc.value.status_code==422 and 'sk-secret' not in str(exc.value.detail)


def test_qwen_sends_one_structured_request_and_preserves_usage_on_rejection():
    async def run():
        packet,_=task();calls=[];state={'bad':False}
        def respond(req):
            calls.append(json.loads(req.content));raw=prose(packet)
            if state['bad']:raw['findings'][0]['paragraph']=999
            return deepseek_response(json.dumps(raw,ensure_ascii=False))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider=QwenProvider(api_key='fixture-key',model='qwen-fixture',base_url='https://maas.qianwenaiapi.com/compatible-mode/v1',client=client)
            result=await provider.analyze_materials(packet)
            assert result.usage.total_tokens>0 and len(calls)==1
            assert calls[0]['response_format']=={'type':'json_object'}
            assert calls[0]['enable_thinking'] is False
            state['bad']=True
            with pytest.raises(ProviderOutputError) as exc:await provider.analyze_materials(packet)
            assert exc.value.usage.total_tokens>0
    asyncio.run(run())


def test_material_retry_uses_its_own_schema_not_crosscheck_labels():
    async def run():
        original, _ = task()
        calls = []
        def respond(req):
            body = json.loads(req.content); calls.append(body)
            raw = prose(original)
            if len(calls) == 1:
                raw['findings'][0]['paragraph'] = 999
            elif '单份线索应为gap' in body['messages'][-1]['content']:
                raw['findings'][0]['kind'] = 'gap'
            return deepseek_response(json.dumps(raw, ensure_ascii=False))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result = await QwenProvider(api_key='fixture', model='fixture', client=client).analyze_materials(original)
        assert result.findings[0].kind == 'dispute'
        assert len(calls) == 2
    asyncio.run(run())


class AnalysisProvider(FakeProvider):
    name='qwen';model='fixture-material-analysis'
    calls=[]
    async def analyze_materials(self,packet,**kwargs):
        self.calls.append(packet)
        return MaterialAnalysisComposition(**prose(packet),usage=UsageInfo(input_tokens=8,output_tokens=9))


@pytest.mark.parametrize('kind',['materials','contracts'])
def test_ai_api_uses_current_provider_and_never_mutates_consultation(tmp_path,kind):
    pipeline,store=make_pipeline(tmp_path);provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post(f'/api/tools/{kind}/analyze',json={'text':TEXT,'focus':'核对押金扣款依据'})
        assert response.status_code==200,response.text
        result=response.json()
        assert result['analysis_mode']=='ai' and result['provider_id']=='qwen' and result['usage']['total_tokens']==17
        assert len(provider.calls)==1 and provider.calls[0].focus=='核对押金扣款依据'
        assert 'no-store' in response.headers['cache-control']
        assert client.get('/api/sessions').json()['sessions']==[]


def test_material_api_passes_maintained_core_law_text_to_provider(tmp_path):
    pipeline, _ = make_pipeline(tmp_path); provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post('/api/tools/contracts/analyze',json={'text':TEXT,'focus':'核对民法典第五百八十五条'})
    assert response.status_code==200
    assert [s.ref for s in provider.calls[0].statutes] == ['民法典.第五百八十五条']
    assert '违约金' in provider.calls[0].statutes[0].content
    assert '未向AI提供法条' not in response.json().get('law_notice','')


def test_offline_never_silently_falls_back_to_rule_review(tmp_path):
    pipeline,_=make_pipeline(tmp_path)
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        response=client.post('/api/tools/materials/analyze',json={'text':TEXT})
        assert response.status_code==503
        assert response.json()['detail']['code']=='provider_unavailable'
        assert client.post('/api/tools/materials/review',json={'text':TEXT}).status_code==200


@pytest.mark.parametrize('body',[{'text':' '},{'text':TEXT,'attachment_ids':['e3f9d297-8028-4451-98bf-3a43bb104686']},
    {'text':TEXT,'focus':'x'*501},{'text':'sk-secretfixture12345678901234567890'},
    {'text':TEXT,'provider_id':'unknown'}])
def test_invalid_inputs_never_call_provider(tmp_path,body):
    pipeline,_=make_pipeline(tmp_path);provider=AnalysisProvider();provider.calls=[];pipeline.provider=provider
    with TestClient(create_app(pipeline.settings,pipeline=pipeline)) as client:
        assert client.post('/api/tools/materials/analyze',json=body).status_code==422
    assert not provider.calls
