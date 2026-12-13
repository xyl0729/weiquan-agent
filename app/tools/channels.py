"""Deterministic official rights-protection channel router, complaint form builder,
and 2024-2025 Supreme Court elements-style pleading / labor arbitration template builder.

Zero LLM calls, zero AI quota consumption, every citation grounded in the verified statute DB.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.jurisdiction.rules import JurisdictionRegistry
from app.tools.schemas import clean_text

DisputeType = Literal[
    "labor_termination",
    "overtime_pay",
    "deposit_deduction",
    "rental_habitability",
    "return_refused",
    "counterfeit_goods",
    "food_safety_claim",
    "prepaid_card",
    "training_refund",
    "auto_renewal",
    "renovation_default",
    "property_neighbor",
    "private_lending",
    "general",
]

PLEADING_DISCLAIMER = (
    "本表格式起诉状/仲裁申请书模板依据现行法律及2024—2025年最高人民法院要素式示范文本结构生成，"
    "仅用于整理立案要素与辅助填写，不构成律师代理意见或对受理与裁判结果的承诺；"
    "正式提交前请核对当事人身份信息、金额计算及受理机构最新格式要求。"
)

# Verified citations (every ref exists in data/legal_library/2026-10-25/machine-statutes.jsonl or data/seed_statutes.yaml)
_CITATION_SUMMARIES: dict[str, str] = {
    "劳动争议调解仲裁法.第五条": "发生劳动争议可依次经协商、调解、劳动仲裁处理；对仲裁裁决不服除终局裁决外可向法院起诉。",
    "劳动争议调解仲裁法.第九条": "用人单位拖欠或未足额支付劳动报酬、经济补偿或赔偿金的，劳动者可向劳动行政部门投诉。",
    "劳动争议调解仲裁法.第二十一条": "劳动争议由劳动合同履行地或用人单位所在地的劳动争议仲裁委员会管辖；分别申请的优先由履行地管辖。",
    "劳动争议调解仲裁法.第二十七条": "劳动争议申请仲裁时效为一年；劳动关系存续期间拖欠报酬的，自劳动关系终止之日起一年内提出。",
    "劳动争议调解仲裁法.第二十八条": "书面仲裁申请书应载明当事人信息、仲裁请求及事实理由、证据和证据来源等法定事项。",
    "劳动保障监察条例.第九条": "劳动者认为用人单位侵犯其劳动保障合法权益的，有权向劳动保障行政部门投诉举报。",
    "劳动保障监察条例.第十七条": "劳动保障行政部门对违法行为的调查一般自立案之日起60个工作日内完成。",
    "劳动合同法.第三十条": "用人单位应及时足额支付劳动报酬；拖欠的，劳动者可依法向当地法院申请支付令。",
    "劳动合同法.第三十一条": "用人单位安排加班的，应按国家规定支付加班费，不得强迫或变相强迫加班。",
    "劳动合同法.第四十七条": "经济补偿按工作年限每满一年支付一个月工资，六个月以上按一年计，不满六个月付半个月。",
    "劳动合同法.第八十七条": "用人单位违法解除或终止劳动合同的，应按经济补偿标准的二倍支付赔偿金（2N）。",
    "劳动法.第四十四条": "工作日延时150%、休息日不能补休200%、法定节假日300%支付加班工资。",
    "住房租赁条例.第十条": "收取押金应在合同中约定数额、返还时间及扣减情形；无正当理由不得扣减押金。",
    "住房租赁条例.第三十五条": "因押金返还、住房维修、腾退产生纠纷协商不成的，可依法申请调解、仲裁或提起诉讼。",
    "民法典.第七百一十条": "承租人按约定或租赁物性质使用导致正常损耗的，不承担赔偿责任。",
    "民法典.第七百一十三条": "出租人未履行维修义务的，承租人可自行维修并由出租人负担费用；影响使用的可减租或延租。",
    "民法典.第七百二十九条": "不可归责于承租人的事由致租赁物毁损影响使用的，可请求减租或不付租金，目的不能实现可解约。",
    "民法典.第七百三十一条": "租赁物危及承租人安全或健康的，即使签约时明知质量不合格，承租人仍可随时解除合同。",
    "消费者权益保护法.第二十五条": "网络等远程购物除法定例外情形外，消费者有权自收货之日起七日内无理由退货。",
    "消费者权益保护法.第三十九条": "消费争议可通过协商、消协调解、向有关行政部门投诉、仲裁或提起诉讼解决。",
    "消费者权益保护法.第四十四条": "网络交易平台不能提供销售者真实名称、地址和有效联系方式的，消费者可向平台要求赔偿。",
    "消费者权益保护法.第五十三条": "经营者以预收款方式提供商品或服务未按约履行的，应按要求履行或退回预付款并承担利息及合理费用。",
    "消费者权益保护法.第五十五条": "经营者存在欺诈行为的，应增加赔偿购买价款或服务费用的三倍，不足五百元按五百元计。",
    "消费者权益保护法实施条例.第十条": "经营者采取自动展期、自动续费等方式提供服务的，应当在消费前和扣费前以显著方式提请消费者注意。",
    "消费者权益保护法实施条例.第四十六条": "向市场监管等行政部门投诉应提供真实身份信息、明确被投诉人、具体请求和事实依据。",
    "电子商务法.第十九条": "电子商务经营者搭售商品或服务应显著提示，不得将其设为默认同意选项。",
    "电子商务法.第六十一条": "消费者与平台内经营者发生争议时，电商平台应积极协助消费者维护合法权益。",
    "网络消费司法解释（一）.第三条": "消费者因检查必要拆封且不影响商品完好的，经营者不得以已拆封为由拒绝七日无理由退货。",
    "产品质量法.第四十条": "售出产品不具备应有使用性能或不符合明示质量标准的，销售者应负责修理、更换、退货并赔偿损失。",
    "食品安全法.第六十二条": "网络食品交易第三方平台应对入网经营者实名登记并审查许可证，发现违法应及时制止并报告。",
    "食品安全法.第一百四十八条": "不符合食品安全标准的食品，消费者可主张价款十倍或损失三倍赔偿金，不足一千元为一千元。",
    "预付式消费司法解释.第十三条": "经营者迁店造成明显不便、未按约提供服务或恶意逃避履行的，消费者有权解除预付式消费合同。",
    "预付式消费司法解释.第十四条": "消费者自付款之日起七日内一般可请求返还预付款本金（法定例外除外）。",
    "预付式消费司法解释.第十五条": "合同解除或无效后，经营者应返还扣减已兑付价款后的剩余预付款并支付利息。",
    "民法典.第七百七十条": "承揽合同是承揽人按定作人要求完成工作并交付成果，定作人支付报酬的合同。",
    "民法典.第七百八十一条": "承揽工作成果不符合质量要求的，定作人可合理选择修理、重作、减少报酬、赔偿损失。",
    "建设工程质量管理条例.第四十条": "正常使用条件下，有防水要求的卫生间/房间防渗漏最低保修5年，电气管线与装修工程最低保修2年。",
    "民法典.第二百八十六条": "业主或行为人拒不履行管理规约损害他人合法权益的，可向有关行政主管部门投诉或依法维权。",
    "民法典.第二百八十八条": "不动产相邻权利人应按有利生产、方便生活、团结互助、公平合理原则处理相邻关系。",
    "民法典.第九百四十二条": "物业服务人应妥善维修养护共有部分，采取合理措施保护业主人身和财产安全。",
    "民法典.第九百四十四条": "物业服务人不得采取停止供电、供水、供热、供燃气等方式催交物业费。",
    "民法典.第六百六十七条": "借款合同是借款人向贷款人借款，到期返还借款并支付利息的合同。",
    "民法典.第六百七十五条": "借款人应按约定期限返还借款；未约定且不能确定的，贷款人可催告在合理期限内返还。",
    "民法典.第六百八十条": "禁止高利放贷；自然人之间借款未约定利息或约定不明的，视为没有利息。",
    "民法典.第五百零九条": "当事人应当按照约定全面履行自己的义务，遵循诚信原则履行通知、协助等义务。",
    "民法典.第五百七十七条": "当事人一方不履行合同义务或履行不符合约定的，应承担继续履行、补救或赔偿损失等违约责任。",
    "民事诉讼法.第二十二条": "对公民或法人提起的民事诉讼，原则上由被告住所地人民法院管辖。",
    "民事诉讼法.第二十四条": "因合同纠纷提起的诉讼，由被告住所地或者合同履行地人民法院管辖。",
    "民事诉讼法.第一百二十二条": "起诉须满足原告有直接利害关系、有明确被告、有具体诉请和事实理由、属法院受案和管辖范围。",
    "民事诉讼法.第一百二十四条": "起诉状应载明原被告身份信息、诉讼请求及事实理由、证据和证据来源等法定事项。",
    "民事诉讼法.第一百六十五条": "简单金钱给付案件标的额在当地上年度就业人员年平均工资50%以下的适用小额诉讼（一审终审）。",
    "民事诉讼法.第一百六十八条": "小额诉讼案件应当在立案之日起两个月内审结，特殊情况经批准可延长一个月。",
}

_DISPUTE_META: dict[str, dict[str, Any]] = {
    "labor_termination": {
        "label": "违法辞退 / 解除劳动合同纠纷",
        "kind": "labor",
        "cause_of_action": "劳动争议（违法解除劳动合同/经济补偿）",
        "citations": [
            "劳动合同法.第八十七条",
            "劳动合同法.第四十七条",
            "劳动争议调解仲裁法.第二十一条",
            "劳动争议调解仲裁法.第二十七条",
            "劳动争议调解仲裁法.第二十八条",
        ],
    },
    "overtime_pay": {
        "label": "加班费 / 拖欠工资纠纷",
        "kind": "labor",
        "cause_of_action": "劳动争议（追索劳动报酬/加班费）",
        "citations": [
            "劳动合同法.第三十条",
            "劳动合同法.第三十一条",
            "劳动法.第四十四条",
            "劳动争议调解仲裁法.第九条",
            "劳动保障监察条例.第九条",
            "劳动争议调解仲裁法.第二十七条",
        ],
    },
    "deposit_deduction": {
        "label": "租房押金扣减纠纷",
        "kind": "rental",
        "cause_of_action": "房屋租赁合同纠纷",
        "citations": [
            "住房租赁条例.第十条",
            "住房租赁条例.第三十五条",
            "民法典.第七百一十条",
            "民事诉讼法.第二十四条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "rental_habitability": {
        "label": "租房甲醛 / 漏水 / 居住安全纠纷",
        "kind": "rental",
        "cause_of_action": "房屋租赁合同纠纷",
        "citations": [
            "民法典.第七百三十一条",
            "民法典.第七百二十九条",
            "民法典.第七百一十三条",
            "住房租赁条例.第三十五条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "return_refused": {
        "label": "网购拒不退货 / 七天无理由纠纷",
        "kind": "consumer",
        "cause_of_action": "信息网络买卖合同纠纷",
        "citations": [
            "消费者权益保护法.第二十五条",
            "网络消费司法解释（一）.第三条",
            "电子商务法.第六十一条",
            "消费者权益保护法.第三十九条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "counterfeit_goods": {
        "label": "假货 / 虚假宣传消费欺诈纠纷",
        "kind": "consumer",
        "cause_of_action": "买卖合同纠纷（消费欺诈）",
        "citations": [
            "消费者权益保护法.第五十五条",
            "产品质量法.第四十条",
            "消费者权益保护法.第四十四条",
            "消费者权益保护法实施条例.第四十六条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "food_safety_claim": {
        "label": "外卖异物 / 过期食品安全纠纷",
        "kind": "food",
        "cause_of_action": "产品责任 / 食品安全买卖合同纠纷",
        "citations": [
            "食品安全法.第一百四十八条",
            "食品安全法.第六十二条",
            "消费者权益保护法.第三十九条",
            "消费者权益保护法实施条例.第四十六条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "prepaid_card": {
        "label": "预付卡 / 储值卡退费与跑路纠纷",
        "kind": "prepaid",
        "cause_of_action": "服务合同纠纷（预付式消费）",
        "citations": [
            "预付式消费司法解释.第十三条",
            "预付式消费司法解释.第十四条",
            "预付式消费司法解释.第十五条",
            "消费者权益保护法.第五十三条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "training_refund": {
        "label": "教育培训退费纠纷",
        "kind": "prepaid",
        "cause_of_action": "教育培训合同纠纷",
        "citations": [
            "预付式消费司法解释.第十三条",
            "预付式消费司法解释.第十五条",
            "消费者权益保护法.第五十三条",
            "消费者权益保护法.第三十九条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "auto_renewal": {
        "label": "自动续费 / 默认扣款纠纷",
        "kind": "consumer",
        "cause_of_action": "网络服务合同纠纷",
        "citations": [
            "消费者权益保护法实施条例.第十条",
            "电子商务法.第十九条",
            "消费者权益保护法.第三十九条",
            "民法典.第五百零九条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "renovation_default": {
        "label": "装修合同违约 / 增项 / 质量纠纷",
        "kind": "renovation",
        "cause_of_action": "装饰装修合同纠纷",
        "citations": [
            "民法典.第七百七十条",
            "民法典.第七百八十一条",
            "民法典.第五百七十七条",
            "建设工程质量管理条例.第四十条",
            "民事诉讼法.第二十四条",
        ],
    },
    "property_neighbor": {
        "label": "物业服务 / 邻里漏水侵权纠纷",
        "kind": "property",
        "cause_of_action": "物业服务合同纠纷 / 相邻关系纠纷",
        "citations": [
            "民法典.第二百八十八条",
            "民法典.第二百八十六条",
            "民法典.第九百四十二条",
            "民法典.第九百四十四条",
            "民事诉讼法.第二十二条",
        ],
    },
    "private_lending": {
        "label": "民间借贷 / 欠款催收纠纷",
        "kind": "lending",
        "cause_of_action": "民间借贷纠纷",
        "citations": [
            "民法典.第六百六十七条",
            "民法典.第六百七十五条",
            "民法典.第六百八十条",
            "民事诉讼法.第二十四条",
            "民事诉讼法.第一百六十五条",
        ],
    },
    "general": {
        "label": "一般民事 / 消费合同纠纷",
        "kind": "general",
        "cause_of_action": "合同纠纷",
        "citations": [
            "民法典.第五百零九条",
            "民法典.第五百七十七条",
            "民事诉讼法.第一百二十二条",
            "民事诉讼法.第一百二十四条",
            "民事诉讼法.第一百六十五条",
        ],
    },
}


class ChannelRouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dispute_type: DisputeType
    amount_yuan: float | None = Field(default=None, ge=0, le=100_000_000)
    jurisdiction: str | None = Field(default=None, max_length=60)
    claimant_name: str = Field(default="", max_length=120)
    respondent_name: str = Field(default="", max_length=160)
    facts_summary: str = Field(default="", max_length=3000)
    claims_summary: str = Field(default="", max_length=2000)

    @field_validator("jurisdiction", "claimant_name", "respondent_name")
    @classmethod
    def _clean_short(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return clean_text(value, multiline=False)

    @field_validator("facts_summary", "claims_summary")
    @classmethod
    def _clean_long(cls, value: str) -> str:
        return clean_text(value, multiline=True)


def _resolve_jurisdiction(
    registry: JurisdictionRegistry,
    raw_jurisdiction: str | None,
) -> tuple[str, float | None, float | None]:
    """Return (jurisdiction_label, small_claim_threshold_yuan, agreed_max_yuan)."""
    cleaned = (raw_jurisdiction or "").strip()
    if not cleaned:
        return "全国通用参考（未指定省市）", None, None

    resolved = registry.resolve(cleaned)
    if resolved is None:
        # Try matching province/city alias prefix inside a longer location like "北京市朝阳区"
        for item in registry.bundle.jurisdictions:
            if item.code == registry.bundle.default_code:
                continue
            candidates = [item.name, *item.aliases]
            if any(alias and len(alias) >= 2 and alias in cleaned for alias in candidates):
                resolved = item
                break

    if resolved is None or resolved.code == registry.bundle.default_code:
        return f"全国通用参考（未匹配到省市标准：{cleaned}）", None, None

    meta = registry.get_metadata(resolved.code)
    threshold = resolved.small_claim_threshold_yuan
    agreed_max = (
        meta.agreed_small_claim_max_yuan
        if meta is not None
        else (round(threshold * 4.0, 2) if threshold is not None else None)
    )
    return resolved.name, threshold, agreed_max


def _format_amount(amount_yuan: float | None) -> str:
    if amount_yuan is None:
        return "【待填写：争议总金额（元）】"
    if float(amount_yuan).is_integer():
        return f"{int(amount_yuan):,} 元"
    return f"{amount_yuan:,.2f} 元"


def _court_step_hint(
    amount_yuan: float | None,
    threshold: float | None,
    agreed_max: float | None,
    jurisdiction_label: str,
) -> tuple[str, str]:
    if amount_yuan is not None and threshold is not None:
        if amount_yuan <= threshold:
            return (
                f"当前争议金额 {amount_yuan:,.2f} 元低于或等于{jurisdiction_label}法定小额诉讼参考门槛（{threshold:,.0f} 元），"
                "事实清楚、权利义务明确的金钱给付案件通常适用小额诉讼程序（一审终审、诉讼费减半）。",
                "普通民事诉讼时效 3 年；小额诉讼一般自立案起 2 个月内审结（民诉法168条）。",
            )
        if agreed_max is not None and amount_yuan <= agreed_max:
            return (
                f"当前争议金额 {amount_yuan:,.2f} 元超过{jurisdiction_label}法定小额门槛（{threshold:,.0f} 元），"
                f"但未超过约定小额上限（约 {agreed_max:,.0f} 元），双方同意也可约定适用小额诉讼，否则按简易/普通程序审理。",
                "普通民事诉讼时效 3 年；简易程序一般 3 个月内审结，普通程序一般 6 个月内审结。",
            )
        return (
            f"当前争议金额 {amount_yuan:,.2f} 元高于{jurisdiction_label}小额诉讼参考上限，建议按简易程序或普通程序向有管辖权的基层法院立案。",
            "普通民事诉讼时效 3 年；注意留存催告与沟通记录以中断时效。",
        )
    if threshold is not None:
        return (
            f"协商与行政投诉未果后向被告住所地或合同履行地基层法院起诉；{jurisdiction_label}法定小额诉讼参考门槛约 {threshold:,.0f} 元。",
            "普通民事诉讼时效 3 年；小额诉讼一般 2 个月内审结。",
        )
    return (
        "协商与投诉未果后向被告住所地或合同履行地基层法院在线立案；简单金钱给付案件可核对当地小额诉讼门槛。",
        "普通民事诉讼时效 3 年（民法典188条）；小额诉讼立案后一般 2 个月内审结。",
    )


def _build_escalation_ladder(
    dispute_type: DisputeType,
    kind: str,
    amount_yuan: float | None,
    threshold: float | None,
    agreed_max: float | None,
    jurisdiction_label: str,
) -> list[dict[str, Any]]:
    court_when, court_time = _court_step_hint(
        amount_yuan, threshold, agreed_max, jurisdiction_label
    )

    if kind == "labor":
        ladder = [
            {
                "step": 1,
                "name": "书面留痕协商与证据固化",
                "channel": "企业内部书面沟通 / 邮件 / 微信文字确认",
                "hotline_or_portal": "保留劳动合同、工资流水、考勤记录、辞退通知原件",
                "when_to_use": "争议刚发生时第一时间书面提出诉求并留痕，切勿在未拿到书面赔偿方案前签署“自愿离职”文件。",
                "materials_needed": ["劳动合同或入职Offer", "近12个月银行工资流水与个税截图", "考勤/加班记录或辞退通知截图"],
                "time_limit_hint": "建议 3–5 个工作日内完成取证与书面催告。",
            },
            {
                "step": 2,
                "name": "劳动保障监察投诉 / 欠薪线索反映",
                "channel": "属地人社局劳动保障监察大队",
                "hotline_or_portal": "12333 热线 / 微信小程序「全国根治欠薪线索反映平台」/ 当地人社政务网",
                "when_to_use": (
                    "存在明确克扣或拖欠工资、拒发加班费、未签合同或违法违规用工时优先并行投诉，行政责令限期支付效率高。"
                    if dispute_type == "overtime_pay"
                    else "若同时伴随拖欠上月工资、未出具离职证明或未缴社保，可与劳动仲裁同步向劳动监察投诉。"
                ),
                "materials_needed": ["身份证复印件", "用人单位工商信息截图", "欠薪/加班证据及金额清单"],
                "time_limit_hint": "劳动监察立案后一般 60 个工作日内调查完结（劳动保障监察条例17条）。",
            },
            {
                "step": 3,
                "name": "劳动争议调解与劳动仲裁（法定前置程序）",
                "channel": "劳动合同履行地或用人单位所在地劳动争议仲裁委员会",
                "hotline_or_portal": "当地人社局在线仲裁平台 / 微信小程序「劳动人事争议调解仲裁」/ 线下仲裁窗口",
                "when_to_use": "协商与监察未彻底解决赔偿金（2N/N+1）、加班费、双倍工资差额时必须先申请劳动仲裁，仲裁不收费。",
                "materials_needed": [
                    "劳动争议仲裁申请书（一式两份以上）",
                    "申请人身份证复印件",
                    "被申请人企业信用信息公示打印件",
                    "证据清单及对应证据复印件",
                ],
                "time_limit_hint": "仲裁时效为 1 年（自知道权利受侵害或离职之日起算，劳动争议调解仲裁法27条）；仲裁审限一般 45 日。",
            },
            {
                "step": 4,
                "name": "劳动争议诉讼（对非终局裁决不服或申请强制执行）",
                "channel": "基层人民法院（民事审判庭）",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": "对非终局仲裁裁决不服可在收到裁决书 15 日内起诉；若裁决生效后用人单位拒不履行，直接向法院申请强制执行。",
                "materials_needed": ["仲裁裁决书及送达回证", "民事起诉状", "仲裁阶段全部证据材料"],
                "time_limit_hint": "收到仲裁裁决书之日起 15 日内起诉；案件受理费仅 10 元/件（简易程序 5 元）。",
            },
        ]
        return ladder

    if kind == "consumer":
        return [
            {
                "step": 1,
                "name": "平台客服介入与商家书面协商",
                "channel": "电商/应用平台官方维权入口 + 订单聊天窗口留痕",
                "hotline_or_portal": "平台订单页「申请售后/平台介入」或客服热线",
                "when_to_use": "先向商家发送清晰诉求并留存拒绝记录，同步申请平台介入并要求披露商家营业执照主体信息。",
                "materials_needed": ["订单详情与付款截图", "商品开箱视频或扣费页面录屏", "与商家/客服完整聊天记录"],
                "time_limit_hint": "七天无理由退货自签收次日起 7 日内提出；平台介入一般 24–72 小时处理。",
            },
            {
                "step": 2,
                "name": "全国 12315 平台投诉举报（市场监管）",
                "channel": "商家实际经营地或平台所在地市场监督管理局",
                "hotline_or_portal": "全国 12315 网站（12315.cn）/ 微信或支付宝「12315」小程序 / 12315 热线",
                "when_to_use": "商家无理拒退、疑似假冒伪劣/虚假宣传或未显著提示自动续费时，提交投诉（要退赔）并视情附带违法举报。",
                "materials_needed": ["商家营业执照全称与地址", "订单付款与拒退截图", "假货对比/虚假宣传页面录屏"],
                "time_limit_hint": "市场监管部门一般 7 个工作日内决定是否受理，受理后 45 个工作日内组织调解。",
            },
            {
                "step": 3,
                "name": "12345 政务服务热线 / 互联网消费调解",
                "channel": "属地 12345 热线 / 消费者协会（全国消协智慧315）",
                "hotline_or_portal": "拨打区号+12345 或微信搜索「全国消协智慧315」小程序",
                "when_to_use": "12315 调解未果、涉及跨区平台扣费或需督促属地监管部门跟进时叠加使用。",
                "materials_needed": ["12315投诉编号及反馈记录", "完整交易与沟通证据链"],
                "time_limit_hint": "12345 一般 5–15 个工作日反馈办理结果。",
            },
            {
                "step": 4,
                "name": "人民法院在线立案（含互联网法院 / 小额诉讼）",
                "channel": "被告住所地、合同履行地基层法院或互联网法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」/ 杭州·北京·广州互联网法院诉讼平台",
                "when_to_use": court_when,
                "materials_needed": ["要素式民事起诉状", "原告身份证及被告工商主体信息", "订单/支付/检测/聊天证据清单"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "food":
        return [
            {
                "step": 1,
                "name": "现场证据保全与平台先行赔付申请",
                "channel": "外卖/生鲜平台食品安全专线 + 门店沟通留痕",
                "hotline_or_portal": "外卖平台订单页「食品安全理赔/放心吃」入口",
                "when_to_use": "发现异物、变质或过期食品时立即连贯录屏拍照（保留包装、标签、小票与异物同框），同步向平台申报食安险并要求披露商家证照。",
                "materials_needed": ["含外卖单号/生产日期/异物的连续视频和照片", "付款与配送完成截图", "就医病历及检查单（如有不适）"],
                "time_limit_hint": "第一时间固化证据，涉事食品冷藏封存备检，切勿轻易丢弃原物。",
            },
            {
                "step": 2,
                "name": "全国 12315 食品安全投诉举报",
                "channel": "商家所在地市场监督管理局（食品监管科）",
                "hotline_or_portal": "全国 12315 网站 / 微信「12315」小程序 / 12345 热线",
                "when_to_use": "商家拒绝按《食品安全法》第148条赔付（十倍价款、保底1000元）或存在卫生安全隐患时，同时发起「投诉」与「举报」。",
                "materials_needed": ["商家营业执照与食品经营许可证截图", "订单及异物/过期视频证据", "明确退赔计算说明"],
                "time_limit_hint": "受理决定一般 7 个工作日内作出；行政处罚记录可作为后续诉讼强力证据。",
            },
            {
                "step": 3,
                "name": "人民法院在线起诉（小额诉讼快速维权）",
                "channel": "商家住所地或收货地（合同履行地）基层人民法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when,
                "materials_needed": ["要素式民事起诉状", "食品实物/视频与市场监管反馈截图", "商家工商信息与付款凭证"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "prepaid":
        sector_hint = (
            "12345 热线转属地教育/文旅/体育/人社等行业主管部门（如校外培训、职业技能培训）"
            if dispute_type == "training_refund"
            else "12345 热线转属地商务/文旅/体育部门（单用途商业预付卡备案监管）"
        )
        return [
            {
                "step": 1,
                "name": "书面发函解除合同并锁定余额证据",
                "channel": "向门店/机构发送书面解约退费通知（微信+短信+EMS）",
                "hotline_or_portal": "立即截屏留存小程序/APP剩余课时或余额、购卡合同、收款方名称",
                "when_to_use": "付款7日内冷静期退费、或机构搬迁/停课/换师/疑似跑路时，第一时间书面发出解除合同通知以固定解除日与利息起算点。",
                "materials_needed": ["预付合同/协议/电子条款截图", "付款凭证（注意收款主体名称）", "剩余课时/余额页面录屏"],
                "time_limit_hint": "付款 7 日内可主张冷静期全额退本金（预付式消费司法解释14条）；疑似闭店需立即取证防资产转移。",
            },
            {
                "step": 2,
                "name": "全国 12315 + 行业主管部门联合投诉",
                "channel": "市场监管局（12315）+ 属地行业主管部门",
                "hotline_or_portal": f"全国 12315 小程序 / {sector_hint}",
                "when_to_use": "机构以「概不退款」「按原价扣完」推诿，或出现大面积停业、换壳经营时，通过行政渠道施压并查明实际主体。",
                "materials_needed": ["机构营业执照与收款账户信息", "书面解约通知发送记录", "已消费与未消费余额核算清单"],
                "time_limit_hint": "12315 一般 7 个工作日内决定是否受理；若涉嫌诈骗/恶意卷款跑路可同步向公安经侦报案留底。",
            },
            {
                "step": 3,
                "name": "基层法院起诉（含场地出租方/收款主体核查）",
                "channel": "经营者住所地或服务履行地基层人民法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when,
                "materials_needed": ["要素式民事起诉状", "公司工商档案（核查一人公司股东/清算义务人）", "付款与剩余价值核算表"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "rental":
        return [
            {
                "step": 1,
                "name": "固定房屋现状并书面发函退押/解约",
                "channel": "微信/短信文字沟通 + EMS 邮寄书面退押/解约通知",
                "hotline_or_portal": "保留交接视频、水电气表照片、甲醛检测报告或漏水维修记录",
                "when_to_use": "退租交接或发现甲醛/漏水等居住隐患时，先全程录像留证并发书面通知明确返还金额与截止日期。",
                "materials_needed": ["住房租赁合同", "押金与租金转账凭证", "入住/退租对比视频或检测/报修记录"],
                "time_limit_hint": "退租交接当日务必核对水电读数并拍摄清空后的房间全景视频。",
            },
            {
                "step": 2,
                "name": "12345 热线 / 住建房管部门 / 社区人民调解",
                "channel": "属地住建/房管租赁监管部门 + 街道社区人民调解委员会",
                "hotline_or_portal": "拨打区号+12345（转住建/房管局或市场监管） / 房屋所在地街道司法所",
                "when_to_use": "针对中介机构、长租公寓（二房东企业）克扣押金、违规隔断或拒不维修，住建与市场监管投诉具较强约束力；个人房东可先申请社区免费人民调解。",
                "materials_needed": ["租赁合同与中介/公寓企业信息", "交接与扣押金聊天截图", "未备案或违规隔断线索（如有）"],
                "time_limit_hint": "12345 一般 5–15 个工作日反馈；社区调解达成协议可申请司法确认。",
            },
            {
                "step": 3,
                "name": "基层人民法院小额诉讼 / 网上立案",
                "channel": "房屋所在地（合同履行地）或被告住所地基层人民法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when,
                "materials_needed": ["要素式民事起诉状", "房东/公寓主体身份或工商信息", "合同、付款凭证、退租视频与书面催告记录"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "renovation":
        return [
            {
                "step": 1,
                "name": "现场证据固定与书面整改/停工催告",
                "channel": "书面催告函（微信+EMS）+ 全屋工地录像测量",
                "hotline_or_portal": "保留原合同、预算报价单、增项签证单及施工进度照片",
                "when_to_use": "发生工期延误、恶意增项或质量瑕疵时，先书面限定合理整改期限，避免在未确认责任前擅自另找第三方拆改现场。",
                "materials_needed": ["装饰装修合同与报价单", "各阶段付款凭证", "工地瑕疵/停工/延期时间线照片视频"],
                "time_limit_hint": "防水防渗漏法定最低保修 5 年，一般装修与水电管线最低保修 2 年（建设工程质量管理条例40条）。",
            },
            {
                "step": 2,
                "name": "12315 / 12345 与家装行业消协调解",
                "channel": "市场监管局（12315）+ 住建/建筑装饰协会调解",
                "hotline_or_portal": "全国 12315 小程序 / 12345 热线 / 全国消协智慧315",
                "when_to_use": "装修公司以虚假宣传低价切入后恶意增项、使用假冒辅材或拒不履行保修义务时优先向市场监管投诉。",
                "materials_needed": ["装修公司营业执照与合同", "增项对比清单与材料品牌不符证据"],
                "time_limit_hint": "12315 受理审查 7 个工作日内完成；若涉及质量鉴定建议留存未拆改原貌。",
            },
            {
                "step": 3,
                "name": "基层人民法院诉讼（必要时申请司法鉴定）",
                "channel": "房屋所在地（合同履行地）或装修公司住所地基层法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when + "（注：如需委托法院做工程质量或造价司法鉴定，依法转为简易/普通程序审理。）",
                "materials_needed": ["要素式民事起诉状", "装修合同、付款凭证、整改催告记录与现场影像"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "property":
        return [
            {
                "step": 1,
                "name": "联合查勘定损与书面报修留痕",
                "channel": "物业管家书面报修 + 与楼上/相关方共同入户查勘签字",
                "hotline_or_portal": "留存渗漏视频、维修报价、物业报修工单编号及沟通录音",
                "when_to_use": "发生漏水、公共区域失修或物业服务瑕疵时，先书面报修并要求物业出具查勘记录以明确责任归属（楼上专有部分或公共管道）。",
                "materials_needed": ["现场渗漏/损坏视频照片", "物业报修记录与回复", "受损财物发票或维修评估报价"],
                "time_limit_hint": "第一时间录像留存渗漏源头，防止事后干涸难以举证。",
            },
            {
                "step": 2,
                "name": "社区居委会调解 + 12345 / 住建房管投诉",
                "channel": "社区居委会 / 街道人民调解委员会 + 属地住建（物业科）",
                "hotline_or_portal": "拨打区号+12345（转住建局物业管理部门）或联系属地社区居委会",
                "when_to_use": "邻居拒不配合排查漏水，或物业违规停水停电停门禁催费、拒不维修共有部分时，由社区与住建部门联合介入。",
                "materials_needed": ["房产证/租赁合同", "物业服务合同与收费票据", "物业违规停水电或失职证据"],
                "time_limit_hint": "若物业违规停水停电，可同步拨打 12345 及 110 反映留存出警/处置记录。",
            },
            {
                "step": 3,
                "name": "基层人民法院起诉（排除妨害 / 财产损害赔偿）",
                "channel": "不动产所在地或被告住所地基层人民法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when,
                "materials_needed": ["要素式民事起诉状", "被告（邻居或物业公司）准确身份信息", "查勘记录、损失清单与维修票据"],
                "time_limit_hint": court_time,
            },
        ]

    if kind == "lending":
        return [
            {
                "step": 1,
                "name": "梳理资金闭环与书面催告（固定欠款与中断时效）",
                "channel": "微信/短信明确对账催款 + EMS 邮寄《催款函》",
                "hotline_or_portal": "在微信/支付宝导出带官方电子签章的「转账电子凭证」",
                "when_to_use": "借款到期未还或无借条仅有转账记录时，先通过文字/电话引导对方确认借款金额、借款性质及还款期限，同时中断 3 年诉讼时效。",
                "materials_needed": ["借条/欠条原件（如有）", "带电子公章的银行/微信/支付宝转账凭证", "确认借款与催款聊天记录"],
                "time_limit_hint": "普通民事诉讼时效 3 年（自约定还款期满次日起算；未约定还款期的自催告宽限期满起算）。",
            },
            {
                "step": 2,
                "name": "基层调解 / 支付令申请（事实无争议时）",
                "channel": "基层人民法院诉前调解中心 / 督促程序支付令",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": "债权债务关系明确、无其他债务纠纷且对方有明确送达地址时，可选择法院诉前调解或直接申请立案。",
                "materials_needed": ["借款人身份信息（姓名、身份证号、住址）", "借条及完整转账流水"],
                "time_limit_hint": "若债务人有转移财产风险，起诉时可同步评估申请财产保全。",
            },
            {
                "step": 3,
                "name": "人民法院在线起诉（民间借贷要素式起诉状）",
                "channel": "被告住所地或出借人（接收货币一方）住所地基层法院",
                "hotline_or_portal": "微信小程序「人民法院在线服务」",
                "when_to_use": court_when,
                "materials_needed": ["要素式民间借贷民事起诉状", "原被告身份信息", "借条、转账凭证、催款与利息计算表"],
                "time_limit_hint": court_time,
            },
        ]

    # general
    return [
        {
            "step": 1,
            "name": "书面催告协商与证据归档",
            "channel": "微信/邮件书面沟通 + EMS 邮寄书面函件",
            "hotline_or_portal": "保留合同、付款凭证及履约沟通原件",
            "when_to_use": "争议发生后先书面列明事实、金额依据和合理履行期限，既争取低成本和解也为后续投诉/诉讼固化违约证据。",
            "materials_needed": ["合同或书面协议", "付款/交付凭证", "书面催告与对方回复截图"],
            "time_limit_hint": "建议给予对方 3–7 日合理回复或履行期限。",
        },
        {
            "step": 2,
            "name": "12315 / 12345 行政投诉或人民调解",
            "channel": "市场监管（涉消费）/ 12345 热线 / 街道人民调解委员会",
            "hotline_or_portal": "全国 12315 小程序 / 12345 政务服务热线",
            "when_to_use": "对方系商户或服务机构时优先通过 12315/12345 免费调解；个人间合同纠纷可向基层人民调解组织申请调解。",
            "materials_needed": ["对方准确主体名称与联系方式", "争议事实摘要与诉求金额", "核心交易证据"],
            "time_limit_hint": "行政投诉一般 7 个工作日内反馈是否受理。",
        },
        {
            "step": 3,
            "name": "人民法院在线起诉",
            "channel": "被告住所地或合同履行地基层人民法院",
            "hotline_or_portal": "微信小程序「人民法院在线服务」",
            "when_to_use": court_when,
            "materials_needed": ["要素式民事起诉状", "原被告身份/工商信息", "证据清单及证明目的"],
            "time_limit_hint": court_time,
        },
    ]


def _build_entity_lookup_guide(kind: str) -> list[str]:
    common = [
        "【查企业工商底档】打开「国家企业信用信息公示系统」（gsxt.gov.cn）或微信搜索「电子营业执照/企查查/天眼查」，输入公司简称、发票抬头或收款户名，核对并截取「企业全称、统一社会信用代码、法定代表人、注册住所」作为仲裁/起诉必备附件。",
        "【查个人收款实名】如向个人微信或支付宝转账但不知真实姓名/身份证号，可在微信「支付—钱包—账单—常见问题—下载账单—用做证明材料」申请加盖财付通公章的转账电子凭证，或在立案时向法院申请出具调查令调取实名信息。",
    ]
    if kind == "labor":
        return [
            "【查用人单位准确主体】优先核对劳动合同公章、社保缴费记录中的「参保单位全称」、个税APP「收入纳税明细」中的扣缴义务人名称，防止误告关联空壳公司。",
            *common,
        ]
    if kind in {"consumer", "food"}:
        return [
            "【查网店/外卖营业执照】在淘宝/京东/拼多多/美团/饿了么店铺主页点击「店铺资质/营业执照」直接截图保存经营者全称与注册地址；如平台未公示或信息虚假，可要求平台客服书面披露，拒不披露时可依据《消法》第44条将平台列为共同被投诉人/被告。",
            *common,
        ]
    if kind == "rental":
        return [
            "【核实出租人身份】查看租赁合同上的房东姓名与身份证号，或通过房产证/物业处核实房屋权属；若与长租公寓、二房东公司签约，务必按公章和收款账户主体查询工商注册信息。",
            *common,
        ]
    return common


def _build_complaint_form_fields(
    dispute_type: DisputeType,
    kind: str,
    claimant_name: str,
    respondent_name: str,
    amount_yuan: float | None,
    facts_summary: str,
    claims_summary: str,
    jurisdiction_label: str,
) -> list[dict[str, Any]]:
    claimant = claimant_name or "【待填写：本人真实姓名】"
    respondent = respondent_name or "【待填写：对方企业全称或个人姓名】"
    amount_str = _format_amount(amount_yuan)
    facts = facts_summary or "【待填写：按时间顺序列明签约/消费/入职时间、发生问题的具体事实及沟通拒绝过程】"
    claims = claims_summary or f"【待填写：明确具体诉求，如退还/支付 {amount_str} 并依法承担相应责任】"

    if kind == "labor":
        return [
            {
                "platform": "劳动保障监察投诉登记（12333 / 各地人社政务网）",
                "fields": [
                    {"label": "投诉人姓名", "value": claimant, "hint": "与身份证一致，并准备本人实名手机号"},
                    {"label": "被投诉用人单位全称", "value": respondent, "hint": "须与公章/个税扣缴单位/社保参保单位全称一致"},
                    {"label": "投诉事由分类", "value": "拖欠/克扣劳动报酬及加班费" if dispute_type == "overtime_pay" else "违法解除劳动合同及拖欠工资/离职证明", "hint": "勾选与欠薪、加班费、未签合同最贴近的监察事项"},
                    {"label": "涉及金额", "value": amount_str, "hint": "列明欠薪或加班费明细区间"},
                    {"label": "事实经过摘要", "value": facts, "hint": "写清入职时间、岗位、约定月薪、违法事实及发生日期"},
                    {"label": "具体投诉请求", "value": claims, "hint": "请求劳动监察责令用人单位限期支付或出具证明"},
                ],
            },
            {
                "platform": "劳动争议仲裁立案预填（线上仲裁 / 线下窗口）",
                "fields": [
                    {"label": "管辖仲裁委选择", "value": f"{jurisdiction_label}（优先选劳动合同履行地或用人单位注册地所在区县仲裁委）", "hint": "依《劳动争议调解仲裁法》第21条确认管辖"},
                    {"label": "申请人", "value": claimant, "hint": "附身份证正反面复印件"},
                    {"label": "被申请人", "value": respondent, "hint": "附国家企业信用信息公示系统打印件"},
                    {"label": "仲裁请求核心项", "value": claims, "hint": "逐项写明具体金额、计算基数及起止时间"},
                ],
            },
        ]

    if kind in {"consumer", "food", "prepaid", "renovation"}:
        complaint_type = {
            "food": "食品安全（异物/变质/过期食品退赔并举报）",
            "prepaid": "预付式消费（退还剩余预付款/违约解约）",
            "renovation": "装饰装修服务（工期延误/增项争议/质量瑕疵）",
        }.get(kind, "消费维权（退换货/虚假宣传/自动续费退费）")
        return [
            {
                "platform": "全国 12315 平台（我要投诉）",
                "fields": [
                    {"label": "被投诉企业名称", "value": respondent, "hint": "须填营业执照上的完整注册名称，平台搜索选中"},
                    {"label": "消费/纠纷类型", "value": complaint_type, "hint": "根据商品或服务类别选择对应行业标签"},
                    {"label": "争议金额", "value": amount_str, "hint": "填写实付价款或主张赔付总额"},
                    {"label": "投诉人", "value": claimant, "hint": "实名认证填写本人姓名与联系方式"},
                    {"label": "投诉内容（事实与经过）", "value": facts, "hint": "建议 200–500 字，包含订单号、交易日期、问题详情、商家推诿情况"},
                    {"label": "诉求内容", "value": claims, "hint": "明确写清“退还本金XX元/依法赔偿XX元/取消自动续费”等具体请求"},
                ],
            },
            {
                "platform": "12345 政务服务便民热线（补充转办）",
                "fields": [
                    {"label": "诉求人", "value": claimant, "hint": "留可接听回访电话的号码"},
                    {"label": "涉事经营主体与地址", "value": f"{respondent}（所在辖区：{jurisdiction_label}）", "hint": "写明门店实际经营地址便于属地派单"},
                    {"label": "核心诉求与事实", "value": f"{facts}\n诉求：{claims}", "hint": "如 12315 尚未解决，可在开头注明 12315 投诉单号"},
                ],
            },
        ]

    if kind in {"rental", "property"}:
        return [
            {
                "platform": "12345 政务服务便民热线（住建/房管/街道调解）",
                "fields": [
                    {"label": "诉求人", "value": claimant, "hint": "实名提交以便社区/住建部门联系核实"},
                    {"label": "涉事主体（房东/中介/物业）", "value": respondent, "hint": "写清小区名称、楼栋房号及中介/物业公司全称"},
                    {"label": "争议类型", "value": _DISPUTE_META[dispute_type]["label"], "hint": "明确请求转办住建房管部门或街道人民调解"},
                    {"label": "争议金额", "value": amount_str, "hint": "写明被扣押金、维修费或损失估算金额"},
                    {"label": "事情经过", "value": facts, "hint": "写清签约/交接/报修日期及对方拒不履行的具体表现"},
                    {"label": "处理诉求", "value": claims, "hint": "明确退还押金、修复漏水或停止违规停水停电等要求"},
                ],
            },
            {
                "platform": "人民法院在线服务（小程序网上立案预填）",
                "fields": [
                    {"label": "受理法院方向", "value": f"{jurisdiction_label}房屋所在地或被告住所地基层人民法院", "hint": "合同履行地通常为租赁房屋或涉案房产所在地"},
                    {"label": "案由", "value": _DISPUTE_META[dispute_type]["cause_of_action"], "hint": "网上立案时按系统案由树选择"},
                    {"label": "标的额", "value": amount_str, "hint": "用于核算案件受理费及是否适用小额诉讼"},
                    {"label": "诉讼请求摘要", "value": claims, "hint": "每项金额需有明确依据并写明是否请求被告承担诉讼费"},
                ],
            },
        ]

    # lending / general
    return [
        {
            "platform": "人民法院在线服务（小程序网上立案预填）",
            "fields": [
                {"label": "受理法院方向", "value": f"{jurisdiction_label}被告住所地或合同履行地基层人民法院", "hint": "民间借贷可考虑接收货币一方（出借人）住所地法院管辖"},
                {"label": "原告", "value": claimant, "hint": "上传身份证正反面照片"},
                {"label": "被告", "value": respondent, "hint": "自然人需姓名、住址、身份证号/联系方式；企业需信用代码"},
                {"label": "案由", "value": _DISPUTE_META[dispute_type]["cause_of_action"], "hint": "在立案小程序按系统案由选择"},
                {"label": "标的额", "value": amount_str, "hint": "本金与截至起诉日利息/违约金合计数"},
                {"label": "事实与理由摘要", "value": facts, "hint": "按签约/交付/违约/催告顺序简明陈述"},
                {"label": "具体诉讼请求", "value": claims, "hint": "逐条列明本金、利息计算方式及诉讼费承担"},
            ],
        },
        {
            "platform": "基层人民调解 / 12345 纠纷化解预填",
            "fields": [
                {"label": "申请人", "value": claimant, "hint": "本人真实姓名与手机号"},
                {"label": "对方当事人", "value": respondent, "hint": "尽量提供对方手机号与居住/经营地址"},
                {"label": "纠纷概况与诉求", "value": f"{facts}\n诉求：{claims}", "hint": "适合先行低成本协商调解"},
            ],
        },
    ]


def _build_pleading_template(
    dispute_type: DisputeType,
    meta: dict[str, Any],
    claimant_name: str,
    respondent_name: str,
    amount_yuan: float | None,
    facts_summary: str,
    claims_summary: str,
    jurisdiction_label: str,
    small_claim_threshold_yuan: float | None,
) -> dict[str, Any]:
    claimant = claimant_name or "【待填写：姓名】"
    respondent = respondent_name or "【待填写：名称/姓名】"
    amount_str = _format_amount(amount_yuan)
    facts = facts_summary or "【待填写：请按时间顺序写明核心事实、对方违约/侵权行为及协商经过】"
    claims = claims_summary or f"【待填写：请逐项列明金额诉求（参考总额：{amount_str}）】"

    if meta["kind"] == "labor":
        return {
            "doc_type": "labor_arbitration",
            "title": "劳动争议仲裁申请书",
            "subtitle": f"适用场景：{meta['label']}（依据《劳动争议调解仲裁法》第二十八条标准要素结构）",
            "sections": [
                {
                    "heading": "一、当事人信息",
                    "rows": [
                        {"label": "申请人（劳动者）姓名", "value": claimant},
                        {"label": "性别 / 出生日期 / 民族", "value": "【待填写：性别 / YYYY年MM月DD日 / 民族】"},
                        {"label": "身份证号码", "value": "【待填写：18位居民身份证号】"},
                        {"label": "现住址与送达电话", "value": "【待填写：可接收快递与短信的地址及手机号】"},
                        {"label": "被申请人（用人单位）全称", "value": respondent},
                        {"label": "统一社会信用代码", "value": "【待填写：从国家企业信用信息公示系统查询】"},
                        {"label": "法定代表人 / 注册住所", "value": "【待填写：法定代表人姓名及工商登记住所】"},
                    ],
                },
                {
                    "heading": "二、仲裁请求（按项列明金额及计算方式）",
                    "rows": [
                        {"label": "核心仲裁请求", "value": claims},
                        {"label": "请求标的合计（参考）", "value": amount_str},
                        {
                            "label": "常见配套请求提示",
                            "value": (
                                "1. 支付违法解除劳动合同赔偿金（2N）或经济补偿（N/N+1）；2. 支付拖欠工资/未休年休假工资；3. 出具解除劳动合同证明并办理档案社保转移。"
                                if dispute_type == "labor_termination"
                                else "1. 支付拖欠工资及工作日/休息日/法定节假日加班费；2. 支付被迫解除劳动合同经济补偿（如适用《劳动合同法》第38条）。"
                            ),
                        },
                    ],
                },
                {
                    "heading": "三、劳动关系与事实理由要素",
                    "rows": [
                        {"label": "入职日期与离职/争议日期", "value": "【待填写：YYYY年MM月DD日入职，YYYY年MM月DD日发生争议/解除】"},
                        {"label": "工作岗位与劳动合同履行地", "value": f"【待填写：具体岗位 / {jurisdiction_label}实际办公地址】"},
                        {"label": "书面劳动合同与月工资标准", "value": "【待填写：是否签订书面合同；离职前12个月平均应发工资】"},
                        {"label": "事实与理由详细陈述", "value": facts},
                    ],
                },
                {
                    "heading": "四、证据清单与提交信息",
                    "rows": [
                        {"label": "拟提交核心证据", "value": "1. 劳动合同/Offer/工牌；2. 银行工资流水与个税记录；3. 考勤打卡/加班安排/辞退通知截图；4. 企业信用信息公示打印件。"},
                        {"label": "受理仲裁委员会", "value": f"致：{jurisdiction_label}【待填写：区/县】劳动争议仲裁委员会"},
                        {"label": "申请人签字与日期", "value": f"申请人：{claimant}　　日期：____年__月__日"},
                    ],
                },
            ],
            "disclaimer": PLEADING_DISCLAIMER,
        }

    # Civil Elements-Style Complaint (2024-2025 Supreme Court Table Format)
    small_claim_choice = "【待勾选：□适用小额诉讼程序  □适用简易/普通程序】"
    if amount_yuan is not None and small_claim_threshold_yuan is not None:
        if amount_yuan <= small_claim_threshold_yuan:
            small_claim_choice = (
                f"建议勾选：☑符合{jurisdiction_label}法定小额诉讼参考门槛"
                f"（{amount_yuan:,.2f} 元 ≤ {small_claim_threshold_yuan:,.0f} 元，一审终审）"
            )
        else:
            small_claim_choice = (
                f"提示：标的额 {amount_yuan:,.2f} 元超过{jurisdiction_label}法定小额门槛"
                f"（{small_claim_threshold_yuan:,.0f} 元），请按简易/普通程序或双方约定小额程序核对。"
            )

    element_rows_by_kind: dict[str, list[dict[str, str]]] = {
        "rental": [
            {"label": "租赁房屋坐落与面积", "value": "【待填写：省市区街道小区楼栋房号】"},
            {"label": "租赁期限、租金与押金数额", "value": "【待填写：租期起止、月租金金额、实交押金金额及支付日期】"},
            {"label": "合同履行与退租/瑕疵情况", "value": facts},
            {"label": "违约/扣押金争议焦点", "value": "【待填写：如正常磨损拒退押金、房屋甲醛超标/漏水拒不维修等】"},
        ],
        "consumer": [
            {"label": "交易平台、订单号与交易时间", "value": "【待填写：平台名称、订单编号、下单及签收时间】"},
            {"label": "商品/服务名称与实付价款", "value": f"【待填写：商品型号/会员服务名称】，争议金额参考：{amount_str}"},
            {"label": "违约或欺诈/未提示扣费事实", "value": facts},
            {"label": "是否曾向平台或 12315 投诉", "value": "【待填写：平台/12315处理编号及结果】"},
        ],
        "food": [
            {"label": "购买渠道、食品名称与生产日期", "value": "【待填写：外卖/商超名称、食品名称、购买日期与单价】"},
            {"label": "不符合食品安全标准的具体情形", "value": facts},
            {"label": "赔偿金计算依据（食安法148条）", "value": f"价款十倍或损失三倍（不足1000元按1000元计），参考请求：{amount_str}"},
            {"label": "市场监管投诉/检测或就医情况", "value": "【待填写：12315反馈情况、医院诊断证明（如有）】"},
        ],
        "prepaid": [
            {"label": "办卡/报名时间与实付总金额", "value": f"【待填写：签约付款日期、实付金额、赠送规则】，争议金额参考：{amount_str}"},
            {"label": "已消费次数/金额与剩余余额核算", "value": "【待填写：总课时/总次数、已消费数量、按折扣价/原价折算后的应退余额】"},
            {"label": "解约事由与书面通知时间", "value": facts},
            {"label": "合同中争议格式条款情况", "value": "【待填写：如“概不退款”“过期作废”“按原价扣费”等】"},
        ],
        "renovation": [
            {"label": "涉案房屋地址与承包方式", "value": "【待填写：房屋地址；全包/半包/清包；合同约定总价】"},
            {"label": "约定工期、付款节点与已付金额", "value": f"【待填写：开竣工日期、已付工程款】，当前争议金额：{amount_str}"},
            {"label": "违约/恶意增项/质量问题详情", "value": facts},
            {"label": "是否需申请工程质量/造价鉴定", "value": "【待勾选：□是（附拟鉴定事项）  □否（已有明确修复报价/结算凭证）】"},
        ],
        "property": [
            {"label": "涉案不动产位置与权属关系", "value": "【待填写：小区楼栋房号、业主/承租人身份】"},
            {"label": "侵权/违约行为与发生时间", "value": facts},
            {"label": "物业/社区介入查勘情况", "value": "【待填写：物业查勘时间、渗漏源头确认情况、社区调解记录】"},
            {"label": "修复方案与直接损失明细", "value": f"【待填写：墙面/地板/家具修复报价单】，参考金额：{amount_str}"},
        ],
        "lending": [
            {"label": "借款合意与交付方式", "value": "【待填写：有无借条；银行转账/微信/支付宝实际出借日期与金额】"},
            {"label": "约定利率与还款期限", "value": "【待填写：是否约定年利率、约定还款日及已还款项明细】"},
            {"label": "逾期事实与催收经过", "value": facts},
            {"label": "尚欠本金与利息计算表", "value": f"【待填写：尚欠本金 + 利息/逾期利息起算日与利率】，参考总额：{amount_str}"},
        ],
        "general": [
            {"label": "合同订立时间、地点与主要内容", "value": "【待填写：合同名称、签署时间及核心权利义务】"},
            {"label": "价款支付与履约情况", "value": f"【待填写：已履行部分与违约部分】，争议金额参考：{amount_str}"},
            {"label": "违约事实与书面催告经过", "value": facts},
            {"label": "损失或违约金计算依据", "value": "【待填写：对应合同条款及实际损失凭证】"},
        ],
    }

    return {
        "doc_type": "civil_elements_complaint",
        "title": f"民事起诉状（要素式示范文本参考——{meta['cause_of_action']}）",
        "subtitle": f"适用场景：{meta['label']}（参照2024—2025年最高人民法院统一要素式民事起诉状表格结构）",
        "sections": [
            {
                "heading": "一、当事人信息",
                "rows": [
                    {"label": "原告（自然人）姓名", "value": claimant},
                    {"label": "原告身份信息与联系方式", "value": "【待填写：性别、出生日期、民族、身份证号、常住地址、手机号码】"},
                    {"label": "被告（企业/自然人）名称", "value": respondent},
                    {"label": "被告信用代码/身份证号与住所", "value": "【待填写：统一社会信用代码或身份证号、法定代表人、登记住所及电话】"},
                    {"label": "是否同意电子送达", "value": "□同意（送达手机号/微信号：________）  □不同意"},
                ],
            },
            {
                "heading": "二、诉讼请求和依据",
                "rows": [
                    {"label": "具体诉讼请求", "value": claims},
                    {"label": "请求标的额合计（参考）", "value": amount_str},
                    {"label": "诉讼费用承担请求", "value": "请求判令本案案件受理费及其他诉讼费用由被告承担。"},
                    {"label": "请求所依据的法律条款", "value": "、".join(meta["citations"])},
                ],
            },
            {
                "heading": "三、约定管辖、程序选择与诉讼保全",
                "rows": [
                    {"label": "合同有无管辖或仲裁条款", "value": "□无  □有（若有请如实填写具体约定法院/仲裁机构名称）"},
                    {"label": "小额诉讼程序参考评估", "value": small_claim_choice},
                    {"label": "是否申请财产保全", "value": "□暂不申请  □拟申请保全（需提供被告银行账户/房产/车辆等财产线索）"},
                    {"label": "是否愿意接受先行调解", "value": "□愿意在立案前/立案后接受法院组织调解  □不愿意"},
                ],
            },
            {
                "heading": "四、事实和理由（核心要素表）",
                "rows": element_rows_by_kind[meta["kind"]],
            },
            {
                "heading": "五、证据清单与具状签章",
                "rows": [
                    {"label": "拟提交证据目录", "value": "1. 身份/工商主体证明；2. 合同/订单/借条；3. 支付转账凭证；4. 违约/质量瑕疵/聊天催告记录；5. 金额计算明细表。"},
                    {"label": "受诉人民法院", "value": f"此致 {jurisdiction_label}【待填写：区/县】人民法院"},
                    {"label": "具状人签字与日期", "value": f"具状人：{claimant}　　日期：____年__月__日"},
                ],
            },
        ],
        "disclaimer": PLEADING_DISCLAIMER,
    }


def route_official_channels(
    payload: ChannelRouteRequest,
    registry: JurisdictionRegistry,
) -> dict[str, Any]:
    meta = _DISPUTE_META[payload.dispute_type]
    jurisdiction_label, small_claim_threshold_yuan, agreed_max = _resolve_jurisdiction(
        registry, payload.jurisdiction
    )

    escalation_ladder = _build_escalation_ladder(
        dispute_type=payload.dispute_type,
        kind=meta["kind"],
        amount_yuan=payload.amount_yuan,
        threshold=small_claim_threshold_yuan,
        agreed_max=agreed_max,
        jurisdiction_label=jurisdiction_label,
    )
    entity_lookup_guide = _build_entity_lookup_guide(meta["kind"])
    complaint_form_fields = _build_complaint_form_fields(
        dispute_type=payload.dispute_type,
        kind=meta["kind"],
        claimant_name=payload.claimant_name,
        respondent_name=payload.respondent_name,
        amount_yuan=payload.amount_yuan,
        facts_summary=payload.facts_summary,
        claims_summary=payload.claims_summary,
        jurisdiction_label=jurisdiction_label,
    )
    pleading_template = _build_pleading_template(
        dispute_type=payload.dispute_type,
        meta=meta,
        claimant_name=payload.claimant_name,
        respondent_name=payload.respondent_name,
        amount_yuan=payload.amount_yuan,
        facts_summary=payload.facts_summary,
        claims_summary=payload.claims_summary,
        jurisdiction_label=jurisdiction_label,
        small_claim_threshold_yuan=small_claim_threshold_yuan,
    )
    citations = [
        {"ref": ref, "summary": _CITATION_SUMMARIES[ref]}
        for ref in meta["citations"]
    ]

    return {
        "dispute_type": payload.dispute_type,
        "dispute_label": meta["label"],
        "jurisdiction_label": jurisdiction_label,
        "small_claim_threshold_yuan": small_claim_threshold_yuan,
        "escalation_ladder": escalation_ladder,
        "entity_lookup_guide": entity_lookup_guide,
        "complaint_form_fields": complaint_form_fields,
        "pleading_template": pleading_template,
        "citations": citations,
    }
