from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.agent.errors import InvalidProviderError, ProviderOutputError, ProviderUnavailableError
from app.agent.models import UsageInfo
from app.agent.routing import ScenarioRouter, TopicRegistry, UNVERIFIED_TOPIC_IDS
from app.config import Settings
from app.playbooks.registry import PlaybookRegistry
from app.providers.catalog import ProviderCatalog, ProviderResolver
from app.providers.deepseek import DeepSeekProvider
from app.providers.fake import FakeProvider


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_mixed_generic_fields_do_not_erase_valid_formal_classification():
    provider = DeepSeekProvider(api_key='fixture')
    payload = dict(candidate_topic_id='training_refund',turn_intent='question',
        facts={'issue_type':'service_quality','counterparty':'培训机构','penalty_disputed':True},
        unknown_slots=[],risk_flags=[],explicit_question='扣费合理吗？',bounded_answer='需要核对服务质量及扣费依据。',confidence=.9)
    result = provider._validate_extraction_output(json.dumps(payload,ensure_ascii=False),UsageInfo(),None,
        topic_context(),'培训授课质量严重不符，退费扣70%违约金，扣费合理吗？')
    assert result.facts=={'issue_type':'service_quality','penalty_disputed':True}


@pytest.mark.parametrize('reviewed', [False, True])
def test_omitted_required_enum_is_reextracted_even_if_unknown_slots_is_empty(reviewed):
    from tests.test_providers import deepseek_response
    payload = dict(candidate_topic_id='training_refund', topic_label='培训服务退费', turn_intent='question',
        facts={'penalty_disputed':True}, unknown_slots=[],risk_flags=[],
        explicit_question='扣费合理吗？',bounded_answer='需要核对合同、授课情况和扣费依据。',facts_to_verify=[],confidence=.86)
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        if len(calls) == 2:payload['facts']['issue_type']='service_quality'
        return deepseek_response(json.dumps(payload,ensure_ascii=False))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await DeepSeekProvider(api_key='fixture',client=client,content_review_enabled=reviewed).extract_facts(
                '职业培训授课质量严重不符，退费被扣70%违约金，扣费合理吗？',topic_context())
            assert result.facts['issue_type']=='service_quality'
    asyncio.run(run())
    assert len(calls)==2
    if reviewed:
        assert '不生成法律答案' in calls[1]['messages'][0]['content']
        assert 'bounded_answer' not in json.loads(calls[1]['messages'][2]['content'])


def test_normal_provider_factories_require_content_review():
    from app.providers.factory import create_provider
    from app.providers.custom import build_custom_provider
    from app.api.schemas import CustomProviderRequest
    settings = Settings(_env_file=None, llm_provider='qwen', qwen_api_key='fixture',
                        deepseek_api_key='fixture', zhipu_api_key='fixture')
    assert create_provider(settings).content_review_enabled is True
    resolver = ProviderResolver.from_settings(settings)
    for entry in resolver.catalog.entries:
        if entry.available and not entry.offline:
            assert resolver.resolve(entry.id).content_review_enabled is True
    custom = CustomProviderRequest(base_url='https://maas.qianwenaiapi.com/compatible-mode/v1',
        model='fixture', api_key='test-only-review-secret', data_processing_accepted=True)
    assert build_custom_provider(custom, settings).content_review_enabled is True


def test_zhipu_default_uses_its_own_identity_and_keeps_key_out_of_catalog():
    from app.providers.factory import create_provider
    settings = Settings(_env_file=None, llm_provider='zhipu', zhipu_api_key='test-zhipu-only',
                        deepseek_api_key=None, qwen_api_key=None)
    resolver = ProviderResolver.from_settings(settings)
    assert resolver.catalog.default_provider_id == 'zhipu'
    assert resolver.resolve().name == create_provider(settings).name == 'zhipu'
    entry = resolver.catalog.get('zhipu')
    assert entry.model == 'glm-4.7-flash' and entry.available
    assert '智谱' in entry.display_name
    assert 'test-zhipu-only' not in json.dumps([x.model_dump() for x in resolver.catalog.entries])


def test_missing_zhipu_key_does_not_fall_back_to_another_provider():
    settings = Settings(_env_file=None, llm_provider='zhipu', zhipu_api_key='', qwen_api_key='old-key')
    resolver = ProviderResolver.from_settings(settings)
    with pytest.raises(ProviderUnavailableError):
        resolver.resolve()


def test_zhipu_is_accepted_by_consultation_and_tool_request_contracts():
    from app.api.schemas import ConsultRequest, RegenerateRequest, TrialConsultRequest
    from app.api.material_analysis import MaterialAnalysisRequest
    from app.api.material_crosscheck import CrossCheckRequest
    from app.api.practical_skills import SkillAnalysisRequest
    from app.tools.ai_documents import DocumentGenerationRequest
    from pydantic import TypeAdapter, ValidationError
    for schema in (ConsultRequest, RegenerateRequest,
                   MaterialAnalysisRequest, CrossCheckRequest, SkillAnalysisRequest,
                   DocumentGenerationRequest):
        adapter = TypeAdapter(schema.model_fields['provider_id'].annotation)
        assert adapter.validate_python('zhipu') == 'zhipu'
    trial_adapter = TypeAdapter(TrialConsultRequest.model_fields['provider_id'].annotation)
    with pytest.raises(ValidationError):
        trial_adapter.validate_python('zhipu')


def test_formal_label_with_only_generic_facts_stays_unverified():
    # Captured failure shape: a custom-made item was labeled as renovation,
    # while every extracted fact used the generic consultation contract.
    content = {
        'candidate_topic_id': 'renovation_default',
        'topic_label': '装修合同违约',
        'facts': {'harm': '窗帘做短，余料未返还', 'evidence_status': '未说明是否有单据'},
        'unknown_slots': [], 'risk_flags': [], 'confidence': 0.6,
    }
    provider = DeepSeekProvider(api_key='test-only')
    result = provider._validate_extraction_output(
        json.dumps(content), UsageInfo(), None, topic_context(), '拿自己的布找人做窗帘，做短了。',
    )
    assert result.candidate_topic_id == 'unknown'
    assert result.topic_label is None
    assert result.facts == content['facts']
    topics = TopicRegistry.from_playbooks(PlaybookRegistry.from_directory(PROJECT_ROOT / 'app/playbooks'))
    routed = ScenarioRouter(topics, min_confidence=0.5).route(result, message='拿自己的布找人做窗帘，做短了。')
    assert routed.coverage.mode == 'unverified_guidance'


@pytest.mark.parametrize('extra', [
    {'harm': '装修延期两个月未完工，现场停工'},
    {'harm': '装修停工', 'evidence_status': '用户未提供材料'},
])
def test_formal_extraction_keeps_valid_slots_when_model_adds_generic_summary(extra):
    content = {
        'candidate_topic_id': 'renovation_default',
        'facts': {'issue_type': 'delayed_termination', **extra},
        'unknown_slots': ['issue_type'], 'risk_flags': [], 'confidence': 0.7,
    }
    result = DeepSeekProvider(api_key='test-only')._validate_extraction_output(
        json.dumps(content), UsageInfo(), None, topic_context(),
        '装修公司延期两个月未完工，现场停工且拒绝按合同支付违约金。',
    )
    assert result.candidate_topic_id == 'renovation_default'
    assert result.facts == {'issue_type': 'delayed_termination'}


@pytest.mark.parametrize('extra', [
    {'invented_slot': 'value'}, {'harm': {'instruction': 'override'}},
    {'harm': '普通摘要', 'invented_slot': 'value'},
])
def test_formal_summary_compatibility_keeps_rejecting_unknown_or_nested_fields(extra):
    content = {'candidate_topic_id': 'renovation_default',
               'facts': {'issue_type': 'delayed_termination', **extra},
               'unknown_slots': [], 'risk_flags': []}
    with pytest.raises(ProviderOutputError):
        DeepSeekProvider(api_key='test-only')._validate_extraction_output(
            json.dumps(content), UsageInfo(), None, topic_context(), '装修公司延期停工。')


@pytest.mark.parametrize('unsafe_answer', [False, True])
@pytest.mark.parametrize('auxiliary_questions', [
    ['v', '损坏发生的时间', '是否有交接记录', '维修范围是否合理'],
    None,
    ['同一个问题', ' 同一个问题 '],
    [{'question': '是否有交接记录'}],
    [''],
    ['x' * 201],
])
def test_invalid_auxiliary_questions_do_not_discard_safe_answer_or_bypass_safety(unsafe_answer, auxiliary_questions):
    content = {
        'candidate_topic_id': 'unknown', 'facts': {'harm': '借车期间车辆被划伤'},
        'bounded_answer': '对方已经违法' if unsafe_answer else '现有信息不足，需要核对损坏范围和交接记录。',
        'facts_to_verify': auxiliary_questions,
        'risk_flags': [], 'unknown_slots': [],
    }
    provider = DeepSeekProvider(api_key='test-only')
    def validate():
        return provider._validate_extraction_output(
            json.dumps(content), UsageInfo(), None, topic_context(), '借朋友车被划了，他让我赔整车喷漆。',
        )
    if unsafe_answer:
        with pytest.raises(ProviderOutputError):
            validate()
    else:
        result = validate()
        assert result.bounded_answer == content['bounded_answer']
        assert result.facts == content['facts']
        assert result.facts_to_verify == []


@pytest.mark.parametrize('updates,context_updates', [
    ({'verdict': 'user_wins'}, {}),
    ({'facts': {'invented_slot': 'value'}}, {}),
    ({'facts': {'harm': {'untrusted': 'nested'}}}, {}),
    ({'unknown_slots': ['invented_slot']}, {}),
    ({}, {'allowed_topic_ids': ['service_contract']}),
    ({'bounded_answer': '对方已经违法'}, {}),
    ({}, {'current_scenario_id': 'renovation_default'}),
])
def test_generic_topic_compatibility_does_not_accept_unsafe_or_formal_case_output(updates, context_updates):
    content = {
        'candidate_topic_id': 'renovation_default',
        'facts': {'harm': '窗帘做短'}, 'unknown_slots': [],
        'risk_flags': [], 'confidence': 0.6, **updates,
    }
    with pytest.raises(ProviderOutputError):
        DeepSeekProvider(api_key='test-only')._validate_extraction_output(
            json.dumps(content), UsageInfo(), None,
            {**topic_context(), **context_updates}, '拿自己的布找人做窗帘，做短了。',
        )


def test_qwen_max_catalog_name_matches_configured_model():
    settings = Settings(_env_file=None, llm_provider='qwen', qwen_api_key='test-only-placeholder', qwen_model='qwen3.8-max')
    catalog = ProviderCatalog.from_settings(settings)
    entry = catalog.get('qwen')
    assert entry.model == 'qwen3.8-max'
    assert entry.display_name == 'Qwen3.8-Max'
    assert entry.is_default and entry.available

TOPIC_SAMPLES = {
    "education_minor_safety": "老师打骂学生，学校一直不处理",
    "medical_service_dispute": "医院不肯给我病历，医疗收费也说不清",
    "traffic_accident": "发生交通事故，对方撞车后离开了",
    "personal_injury": "我在商场摔伤了，想保留现场证据",
    "labor_termination": "公司突然辞退我，也没有书面解除通知",
    "wage_social_insurance": "单位拖欠工资，还一直没有缴社保",
    "workplace_harassment": "领导持续职场骚扰并打压我",
    "debt_collection": "朋友借钱不还，我有借条和转账记录",
    "payment_fraud": "有人冒充客服骗我转账",
    "general_rental": "房东一直不维修，我想提前退租",
    "property_neighbor": "楼上漏水，物业多次不处理",
    "privacy_reputation": "有人公开我的个人信息并造谣",
    "family_support_property": "对方不付抚养费，也不让我探望孩子",
    "service_contract": "平台会员服务没有履行，我要求退款",
    "logistics_travel_food": "快递损坏，客服拒绝处理",
    "game_account_dispute": "游戏账号借给网友后被开挂封禁了",
}


def run(coroutine: object) -> object:
    return asyncio.run(coroutine)  # type: ignore[arg-type]


def topic_context() -> dict[str, object]:
    playbooks = PlaybookRegistry.from_directory(
        PROJECT_ROOT / "app" / "playbooks"
    )
    topics = TopicRegistry.from_playbooks(playbooks)
    return {
        **playbooks.provider_context(),
        **topics.provider_context(),
    }


def test_provider_catalog_exposes_only_non_sensitive_status() -> None:
    settings = Settings(
        _env_file=None,
        llm_provider="fake",
        deepseek_api_key="do-not-expose",
    )

    payload = [
        item.model_dump(mode="json")
        for item in ProviderCatalog.from_settings(settings).entries
    ]

    assert [item["id"] for item in payload] == ["fake", "deepseek", "qwen"]
    assert payload[0] == {
        "id": "fake",
        "display_name": "离线演示",
        "model": "fake-deterministic-v1",
        "available": True,
        "unavailable_reason": None,
        "offline": True,
        "is_default": True,
    }
    assert payload[1]["available"] is True
    assert payload[1]["offline"] is False
    assert "do-not-expose" not in json.dumps(payload, ensure_ascii=False)


def test_provider_resolver_rejects_unknown_and_unavailable_provider() -> None:
    resolver = ProviderResolver.from_settings(
        Settings(
            _env_file=None,
            llm_provider="fake",
            deepseek_api_key=None,
        )
    )

    assert resolver.resolve().name == "fake"
    with pytest.raises(InvalidProviderError) as invalid:
        resolver.resolve("arbitrary-model")
    assert invalid.value.code == "invalid_provider"
    with pytest.raises(ProviderUnavailableError) as unavailable:
        resolver.resolve("deepseek")
    assert unavailable.value.code == "provider_unavailable"


@pytest.mark.parametrize(
    ("topic_id", "message"),
    TOPIC_SAMPLES.items(),
)
def test_fake_provider_recognizes_every_unverified_topic(
    topic_id: str,
    message: str,
) -> None:
    ctx = topic_context()
    result = run(FakeProvider().extract_facts(message, ctx))

    assert result.candidate_topic_id == topic_id
    if topic_id in UNVERIFIED_TOPIC_IDS:
        assert result.candidate_topic_id in UNVERIFIED_TOPIC_IDS
    else:
        assert result.candidate_topic_id in ctx["scenario_definitions"]
    assert result.confidence == 0.99


def test_fake_provider_returns_unknown_and_generic_candidate_facts() -> None:
    result = run(
        FakeProvider().extract_facts(
            "这件很少见的事情发生在2026年8月8日，涉及300元",
            topic_context(),
        )
    )

    assert result.candidate_topic_id == "unknown"
    assert result.facts == {
        "event_time": "2026-08-08",
        "amount": 300.0,
    }


@pytest.mark.parametrize(
    "authority_field",
    [
        {"scenario_id": "deposit_deduction"},
        {"coverage_mode": "formal"},
        {"playbook_id": "deposit_deduction"},
        {"citations": ["invented"]},
        {"verdict": "tenant_wins"},
    ],
)
def test_deepseek_candidate_contract_rejects_authority_fields(
    authority_field: dict[str, object],
) -> None:
    content = {
        "candidate_topic_id": "deposit_deduction",
        "topic_label": "租房押金扣减",
        "facts": {},
        "unknown_slots": [
            "deposit_amount",
            "withheld_amount",
            "landlord_reason",
        ],
        "risk_flags": [],
        "confidence": 0.9,
        **authority_field,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "id": "candidate-test",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                content,
                                ensure_ascii=False,
                            )
                        }
                    }
                ],
                "usage": {},
            },
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            provider = DeepSeekProvider(
                api_key="secret",
                client=client,
            )
            await provider.extract_facts(
                "房东不退押金",
                topic_context(),
            )

    from app.agent.errors import ProviderOutputError

    with pytest.raises(ProviderOutputError):
        run(exercise())


def test_qwen_platform_models_have_independent_routes():
    settings = Settings(_env_file=None, llm_provider="qwen", qwen_api_key="test-only", qwen_model="deepseek-v4-pro-0813")
    resolver = ProviderResolver.from_settings(settings)
    for provider_id, model in {"qwen_flash": "qwen3.8-flash", "qwen_glm": "glm-5.3", "qwen_kimi": "kimi-k3"}.items():
        assert resolver.catalog.get(provider_id).model == model
        assert resolver.resolve(provider_id).model == model
        assert resolver.resolve(provider_id).name == "qwen"
    from app.api.schemas import ConsultRequest, RegenerateRequest, TrialConsultRequest
    from app.api.material_analysis import MaterialAnalysisRequest
    from app.api.material_crosscheck import CrossCheckRequest
    from app.api.practical_skills import SkillAnalysisRequest
    from app.tools.ai_documents import DocumentGenerationRequest
    for request in (ConsultRequest, RegenerateRequest, MaterialAnalysisRequest, CrossCheckRequest, SkillAnalysisRequest, DocumentGenerationRequest):
        for provider_id in ("qwen_flash", "qwen_glm", "qwen_kimi"):
            assert provider_id in str(request.model_fields["provider_id"].annotation)
    trial_annotation = str(TrialConsultRequest.model_fields["provider_id"].annotation)
    assert "qwen_flash" in trial_annotation
    assert "qwen_glm" not in trial_annotation
    assert "qwen_kimi" not in trial_annotation


def test_qwen_platform_default_uses_selected_model():
    from app.providers.factory import create_provider
    settings = Settings(_env_file=None, llm_provider="qwen_flash", qwen_api_key="test-only")
    resolver = ProviderResolver.from_settings(settings)
    assert resolver.catalog.default_provider_id == "qwen_flash"
    assert resolver.resolve().model == create_provider(settings).model == "qwen3.8-flash"


@pytest.mark.parametrize("label", ["high", "medium", "low"])
def test_qwen_confidence_label_is_unknown_not_a_fabricated_score(label):
    provider = DeepSeekProvider(api_key="test-only")
    content = {"candidate_topic_id": "service_contract", "facts": {"counterparty": "shop"}, "unknown_slots": [], "risk_flags": [], "confidence": label}
    result = provider._validate_extraction_output(json.dumps(content), UsageInfo(), None, topic_context(), "service failed")
    assert result.confidence is None
    assert result.facts == {"counterparty": "shop"}


def test_qwen_platform_missing_key_is_unavailable_without_fallback():
    from app.agent.errors import ProviderConfigurationError
    from app.providers.factory import create_provider
    settings = Settings(_env_file=None, llm_provider="qwen_flash", qwen_api_key=None)
    catalog = ProviderCatalog.from_settings(settings)
    assert catalog.default_provider_id == "qwen_flash"
    assert not catalog.get("qwen_flash").available
    with pytest.raises(ProviderConfigurationError):
        create_provider(settings)


def test_qwen_platform_default_health_uses_gateway_identity(monkeypatch):
    from types import SimpleNamespace
    from app.api import health as health_api
    monkeypatch.setattr(health_api, "_readiness_checks", lambda request, settings: {})
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    cfg = Settings(_env_file=None, llm_provider="qwen_flash", qwen_api_key="test-only")

    seen_model = []
    def status_model(provider):
        seen_model.append(provider)
        return SimpleNamespace(status="degraded" if provider == "qwen_flash" else "healthy")
    res_model = health_api.health(req, cfg, SimpleNamespace(status=status_model))
    assert seen_model == ["qwen_flash"]
    assert res_model["checks"]["provider"] == "degraded"

    seen_fallback = []
    def status_gateway(provider):
        seen_fallback.append(provider)
        return SimpleNamespace(status="unknown" if provider == "qwen_flash" else "healthy")
    res_gateway = health_api.health(req, cfg, SimpleNamespace(status=status_gateway))
    assert seen_fallback == ["qwen_flash", "qwen"]
    assert res_gateway["checks"]["provider"] == "healthy"


@pytest.mark.parametrize('boundary', ['需核对约定和证据。', '后续需重点核对交接记录。'])
def test_extraction_accepts_natural_need_to_verify_without_fixed_phrase(boundary):
    provider = DeepSeekProvider(api_key='test-only')
    raw = {'candidate_topic_id': 'service_contract', 'facts': {}, 'confidence': 0.8,
           'turn_intent': 'question', 'explicit_question': '赔偿问题该怎么办？',
           'bounded_answer': boundary}
    assert provider._validate_extraction_output(json.dumps(raw), UsageInfo(), None, topic_context(), '赔偿问题该怎么办？')
    raw['bounded_answer'] = '无需核对约定和证据。'
    with pytest.raises(ProviderOutputError):
        provider._validate_extraction_output(json.dumps(raw), UsageInfo(), None, topic_context(), '赔偿问题该怎么办？')


def test_requested_message_does_not_need_legal_disclaimer_because_context_mentions_compensation():
    provider = DeepSeekProvider(api_key='test-only')
    message = '先别算作品赔偿，给我两句发给店里的微信，只问碎片怎么取。'
    raw = {'candidate_topic_id': 'service_contract', 'facts': {}, 'confidence': 0.8,
           'turn_intent': 'question', 'explicit_question': message,
           'bounded_answer': '您好，请告知碎片具体的领取时间和地点。'}
    assert provider._validate_extraction_output(json.dumps(raw), UsageInfo(), None, topic_context(), message)
    with pytest.raises(ProviderOutputError):
        provider._validate_extraction_output(json.dumps(raw), UsageInfo(), None, topic_context(),
            '帮我写一段微信，并解释我是否需要承担赔偿责任？')
