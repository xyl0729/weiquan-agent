import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.agent.errors import InvalidProviderError, ProviderConfigurationError
from app.config import Settings
from app.deps import get_provider_health_service
from app.main import create_app
from app.privacy.policy import load_privacy_policy
from app.providers.catalog import ProviderResolver
from app.providers.deepseek import DeepSeekProvider
from app.providers.custom import build_custom_provider
from app.api.schemas import CustomProviderRequest


@pytest.mark.parametrize("field", ["llm_provider", "llm_fallback_providers", "content_review_provider"])
def test_production_rejects_undisclosed_provider_configuration(field):
    with pytest.raises(ValidationError, match="未在隐私政策披露"):
        Settings(_env_file=None, deployment_mode="production", **{field: "zhipu"})

    settings = Settings(_env_file=None, llm_provider="deepseek").model_copy(
        update={"deployment_mode": "production", field: "zhipu"},
    )
    with pytest.raises(ProviderConfigurationError, match="未在隐私政策披露"):
        ProviderResolver.from_settings(settings)


def test_platform_catalog_matches_policy_and_ignores_unused_zhipu_secret():
    from app.config import PRODUCTION_DISCLOSED_PROVIDERS, platform_supplier

    policy = load_privacy_policy(version="test").text
    disclosed_clause = policy.split("本轮所选的平台模型服务（", 1)[1].split("）", 1)[0]
    assert disclosed_clause.split(" 或") == ["DeepSeek", "千问AI平台的 Qwen"]
    assert PRODUCTION_DISCLOSED_PROVIDERS == {"deepseek", "qwen"}
    settings = Settings(
        _env_file=None, llm_provider="deepseek", deepseek_api_key="example",
        qwen_api_key="example", zhipu_api_key="example",
    ).model_copy(update={"deployment_mode": "production"})
    resolver = ProviderResolver.from_settings(settings)
    assert resolver.resolve().name == "deepseek"
    with pytest.raises(InvalidProviderError):
        resolver.resolve("zhipu")
    application = create_app(settings)
    application.dependency_overrides[get_provider_health_service] = lambda: None
    client = TestClient(application)
    providers = client.get("/api/providers").json()["providers"]
    assert {platform_supplier(entry["id"]) for entry in providers} == PRODUCTION_DISCLOSED_PROVIDERS
    assert client.get("/api/providers/zhipu/status").status_code == 422


def test_production_cannot_relabel_official_host_and_byok_keeps_its_own_allowlist():
    settings = Settings(_env_file=None, llm_provider="deepseek",
                        custom_llm_allowed_hosts="open.bigmodel.cn").model_copy(
        update={"deployment_mode": "production", "deepseek_base_url": "https://open.bigmodel.cn"},
    )
    with pytest.raises(ProviderConfigurationError, match="DEEPSEEK_BASE_URL"):
        ProviderResolver.from_settings(settings)
    profile = CustomProviderRequest(
        base_url="https://open.bigmodel.cn/v1", api_key="fixture-key",
        model="glm-test", data_processing_accepted=True,
    )
    assert build_custom_provider(profile, settings).name == "custom"


@pytest.mark.asyncio
async def test_model_transport_minimizes_copy_without_changing_input():
    name = r"C:\Users\测试\张三身份证正面.jpg"
    sample = "申请人 2025-04-03 支付 399.00 元，比例 30%，订单号 4111111111111111，运单号 11010519491231002X。"
    secret = "身份证号 11010519491231002X，银行卡号 4111-1111-1111-1111。"
    original = {
        "attachment_evidence": [{
            "original_name": name, "page_count": 2, "media_type": "image/jpeg",
            "confirmed_text": sample + secret + " 见张三身份证正面.jpg。",
        }],
        "user_message": "见 " + name,
    }

    def send(request):
        wire = json.loads(json.loads(request.content)["messages"][0]["content"])
        attachment = wire["attachment_evidence"][0]
        assert attachment == {
            "original_name": "材料1", "page_count": 2, "media_type": "image/jpeg",
            "confirmed_text": sample + "身份证号 [已脱敏身份证号]，银行卡号 [已脱敏银行卡号]。 见材料1。",
        }
        assert wire["user_message"] == "见 材料1"
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        })

    message = json.dumps(original, ensure_ascii=False)
    payload = {"model": "deepseek-flash", "messages": [{"role": "user", "content": message}]}
    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        provider = DeepSeekProvider(api_key=SecretStr("test"), client=client)
        await provider._request(payload)
    assert payload["messages"][0]["content"] == message


def test_review_excerpt_ids_survive_redactions_across_excerpt_boundaries():
    from app.privacy.outbound import minimize_payload, restore_review_quotes
    from app.providers.content_review import ReviewPacket, ReviewSource, ReviewUnit, review_payload

    number = "4111 1111 1111 1111"
    text = "字" * 593 + number + "。申请人支付399元。"
    packet = ReviewPacket(
        "materials",
        (ReviewSource("s1", "sources[0].name", "material_name", "合同 A.pdf"),
         ReviewSource("s2", "sources[0].paragraphs[0].text", "material_statement", text)),
        (ReviewUnit("u1", "summary", "合同 A.pdf 记载支付399元", ("s1", "s2")),),
        (),
    )
    outbound = json.loads(minimize_payload(review_payload(packet))["messages"][1]["content"])
    assert outbound["sources"][0]["excerpts"] == [{"excerpt_id": "s1.e1", "text": "材料1"}]
    excerpts = outbound["sources"][1]["excerpts"]
    assert [item["excerpt_id"] for item in excerpts] == ["s2.e1", "s2.e2", "s2.e3"]
    assert "".join(item["text"] for item in excerpts) == "字" * 593 + "[已脱敏银行卡号]。申请人支付399元。"
    assert outbound["units"][0]["text"] == "材料1 记载支付399元"
    response = json.dumps({"references": [{"source_id": "s2", "quote": "[已脱敏银行卡号]。"}]})
    restored = json.loads(restore_review_quotes(response, packet.sources))
    assert restored["references"][0]["quote"] == number + "。"
    assert packet.sources[1].text == text


def test_crosscheck_accepts_only_in_scope_material_aliases_and_returns_original_quotes():
    from app.providers.material_crosscheck import CrossCheckPacket, assemble_crosscheck, validate_crosscheck
    from app.agent.errors import ProviderOutputError

    first = "申请人于2025-04-03支付399元，银行卡号4111111111111111。"
    packet = CrossCheckPacket(sources=[
        {"source_id": "text-1", "name": "首份合同.pdf", "paragraphs": [{"index": 1, "text": first}]},
        {"source_id": "text-2", "name": "对方回复", "paragraphs": [{"index": 1, "text": "收款人表示尚未核对。"}]},
    ])
    data = {"summary": "付款记录仍待核对。", "next_steps": [], "issues": [{
        "kind": "gap", "title": "材料1记载的付款", "explanation": "材料1记载支付399元。",
        "question": "", "suggestion": "", "references": [{"source_id": "text-1", "paragraph": 1}],
    }]}
    composition = validate_crosscheck(json.dumps(data, ensure_ascii=False), packet)
    result = assemble_crosscheck(composition, packet)
    reference = result["issues"][0]["references"][0]
    assert reference["quote"] == first
    assert reference["name"] == "首份合同.pdf"
    data["issues"][0]["title"] = "材料2记载的付款"
    with pytest.raises(ProviderOutputError):
        validate_crosscheck(json.dumps(data, ensure_ascii=False), packet)


def test_payment_order_date_and_unvalidated_identity_number_survive_projection():
    from app.privacy.outbound import minimize_payload

    protected = "订单编号为4111111111111111，金额：4111111111111111元，日期2025-06-17；证件号11010519490231002X"
    user = protected + "，且另有银行卡号４１１１－１１１１－１１１１－１１１１。"
    assert minimize_payload({"messages": [{"role": "user", "content": user}]})["messages"][0]["content"] == (
        protected + "，且另有银行卡号[已脱敏银行卡号]。"
    )


def test_json_case_text_keeps_business_fields_and_projects_typed_card_number():
    from app.privacy.outbound import minimize_payload

    data = {"source_id": "case", "excerpts": ["用户的自由文本"], "order_no": "4111111111111111",
            "银行卡号": 4111111111111111}
    payload = {"messages": [{"role": "user", "content": json.dumps(data, ensure_ascii=False)}]}
    result = json.loads(minimize_payload(payload)["messages"][0]["content"])
    assert result == {**data, "银行卡号": "[已脱敏银行卡号]"}


def _outbound_message(value):
    from app.privacy.outbound import minimize_payload

    content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    projected = minimize_payload({"messages": [{"role": "user", "content": content}]})["messages"][0]["content"]
    return projected if isinstance(value, str) else json.loads(projected)


@pytest.mark.parametrize(("number", "placeholder"), [
    ("11010519491231002X", "[已脱敏身份证号]"),
    ("4111111111111111", "[已脱敏银行卡号]"),
    ("4111-1111-1111-1111", "[已脱敏银行卡号]"),
])
@pytest.mark.parametrize("suffix", ["号", "号码"])
def test_credential_with_number_suffix_is_redacted(number, placeholder, suffix):
    assert _outbound_message(f"原文：{number}{suffix}。") == f"原文：{placeholder}{suffix}。"


@pytest.mark.parametrize("label", ["订单编号如下", "运单号如下", "订单编号见下", "运单号见下"])
def test_order_and_tracking_labels_protect_checksum_valid_numbers(label):
    text = f"{label}：4111111111111111"
    assert _outbound_message(text) == text


@pytest.mark.parametrize("label", ["支付银行卡号", "退款储蓄卡", "合同借记卡", "退款信用卡", "退款收款卡", "支付付款卡"])
def test_explicit_card_labels_take_precedence_over_business_context(label):
    assert _outbound_message(f"{label}如下：4111111111111111号。") == f"{label}如下：[已脱敏银行卡号]号。"


def test_explicit_identity_label_takes_precedence_over_business_context():
    assert _outbound_message(
        "合同身份证号见下：11010519491231002X号码。"
    ) == "合同身份证号见下：[已脱敏身份证号]号码。"


@pytest.mark.parametrize("paths", [
    r"C:\Users\alice\Desktop\evidence\id_scan，\\server\share\case\file，/Users/alice/docs/contract",
    r"C:\Users\Alice Smith\case.v1\id_scan，\\server\shared folder\case.v1\file，/Users/alice/A Case/.draft/contract",
])
def test_extensionless_local_paths_are_minimized_without_altering_non_paths(paths):
    protected = " https://example.test/docs/contract http://example.test/scan.jpg 2025/04/03 退一/赔三"
    assert _outbound_message(paths + protected) == "[本地材料]，[本地材料]，[本地材料]" + protected


def test_remote_url_keeps_a_path_with_the_same_name_as_an_attachment():
    url = "https://example.test/download/scan.jpg"
    data = {"attachment_evidence": [{"original_name": "scan.jpg", "confirmed_text": url}], "user_message": url}
    assert _outbound_message(data) == {
        "attachment_evidence": [{"original_name": "材料1", "confirmed_text": url}], "user_message": url,
    }


def test_quoted_extensionless_path_keeps_its_delimiters():
    text = r'路径为"C:\Case Files\scan copy"，2025/04/03收到。'
    assert _outbound_message(text) == '路径为"[本地材料]"，2025/04/03收到。'


@pytest.mark.parametrize("key", ["attachment_evidence", "previous_attachment_evidence", "sources", "review_sources"])
@pytest.mark.parametrize("names", [
    ("证据.pdf", "证据.pdf"),
    (r"C:\case1\scan.jpg", r"\\server\case2\scan.jpg"),
])
def test_homonymous_materials_keep_their_own_prose_alias(key, names):
    import re

    basename = re.split(r"[\\/]", names[0])[-1]
    originals = [f"请查看{basename}，路径为{full}。" for full in names]
    if key == "sources":
        entries = [{"source_id": f"text-{i}", "name": name, "paragraphs": [{"index": 1, "text": body}]}
                   for i, (name, body) in enumerate(zip(names, originals), 1)]
        expected = [{"source_id": f"text-{i}", "name": f"材料{i}",
                     "paragraphs": [{"index": 1, "text": f"请查看材料{i}，路径为材料{i}。"}]} for i in (1, 2)]
    elif key == "review_sources":
        entries = [f"材料《{name}》原文：{body}" for name, body in zip(names, originals)]
        expected = [f"材料《材料{i}》原文：请查看材料{i}，路径为材料{i}。" for i in (1, 2)]
    else:
        entries = [{"original_name": name, "confirmed_text": body} for name, body in zip(names, originals)]
        expected = [{"original_name": f"材料{i}", "confirmed_text": f"请查看材料{i}，路径为材料{i}。"} for i in (1, 2)]
    payload = {key: entries, "user_message": f"请查看{basename}。"}
    assert _outbound_message(payload) == {key: expected, "user_message": "请查看[本地材料]。"}


@pytest.mark.parametrize("task", ["materials", "consultation"])
@pytest.mark.parametrize("names", [
    ("scan.jpg", "scan.jpg"),
    (r"C:\case1\scan.jpg", r"\\server\case2\scan.jpg"),
])
def test_review_legacy_quotes_share_the_outbound_alias_for_each_source(task, names):
    from app.privacy.outbound import minimize_payload, restore_review_quotes
    from app.providers.content_review import ReviewPacket, ReviewSource, review_payload

    bodies = [f"请查看scan.jpg，路径为{name}。" for name in names]
    if task == "materials":
        sources = tuple(source for i, (name, body) in enumerate(zip(names, bodies)) for source in (
            ReviewSource(f"s{i + 1}name", f"sources[{i}].name", "material_name", name),
            ReviewSource(f"s{i + 1}", f"sources[{i}].paragraphs[0].text", "material_statement", body),
        ))
        expected = ["材料1", "请查看材料1，路径为材料1。", "材料2", "请查看材料2，路径为材料2。"]
    else:
        sources = tuple(ReviewSource(f"s{i + 1}", f"review_sources[{i + 1}]", "material_statement",
                                     f"材料《{name}》原文：{body}")
                        for i, (name, body) in enumerate(zip(names, bodies)))
        expected = [f"材料《材料{i}》原文：请查看材料{i}，路径为材料{i}。" for i in (2, 3)]
    payload = minimize_payload(review_payload(ReviewPacket(task, sources, (), ())))
    wire_sources = json.loads(payload["messages"][1]["content"])["sources"]
    quotes = ["".join(excerpt["text"] for excerpt in source["excerpts"]) for source in wire_sources]
    assert quotes == expected
    response = json.dumps({"references": [
        {"source_id": source["source_id"], "quote": quote} for source, quote in zip(wire_sources, quotes)
    ]})
    result = json.loads(restore_review_quotes(response, sources))
    assert result["references"] == [{"source_id": s.source_id, "quote": s.text} for s in sources]


@pytest.mark.parametrize("opponent_name", ["证据.pdf", r"C:\case2\证据.pdf"])
def test_reply_analysis_restores_own_alias_before_validating_the_verbatim_quote(opponent_name):
    from app.providers.practical_skills import SkillPacket, assemble_skill, validate_skill
    from tests.test_practical_skills import prose

    original = "请查看证据.pdf后回复。"
    packet = SkillPacket(skill_id="reply-analysis", opponent_source_id="text-2", sources=[
        {"source_id": "text-1", "name": "证据.pdf", "paragraphs": [{"index": 1, "text": "请核对答复。"}]},
        {"source_id": "text-2", "name": opponent_name, "paragraphs": [{"index": 1, "text": original}]},
    ])
    item = prose("reply-analysis")
    item["items"][0].update(statement="请查看材料2后回复。", interpretation="对方要求查看材料后再回复。")
    assert _outbound_message(packet.model_dump())["sources"][1]["paragraphs"][0]["text"] == item["items"][0]["statement"]
    result = assemble_skill(validate_skill(json.dumps(item, ensure_ascii=False), packet), packet)
    assert result["items"][0]["statement"] == original
    assert result["items"][0]["references"][0]["quote"] == original
