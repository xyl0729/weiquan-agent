"""Deterministic case battle-pack assembly engine & official filing checklist builder.

Aggregates only owner-scoped, session-scoped records:
- confirmed case facts (review_state == "confirmed" only; unconfirmed facts are never auto-filled),
- case workbench state (evidence, timeline, claims, reminders, saved document versions, revision),
- bound attachments for this session only (status == "bound" and session_id == sid).

Zero LLM calls, 100% deterministic, zero AI quota consumption.
Statute references come from ``app/tools/channels.py`` and ``app/tools/objections.py``.
Their source URLs and version dates come from exact records in the verified law library.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from app.agent.errors import SessionNotFoundError
from app.cases.metadata import read_metadata
from app.cases.review import CaseReviewService, OPTION_LABELS
from app.cases.workbench import PRIVATE_PATTERNS
from app.db.models import AttachmentRecord, SessionHistoryTurnRecord, SessionRecord
from app.history.service import SessionHistoryService, history_title
from app.jurisdiction.rules import JurisdictionRegistry
from app.privacy.outbound import _luhn
from app.retrieval.database import StatuteRecord, lookup_verified_statutes
from app.tools.channels import _CITATION_SUMMARIES, _resolve_jurisdiction
from app.tools.objections import OBJECTION_ITEMS, _CATEGORY_LABELS


BattlePackScenarioInput = Literal[
    "auto",
    "rental_deposit",
    "ecommerce_counterfeit",
    "labor_wage_dismissal",
    "general",
]
EffectiveScenario = Literal[
    "rental_deposit",
    "ecommerce_counterfeit",
    "labor_wage_dismissal",
    "general",
]
EvidenceImportance = Literal["required", "recommended"]
EvidenceMatchStatus = Literal["present", "partial", "missing"]
EvidenceAuditGrade = Literal["ready", "needs_gap_fill", "insufficient"]
PlatformId = Literal[
    "platform_12315",
    "court_online",
    "labor_inspection",
    "platform_12345",
]

BATTLE_PACK_DISCLAIMER = (
    "本维权作战包及官方平台逐栏填报清单仅用于整理本案已确认事实、证据目录与辅助填报，"
    "不构成律师代理意见，亦不构成对受理结果或裁判结果的承诺；正式提交前请核对当事人身份信息、"
    "金额计算口径、时效及受理平台最新要求。"
)
AI_DISCLOSURE_LABEL = "本内容由 AI 辅助生成，请核对后使用。"

_READY_EVIDENCE_STATUSES = frozenset({"collected", "ready", "submitted"})
_NON_AI_PROVIDERS = frozenset({"fake", "local"})

# Matches S0-3 frontend/src/utils/aiLabeling.ts markers
_AI_DISCLOSURE_RE = re.compile(
    r"^(?:本内容由 AI 辅助生成，请核对后使用。"
    r"|【说明】本分析报告由AI辅助生成[，。].*"
    r"|【提示】本草稿由AI根据输入事实起草[，。].*"
    r"|【免责提示】本报告由AI核对生成[，。].*"
    r"|声明：本(?:审阅分析由AI辅助工具|审查意见由AI辅助分析)生成[，。].*)$",
    re.MULTILINE,
)
_AI_DRAFT_MARKER_RE = re.compile(r"^【起草方式】AI智能起草", re.MULTILINE)
_AI_CONTENT_ID_RE = re.compile(r"^内容标识 ID：AIGC-[a-f0-9]{16}\s*$", re.MULTILINE)

# Redaction patterns (preserve dates, amounts, roles, and order/tracking numbers)
_DIGIT_TRANSLATION = str.maketrans("０１２３４５６７８９Ｘｘ", "0123456789Xx")
_ID_RE = re.compile(r"(?<![A-Za-z0-9])\d{17}[0-9Xx](?![A-Za-z0-9])")
_PHONE_RE = PRIVATE_PATTERNS["phone_matches"]
_EMAIL_RE = PRIVATE_PATTERNS["email_matches"]
_CARD_RE = re.compile(r"(?<![A-Za-z0-9])[1-9](?:[ \t\-‐‑–－−]?\d){15,18}(?![A-Za-z0-9])")
_LONG_DIGIT_RE = re.compile(r"(?<![A-Za-z0-9])\d(?:[ \t\-‐‑–－−]?\d){19,}(?![A-Za-z0-9])")
_DATE_TIME_RE = re.compile(
    r"(?<!\d)(?:19|20)\d{2}[-/.][01]?\d[-/.][0-3]?\d"
    r"(?:[ T][0-2]?\d(?::[0-5]\d){1,2})?(?!\d)"
)
_LABEL_END_RE = re.compile(
    r"[\s:：#=【（(]*(?:(?:为|是|如下(?:所示)?|见下(?:文|方|列)?)[\s:：#=【（(]*)?$"
)
_ID_LABEL_RE = re.compile(r"(?:身份证|居民身份证|证件)(?:号码|号)?$")
_CARD_LABEL_RE = re.compile(
    r"(?:银行卡|储蓄卡|借记卡|信用卡|收款卡|付款卡|打款卡|银行账号|银行账户|卡号)(?:号码|卡号|号)?$"
)
_ORDER_BUSINESS_PREFIX_RE = re.compile(
    r"(?:订单|订购|运单|快递|物流|交易|流水|合同|凭证|发票|票据|商品|案件|工单|证据|单据|售后|"
    r"order|tracking|shipment|invoice|reference)(?:\s*(?:编号|号码|号|单号|ID|No\.?))?"
    r"|(?:编号|单号|金额|价款|总价|人民币|¥|￥|RMB|CNY)",
    re.IGNORECASE,
)
_AMOUNT_SUFFIX_RE = re.compile(r"\s*(?:万?元|美元|人民币|[%％])")

# ---------------------------------------------------------------------------
# Strict Pydantic v2 Schemas
# ---------------------------------------------------------------------------


class BattlePackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: BattlePackScenarioInput = "auto"
    redact: bool = True


class BattlePackScenarioOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: EffectiveScenario
    label: str
    short_label: str
    description: str


class BattlePackConfirmedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    value: Any
    display_value: str
    source_turn_id: str | None = None


class BattlePackBoundAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    original_name: str
    media_type: str
    page_count: int | None = None
    turn_id: str
    confirmed_excerpt: str = ""


class BattlePackReminderItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    date: str
    done: bool


class BattlePackRedactionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    redacted: bool
    phone_matches: int = Field(ge=0)
    national_id_matches: int = Field(ge=0)
    email_matches: int = Field(ge=0)
    bank_card_matches: int = Field(ge=0)


class EvidenceAuditItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    importance: EvidenceImportance
    weight: int = Field(ge=1, le=100)
    proof_purpose: str
    how_to_obtain: str
    keywords: list[str]
    status: EvidenceMatchStatus
    matched_evidence: list[str]
    gap_advice: str


class EvidenceAuditReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    grade: EvidenceAuditGrade
    grade_label: str
    summary: str
    required_total: int = Field(ge=0)
    required_present: int = Field(ge=0)
    missing_required_count: int = Field(ge=0)
    items: list[EvidenceAuditItem]
    top_gaps: list[str] = Field(max_length=4)


class ChronologyTimelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    happened_on: str | None = None
    date_label: str
    title: str
    confirmed: bool
    notes: str
    linked_evidence_labels: list[str]


class EvidenceCatalogClaimLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    claim_title: str
    relation: Literal["supports", "opposes", "related"]
    relation_label: str
    locator: str


class EvidenceCatalogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=1)
    index_label: str
    source: Literal["workbench", "bound_attachment"]
    item_id: str
    attachment_id: str | None = None
    name: str
    status: str
    status_label: str
    purpose: str
    linked_claims: list[EvidenceCatalogClaimLink]
    notes: str


class ChronologyIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeline: list[ChronologyTimelineItem]
    evidence_catalog: list[EvidenceCatalogItem]


class BattlePackCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str
    summary: str


class BattlePackCitationMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_url: str | None = None
    effective_date: date | None = None


class FilingChecklistField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_id: str
    label: str
    value: str
    required: bool
    char_limit: int = Field(ge=1)
    char_count: int = Field(ge=0)
    over_limit: bool
    fill_tip: str


class PlatformFilingChecklist(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform_id: PlatformId
    platform_name: str
    official_entry: str
    recommended: bool
    applicable_note: str
    pre_submit_checks: list[str]
    citations: list[BattlePackCitation]
    fields: list[FilingChecklistField]


class SavedDocumentSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: str
    title: str
    output_format: Literal["document", "communication"] | None = None
    created_at: str
    source_turn_id: str
    body: str
    is_ai_draft: bool
    missing_fields: list[str]


class CommunicationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    key_points: list[str]
    draft_snippet: str


class RebuttalScripts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mild: str
    firm: str
    ultimatum: str


class RebuttalCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    category_label: str
    objection_quote: str
    legal_flaw: str
    trap_warning: str
    scripts: RebuttalScripts
    citations: list[str]


class DocumentsAndRebuttals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latest_version: SavedDocumentSnapshot | None = None
    communication_summary: CommunicationSummary
    rebuttals: list[RebuttalCard]
    disclaimer: str


class BattlePackResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    case_title: str
    latest_turn_id: str
    workbench_revision: int = Field(ge=0)
    snapshot_fingerprint: str = Field(min_length=16, max_length=64)
    generated_at: datetime
    requested_scenario: BattlePackScenarioInput
    detected_scenario: EffectiveScenario
    detected_scenario_label: str
    effective_scenario: EffectiveScenario
    effective_scenario_label: str
    available_scenarios: list[BattlePackScenarioOption]
    jurisdiction_label: str
    small_claim_threshold_yuan: float | None = None
    has_ai_content: bool
    ai_disclosure: str | None = None
    redacted: bool
    redaction_summary: BattlePackRedactionSummary
    confirmed_facts: list[BattlePackConfirmedFact]
    bound_attachments: list[BattlePackBoundAttachment]
    reminders: list[BattlePackReminderItem]
    document_versions_count: int = Field(ge=0)
    evidence_audit: EvidenceAuditReport
    chronology_index: ChronologyIndex
    filing_checklists: list[PlatformFilingChecklist]
    documents_and_rebuttals: DocumentsAndRebuttals
    citation_metadata: dict[str, BattlePackCitationMetadata] = Field(default_factory=dict)
    disclaimer: str


# ---------------------------------------------------------------------------
# Scenario Definitions & Evidence Requirements
# ---------------------------------------------------------------------------

SCENARIO_OPTIONS: tuple[BattlePackScenarioOption, ...] = (
    BattlePackScenarioOption(
        id="rental_deposit",
        label="租房押金 / 扣押金退租",
        short_label="租房押金",
        description="适用于房东、中介或长租公寓无故扣押金、以正常磨损拒退或退租结算争议。",
    ),
    BattlePackScenarioOption(
        id="ecommerce_counterfeit",
        label="网购假货 / 退一赔三 / 售后拒退",
        short_label="网购假货",
        description="适用于电商买到假冒伪劣商品、虚假宣传退一赔三、七天无理由拒退及平台推诿争议。",
    ),
    BattlePackScenarioOption(
        id="labor_wage_dismissal",
        label="劳动欠薪 / 违法辞退 / 加班费",
        short_label="劳动欠薪/辞退",
        description="适用于用人单位拖欠工资、拒付加班费、违法单方辞退、逼迫离职及未签合同争议。",
    ),
    BattlePackScenarioOption(
        id="general",
        label="通用维权场景",
        short_label="通用维权",
        description="适用于一般合同违约、预付退费、消费服务及其他民事维权材料整理与填报。",
    ),
)
_SCENARIO_LABELS: dict[EffectiveScenario, str] = {
    opt.id: opt.label for opt in SCENARIO_OPTIONS
}

_PLAYBOOK_TO_SCENARIO: dict[str, EffectiveScenario] = {
    "deposit_deduction": "rental_deposit",
    "rental_habitability": "rental_deposit",
    "counterfeit_goods": "ecommerce_counterfeit",
    "return_refused": "ecommerce_counterfeit",
    "labor_termination": "labor_wage_dismissal",
    "overtime_pay": "labor_wage_dismissal",
}

_SCENARIO_KEYWORDS: dict[EffectiveScenario, tuple[str, ...]] = {
    "rental_deposit": (
        "押金",
        "房东",
        "二房东",
        "租房",
        "退租",
        "退房",
        "租赁合同",
        "扣押金",
        "长租公寓",
        "房屋租赁",
        "自然损耗",
        "正常损耗",
    ),
    "ecommerce_counterfeit": (
        "假货",
        "退一赔三",
        "以假充真",
        "网购",
        "电商",
        "淘宝",
        "京东",
        "拼多多",
        "抖音",
        "小红书",
        "直播间",
        "七天无理由",
        "七日无理由",
        "拒退",
        "退货退款",
        "消法55条",
        "假冒伪劣",
        "旗舰店",
    ),
    "labor_wage_dismissal": (
        "欠薪",
        "拖欠工资",
        "违法辞退",
        "辞退",
        "裁员",
        "加班费",
        "劳动仲裁",
        "劳动合同",
        "离职证明",
        "逼迫离职",
        "自愿离职",
        "2n",
        "n+1",
        "工资流水",
        "用人单位",
        "试用期辞退",
    ),
    "general": (),
}

_EVIDENCE_REQUIREMENTS: dict[EffectiveScenario, tuple[dict[str, Any], ...]] = {
    "rental_deposit": (
        {
            "id": "rental_contract",
            "title": "住房租赁合同及补充协议",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明双方存在合法租赁关系、租期、月租金、押金数额及返还/扣减约定。",
            "how_to_obtain": "整理纸质合同原件每页拍照（含签章页与房屋交割清单），或从租房平台/中介APP导出完整电子合同PDF。",
            "keywords": ["租赁合同", "租房合同", "合同", "协议", "租约", "交割清单"],
            "confirmed_fact_keys": ["has_written_contract"],
        },
        {
            "id": "rental_payment_proof",
            "title": "押金与租金支付凭证",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明已实际向出租方或指定收款方支付押金及结清租金。",
            "how_to_obtain": "导出银行转账回单，或在微信「账单—常见问题—下载账单—用做证明材料」申请带公章电子凭证。",
            "keywords": ["押金", "转账", "付款", "支付", "收据", "收条", "流水", "账单", "凭证"],
            "confirmed_fact_keys": ["has_payment_proof"],
        },
        {
            "id": "rental_handover_media",
            "title": "入住与退租房屋现状影像及交接记录",
            "importance": "required",
            "weight": 20,
            "proof_purpose": "证明已按约腾退交还房屋且无非正常人为损坏，反驳房东以正常磨损扣押金。",
            "how_to_obtain": "归档入住与退租对比照片、带时间水印的清房全景视频、水电气表最终读数照片及钥匙归还记录。",
            "keywords": ["退房", "退租", "入住", "交接", "照片", "视频", "水电", "表读数", "钥匙", "验房", "影像"],
            "confirmed_fact_keys": ["has_checkout_photos"],
        },
        {
            "id": "rental_refusal_comms",
            "title": "房东/中介扣押金或拒退沟通与催告记录",
            "importance": "required",
            "weight": 15,
            "proof_purpose": "证明对方无正当理由拒绝退还押金以及承租人已尽到催告义务。",
            "how_to_obtain": "对微信/短信完整聊天记录进行录屏（从对方微信号/实名主页点入对话）并保存书面催告通知及送达记录。",
            "keywords": ["聊天", "微信", "短信", "录音", "通话", "拒退", "扣款", "沟通", "催告", "通知"],
            "confirmed_fact_keys": ["has_written_notice"],
        },
        {
            "id": "rental_counterparty_id",
            "title": "出租方身份信息或公寓企业工商公示件",
            "importance": "recommended",
            "weight": 10,
            "proof_purpose": "满足法院立案「明确被告」法定要件，确保诉状和12345反映指向准确责任主体。",
            "how_to_obtain": "个人房东核对合同身份证号/房产证或通过带章转账凭证确认实名；中介/公寓从国家企业信用信息公示系统截图打印。",
            "keywords": ["房东身份", "营业执照", "工商", "身份证", "房产证", "权属", "主体", "信用代码", "中介"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "rental_utility_settlement",
            "title": "水电燃气物业结清及维修费用核对材料",
            "importance": "recommended",
            "weight": 5,
            "proof_purpose": "证明无欠缴生活费用，并核对房东主张维修费是否缺乏正规票据或明显虚高。",
            "how_to_obtain": "截取缴费APP零欠费记录或物业结清确认；如房东发过维修报价/票据一并归档备查。",
            "keywords": ["水电", "燃气", "物业", "维修", "发票", "报价", "结清", "欠费"],
            "confirmed_fact_keys": ["landlord_has_receipt"],
        },
    ),
    "ecommerce_counterfeit": (
        {
            "id": "ecom_order_payment",
            "title": "订单详情、支付凭证与物流签收记录",
            "importance": "required",
            "weight": 20,
            "proof_purpose": "证明网络买卖合同成立、实付价款金额、交易日期及签收时间。",
            "how_to_obtain": "截取含完整订单编号、实付金额、下单与签收时间的订单页面，并保存支付宝/微信/银行扣款凭证或电子发票。",
            "keywords": ["订单", "付款", "支付", "交易", "物流", "签收", "快递", "发票", "账单"],
            "confirmed_fact_keys": ["has_payment_proof"],
        },
        {
            "id": "ecom_listing_snapshot",
            "title": "商品详情页宣传承诺与交易快照",
            "importance": "required",
            "weight": 15,
            "proof_purpose": "证明商家作出「正品保证」「假一赔十」或特定品牌型号承诺，防范商品下架灭失证据。",
            "how_to_obtain": "第一时间保存平台「订单交易快照」及商品详情页、宣传海报、直播回放录屏。",
            "keywords": ["商品页", "详情页", "宣传", "承诺", "正品", "旗舰", "直播", "快照", "录屏", "页面"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "ecom_unboxing_defect",
            "title": "开箱视频、商品实物及防伪/瑕疵对比影像",
            "importance": "required",
            "weight": 20,
            "proof_purpose": "证明所收实物与快递面单的同一性，以及存在假冒特征、做工粗糙、错发或质量缺陷。",
            "how_to_obtain": "保留带清晰快递面单的连续开箱视频、防伪码/序列号/吊牌近景照片及与正品细节对比图，妥善封存实物。",
            "keywords": ["开箱", "实物", "照片", "视频", "防伪", "包装", "标签", "瑕疵", "破损", "错发", "对比", "序列号"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "ecom_auth_proof",
            "title": "假货核验、品牌鉴定或第三方检测材料",
            "importance": "required",
            "weight": 20,
            "proof_purpose": "作为认定以假充真或消费欺诈（退一赔三）的核心客观依据。",
            "how_to_obtain": "通过品牌官方防伪系统查询录屏、品牌方书面/邮件真伪说明、合规第三方检测报告或市场监管查处回复固定证据。",
            "keywords": ["鉴定", "检测", "真伪", "核验", "假货", "品牌方", "质检", "报告", "溯源", "鉴别"],
            "confirmed_fact_keys": ["has_authentication_evidence"],
        },
        {
            "id": "ecom_seller_license",
            "title": "商家营业执照亮照及主体信息截图",
            "importance": "required",
            "weight": 15,
            "proof_purpose": "满足全国 12315 投诉及法院起诉对被投诉/被告企业全称和经营住所的必填要求。",
            "how_to_obtain": "在电商店铺主页点击「店铺资质/证照信息/亮照」截图；若商家未公示或模糊，书面要求平台客服披露并留痕。",
            "keywords": ["营业执照", "资质", "亮照", "店铺主体", "企业名称", "工商", "信用代码", "主体"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "ecom_aftersale_comms",
            "title": "商家拒退聊天记录与平台客服介入反馈",
            "importance": "recommended",
            "weight": 10,
            "proof_purpose": "证明消费者已在法定期限内提出售后/赔付主张，商家无理拒绝且平台处理未解决争议。",
            "how_to_obtain": "完整截取与店铺客服、平台官方客服的对话记录及售后工单编号、驳回页面。",
            "keywords": ["客服", "售后", "聊天", "拒退", "平台介入", "投诉", "12315", "工单", "回复"],
            "confirmed_fact_keys": [],
        },
    ),
    "labor_wage_dismissal": (
        {
            "id": "labor_relationship_proof",
            "title": "劳动合同、入职 Offer 或事实劳动关系证明",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明劳动关系存续、入职时间、工作岗位及约定薪酬，或证明未签书面劳动合同事实。",
            "how_to_obtain": "归档劳动合同、入职通知书（Offer）、工牌、社保参保缴费明细、工作群及OA在职信息截图。",
            "keywords": ["劳动合同", "入职", "offer", "工牌", "社保", "公积金", "劳动关系", "在职"],
            "confirmed_fact_keys": ["has_written_contract", "has_employment_evidence"],
        },
        {
            "id": "labor_wage_bank_flow",
            "title": "近 12 个月银行工资流水、工资条与个税记录",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "确定欠薪数额及离职前 12 个月平均工资基数（用于核算 N/2N 及加班费基数）。",
            "how_to_obtain": "在银行APP导出带电子章的近12个月工资卡交易流水，并截取个人所得税APP「收入纳税明细」与历史工资条。",
            "keywords": ["工资", "流水", "银行", "个税", "工资条", "薪资", "发薪", "报酬", "欠薪", "转账"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "labor_core_fact_proof",
            "title": "辞退通知、逼迫离职记录或加班派工/考勤证据",
            "importance": "required",
            "weight": 20,
            "proof_purpose": "证明用人单位单方解除/违法辞退事实，或证明单位安排加班与实际加班时长。",
            "how_to_obtain": "保存辞退通知书、谈话录音、被移出工作群/关闭门禁和OA权限带时间截图；加班纠纷须保存派工聊天、打卡记录与工作成果时间戳。",
            "keywords": ["辞退", "解除", "通知", "录音", "加班", "打卡", "考勤", "派工", "移出", "工作群", "权限", "排班"],
            "confirmed_fact_keys": ["has_employer_notice", "has_overtime_records"],
        },
        {
            "id": "labor_employer_entity",
            "title": "用人单位工商公示信息（企业全称/统一社会信用代码）",
            "importance": "required",
            "weight": 15,
            "proof_purpose": "满足劳动监察投诉及劳动仲裁立案对被申请人准确工商主体的强制要求，避免误告关联公司。",
            "how_to_obtain": "核对合同公章、社保参保单位与个税扣缴义务人全称，并在国家企业信用信息公示系统（gsxt.gov.cn）截图打印。",
            "keywords": ["工商", "营业执照", "信用代码", "企查查", "公示", "公司信息", "用人单位", "扣缴义务人", "参保单位"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "labor_written_demand",
            "title": "书面催告、被迫解除通知及送达凭证",
            "importance": "recommended",
            "weight": 10,
            "proof_purpose": "固定主张权利时间点（可依法中断一年仲裁时效），或作为《劳动合同法》第38条被迫解除的书面送达依据。",
            "how_to_obtain": "通过EMS邮寄（面单注明文件名称）或向公司官方HR邮箱发送书面通知，并保留签收截图与发送记录。",
            "keywords": ["催告", "被迫解除", "ems", "邮寄", "邮件", "送达", "律师函", "通知书", "微信"],
            "confirmed_fact_keys": ["has_written_notice"],
        },
        {
            "id": "labor_amount_sheet",
            "title": "欠薪/加班费/经济补偿（N/2N）明细核算表",
            "importance": "recommended",
            "weight": 5,
            "proof_purpose": "让仲裁员或监察员一目了然核对每项请求的计算基数、起止日期与合计金额。",
            "how_to_obtain": "按月份逐行列出应发、实发、差额及加班时长/工龄计算过程，并附对应工资与考勤证据编号。",
            "keywords": ["明细", "计算", "核算", "清单", "2n", "n+1", "补偿", "赔偿", "表格"],
            "confirmed_fact_keys": [],
        },
    ),
    "general": (
        {
            "id": "gen_contract_agreement",
            "title": "合同、协议或交易约定记录",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明双方权利义务关系、履行标准、期限及违约责任约定。",
            "how_to_obtain": "归档书面合同、电子协议、订单详情、借条或明确约定核心条款的聊天确认记录。",
            "keywords": ["合同", "协议", "订单", "约定", "借条", "欠条", "条款", "报价"],
            "confirmed_fact_keys": ["has_written_contract"],
        },
        {
            "id": "gen_payment_delivery",
            "title": "付款转账凭证与履约交付记录",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明己方已依约付款或履约，明确争议标的金额。",
            "how_to_obtain": "导出银行/微信/支付宝带公章电子转账凭证、收据、发票或交付签收记录。",
            "keywords": ["付款", "转账", "支付", "流水", "发票", "收据", "凭证", "交付", "账单"],
            "confirmed_fact_keys": ["has_payment_proof"],
        },
        {
            "id": "gen_breach_proof",
            "title": "对方违约、质量瑕疵或侵权事实证据",
            "importance": "required",
            "weight": 25,
            "proof_purpose": "证明对方未按约履行、拒绝退款或造成实际损失的客观事实。",
            "how_to_obtain": "留存现场照片、连续视频、检测/查勘记录、停业通知、损失报价单或第三方证明材料。",
            "keywords": ["违约", "损坏", "瑕疵", "照片", "视频", "现场", "报告", "记录", "停业", "拒退"],
            "confirmed_fact_keys": [],
        },
        {
            "id": "gen_comms_demand",
            "title": "沟通协商与书面催告送达记录",
            "importance": "required",
            "weight": 15,
            "proof_purpose": "证明已向对方提出明确主张、对方推诿拒绝，并可用于固定催告日期。",
            "how_to_obtain": "保存微信/短信完整录屏、通话录音及书面催告函的邮寄签收凭证。",
            "keywords": ["聊天", "微信", "短信", "邮件", "催告", "沟通", "录音", "通知", "回复"],
            "confirmed_fact_keys": ["has_written_notice"],
        },
        {
            "id": "gen_counterparty_info",
            "title": "对方主体身份或企业工商登记信息",
            "importance": "recommended",
            "weight": 10,
            "proof_purpose": "满足行政投诉及法院立案的明确被投诉人/被告信息要求。",
            "how_to_obtain": "企业主体从国家企业信用信息公示系统截图；自然人核对合同身份信息或申请转账电子凭证。",
            "keywords": ["营业执照", "工商", "身份证", "主体", "信用代码", "实名", "地址"],
            "confirmed_fact_keys": [],
        },
    ),
}


# ---------------------------------------------------------------------------
# Redaction Engine (phones, 18-digit national IDs, emails, bank cards)
# ---------------------------------------------------------------------------


def _looks_like_national_id_date(digits18: str) -> bool:
    if len(digits18) != 18 or digits18[0] == "0":
        return False
    try:
        year = int(digits18[6:10])
        month = int(digits18[10:12])
        day = int(digits18[12:14])
        if not 1900 <= year <= 2099:
            return False
        date(year, month, day)
        return True
    except ValueError:
        return False


def _prefix_before(text: str, start: int) -> str:
    return _LABEL_END_RE.sub("", text[max(0, start - 40):start])


def _is_protected_business_number(text: str, start: int, end: int, prefix: str) -> bool:
    if _ID_LABEL_RE.search(prefix) or _CARD_LABEL_RE.search(prefix):
        return False
    if any(m.end() == len(prefix) for m in _ORDER_BUSINESS_PREFIX_RE.finditer(prefix)):
        return True
    if _AMOUNT_SUFFIX_RE.match(text, end) is not None:
        return True
    if re.match(r"[.,，．]\d", text[end:]) is not None:
        return True
    return False


def _find_redaction_edits(text: str) -> tuple[list[tuple[int, int, str, str]], dict[str, int]]:
    """Return non-overlapping (start, end, replacement, kind) edits and match counts."""
    if not text:
        return [], {
            "phone_matches": 0,
            "national_id_matches": 0,
            "email_matches": 0,
            "bank_card_matches": 0,
        }

    normalized = text.translate(_DIGIT_TRANSLATION)
    candidates: list[tuple[int, int, str, str]] = []

    # 1. Emails
    for match in _EMAIL_RE.finditer(text):
        candidates.append((match.start(), match.end(), "[邮箱已隐藏]", "email_matches"))

    # 2. 18-digit national IDs
    id_spans: list[tuple[int, int]] = []
    for match in _ID_RE.finditer(normalized):
        start, end = match.span()
        prefix = _prefix_before(text, start)
        is_explicit_id = _ID_LABEL_RE.search(prefix) is not None
        if not is_explicit_id and _is_protected_business_number(text, start, end, prefix):
            continue
        if is_explicit_id or _looks_like_national_id_date(match.group()):
            id_spans.append((start, end))
            candidates.append((start, end, "[身份证号已隐藏]", "national_id_matches"))

    # 3. Bank card numbers (16-19 digits, optional spaces/dashes)
    date_spans = [m.span() for m in _DATE_TIME_RE.finditer(normalized)]
    long_spans = [m.span() for m in _LONG_DIGIT_RE.finditer(normalized)]
    blocked_for_cards = [*id_spans, *date_spans, *long_spans]
    for match in _CARD_RE.finditer(normalized):
        start, end = match.span()
        if any(start < high and low < end for low, high in blocked_for_cards):
            continue
        digits = re.sub(r"\D", "", match.group())
        if len(digits) < 16 or len(digits) > 19 or len(set(digits)) <= 1:
            continue
        prefix = _prefix_before(text, start)
        if _ID_LABEL_RE.search(prefix):
            continue
        is_explicit_card = _CARD_LABEL_RE.search(prefix) is not None
        if not is_explicit_card and _is_protected_business_number(text, start, end, prefix):
            continue
        if is_explicit_card or _luhn(digits) or digits.startswith("62"):
            candidates.append((start, end, "[银行卡号已隐藏]", "bank_card_matches"))

    # 4. Phone numbers (China 11-digit mobile, optional +86)
    for match in _PHONE_RE.finditer(normalized):
        start, end = match.span()
        prefix = _prefix_before(text, start)
        if _is_protected_business_number(text, start, end, prefix):
            continue
        candidates.append((start, end, "[手机号已隐藏]", "phone_matches"))

    # Resolve overlaps deterministically (earliest start, longest span wins)
    edits: list[tuple[int, int, str, str]] = []
    counts = {
        "phone_matches": 0,
        "national_id_matches": 0,
        "email_matches": 0,
        "bank_card_matches": 0,
    }
    cursor = 0
    for start, end, replacement, kind in sorted(candidates, key=lambda item: (item[0], -item[1])):
        if start < cursor:
            continue
        edits.append((start, end, replacement, kind))
        counts[kind] += 1
        cursor = end
    return edits, counts


def redact_battle_pack_text(text: str) -> tuple[str, dict[str, int]]:
    """Redact phones, 18-digit national IDs, emails, and bank card numbers while
    preserving dates, monetary amounts, party roles, and order/tracking numbers.
    """
    edits, counts = _find_redaction_edits(text)
    if not edits:
        return text, counts
    parts: list[str] = []
    cursor = 0
    for start, end, replacement, _ in edits:
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts), counts


class _TextRedactor:
    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled
        self.counts: dict[str, int] = {
            "phone_matches": 0,
            "national_id_matches": 0,
            "email_matches": 0,
            "bank_card_matches": 0,
        }

    def apply(self, text: str) -> str:
        if not text:
            return text
        redacted, counts = redact_battle_pack_text(text)
        for key, value in counts.items():
            self.counts[key] += value
        return redacted if self.enabled else text

    def summary(self) -> BattlePackRedactionSummary:
        return BattlePackRedactionSummary(
            redacted=self.enabled,
            phone_matches=self.counts["phone_matches"],
            national_id_matches=self.counts["national_id_matches"],
            email_matches=self.counts["email_matches"],
            bank_card_matches=self.counts["bank_card_matches"],
        )


# ---------------------------------------------------------------------------
# Helpers: AI detection, scenario detection, value formatting
# ---------------------------------------------------------------------------


def _is_ai_draft_text(body: str, notice: str = "") -> bool:
    combined = f"{body}\n{notice}"
    return bool(
        _AI_DISCLOSURE_RE.search(body)
        or _AI_DRAFT_MARKER_RE.search(combined)
        or _AI_CONTENT_ID_RE.search(combined)
    )


def _detect_has_ai_content(
    records: Sequence[SessionHistoryTurnRecord],
    versions: Sequence[Mapping[str, Any]],
) -> bool:
    for record in records:
        response = record.turn.response or {}
        usage = response.get("usage") if isinstance(response.get("usage"), Mapping) else {}
        provider = usage.get("provider") or record.turn.provider_name
        degraded = bool(response.get("degraded"))
        if (
            isinstance(provider, str)
            and provider.strip()
            and provider.strip().lower() not in _NON_AI_PROVIDERS
            and not degraded
        ):
            return True
    for version in versions:
        body = str(version.get("body") or "")
        metadata = version.get("metadata") if isinstance(version.get("metadata"), Mapping) else {}
        notice = str(metadata.get("notice") or "")
        if _is_ai_draft_text(body, notice):
            return True
    return False


def _format_yuan(value: Any) -> str | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if float(value).is_integer():
        return f"{int(value):,} 元"
    return f"{float(value):,.2f} 元"


def _format_fact_value(
    key: str,
    value: Any,
    *,
    slot_type: str,
    value_labels: Mapping[str, Sequence[str]] | None = None,
) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if slot_type == "number" and isinstance(value, (int, float)):
        if key == "tenure_months":
            num = int(value) if float(value).is_integer() else round(float(value), 2)
            return f"{num} 个月"
        formatted = _format_yuan(value)
        if formatted is not None:
            return formatted
    if isinstance(value, str):
        if value in OPTION_LABELS:
            return str(OPTION_LABELS[value])
        if value_labels and value in value_labels and value_labels[value]:
            return str(value_labels[value][0])
        return value
    return str(value)


def _detect_scenario(
    session: SessionRecord,
    records: Sequence[SessionHistoryTurnRecord],
    active_scenario_id: str | None,
    confirmed_facts: Sequence[BattlePackConfirmedFact],
    workbench: Mapping[str, Any],
    case_title: str,
) -> EffectiveScenario:
    # 1. Explicit playbook/topic routing takes priority when it maps to one of the 3 scenarios
    latest_response = records[-1].turn.response or {}
    coverage = latest_response.get("coverage") if isinstance(latest_response.get("coverage"), Mapping) else {}
    topic_id = coverage.get("topic_id") if isinstance(coverage.get("topic_id"), str) else None

    for candidate in (active_scenario_id, session.scenario_id, topic_id):
        if candidate and candidate in _PLAYBOOK_TO_SCENARIO:
            return _PLAYBOOK_TO_SCENARIO[candidate]

    # If routed to another specialized known playbook (e.g. prepaid_card, property_neighbor,
    # food_safety_claim, renovation_default, auto_renewal, training_refund), stay general.
    known_other_playbooks = {
        "prepaid_card",
        "training_refund",
        "auto_renewal",
        "food_safety_claim",
        "renovation_default",
        "property_neighbor",
        "small_claim_procedure",
    }
    if active_scenario_id in known_other_playbooks or session.scenario_id in known_other_playbooks:
        return "general"

    # 2. Deterministic keyword scoring across title, confirmed facts, user messages, and workbench
    corpus_parts: list[str] = [case_title]
    for fact in confirmed_facts:
        corpus_parts.append(f"{fact.label} {fact.display_value}")
    for record in records:
        corpus_parts.append(record.turn.user_message)
    for item in workbench.get("evidence") or ():
        corpus_parts.append(f"{item.get('name', '')} {item.get('purpose', '')} {item.get('notes', '')}")
    for item in workbench.get("claims") or ():
        corpus_parts.append(f"{item.get('title', '')} {item.get('gaps', '')}")
    for item in workbench.get("timeline") or ():
        corpus_parts.append(f"{item.get('title', '')} {item.get('notes', '')}")
    corpus = " ".join(corpus_parts).casefold()

    best_scenario: EffectiveScenario = "general"
    best_score = 0
    for scenario_id in ("rental_deposit", "ecommerce_counterfeit", "labor_wage_dismissal"):
        keywords = _SCENARIO_KEYWORDS[scenario_id]
        hits = sum(1 for kw in keywords if kw in corpus)
        if hits > best_score:
            best_score = hits
            best_scenario = scenario_id
    return best_scenario


def _compute_snapshot_fingerprint(
    *,
    session_id: str,
    latest_turn_id: str,
    workbench_revision: int,
    bound_attachment_ids: Sequence[str],
) -> str:
    canonical = json.dumps(
        {
            "session_id": session_id,
            "latest_turn_id": latest_turn_id,
            "workbench_revision": int(workbench_revision),
            "bound_attachment_ids": sorted(set(bound_attachment_ids)),
        },
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _collect_bound_attachments(
    *,
    records: Sequence[SessionHistoryTurnRecord],
    session_id: str,
    owner_id: str,
) -> list[AttachmentRecord]:
    seen: set[str] = set()
    collected: list[AttachmentRecord] = []
    for record in records:
        for att in record.attachments:
            if (
                att.status != "bound"
                or att.session_id != session_id
                or att.owner_id != owner_id
                or att.id in seen
            ):
                continue
            seen.add(att.id)
            collected.append(att)
    return collected


# ---------------------------------------------------------------------------
# Evidence Audit & Chronology Index
# ---------------------------------------------------------------------------


def _build_evidence_audit(
    *,
    scenario: EffectiveScenario,
    workbench_evidence: Sequence[Mapping[str, Any]],
    bound_attachments: Sequence[AttachmentRecord],
    confirmed_facts_by_key: Mapping[str, BattlePackConfirmedFact],
    redactor: _TextRedactor,
) -> EvidenceAuditReport:
    requirements = _EVIDENCE_REQUIREMENTS[scenario]
    bound_by_id = {att.id: att for att in bound_attachments}

    audit_items: list[EvidenceAuditItem] = []
    total_weight = sum(int(req["weight"]) for req in requirements)
    earned_weight = 0.0

    for req in requirements:
        keywords = [kw.casefold() for kw in req["keywords"]]
        present_hits: list[str] = []
        partial_hits: list[str] = []
        linked_attachment_hits: set[str] = set()

        # Source 1: Workbench evidence ledger
        for item in workbench_evidence:
            name = str(item.get("name") or "")
            purpose = str(item.get("purpose") or "")
            notes = str(item.get("notes") or "")
            status = str(item.get("status") or "missing")
            attachment_id = str(item["attachment_id"]) if item.get("attachment_id") else None
            haystack = f"{name} {purpose} {notes}".casefold()
            if attachment_id and attachment_id in bound_by_id:
                bound_att = bound_by_id[attachment_id]
                haystack += f" {bound_att.original_name} {bound_att.confirmed_text or ''}".casefold()

            if any(kw in haystack for kw in keywords):
                safe_name = redactor.apply(name)
                is_ready = status in _READY_EVIDENCE_STATUSES or (
                    attachment_id is not None and attachment_id in bound_by_id
                )
                if is_ready:
                    if safe_name and safe_name not in present_hits:
                        present_hits.append(safe_name)
                    if attachment_id:
                        linked_attachment_hits.add(attachment_id)
                else:
                    label = f"{safe_name}（台账待补）"
                    if safe_name and label not in partial_hits:
                        partial_hits.append(label)

        # Source 2: Bound attachments for this case
        for att in bound_attachments:
            if att.id in linked_attachment_hits:
                continue
            haystack = f"{att.original_name} {att.confirmed_text or ''}".casefold()
            if any(kw in haystack for kw in keywords):
                safe_name = redactor.apply(att.original_name)
                if safe_name not in present_hits:
                    present_hits.append(safe_name)

        # Source 3: Explicitly confirmed facts (never unconfirmed!)
        for fact_key in req.get("confirmed_fact_keys", ()):
            fact = confirmed_facts_by_key.get(fact_key)
            if fact is not None and fact.value is True:
                marker = f"已确认事实：{fact.label}"
                if marker not in partial_hits:
                    partial_hits.append(marker)

        if present_hits:
            match_status: EvidenceMatchStatus = "present"
            matched_evidence = present_hits
            earned_weight += float(req["weight"])
            gap_advice = "本项要件已匹配到本案已备证据或已绑定材料，提交前请核对清晰度与完整性。"
        elif partial_hits:
            match_status = "partial"
            matched_evidence = partial_hits
            earned_weight += float(req["weight"]) * 0.5
            gap_advice = f"当前仅有待补台账记录或事实确认，尚未上传/标记原件已备；{req['how_to_obtain']}"
        else:
            match_status = "missing"
            matched_evidence = []
            gap_advice = req["how_to_obtain"]

        audit_items.append(
            EvidenceAuditItem(
                id=req["id"],
                title=req["title"],
                importance=req["importance"],
                weight=int(req["weight"]),
                proof_purpose=req["proof_purpose"],
                how_to_obtain=req["how_to_obtain"],
                keywords=list(req["keywords"]),
                status=match_status,
                matched_evidence=matched_evidence,
                gap_advice=gap_advice,
            )
        )

    score = min(100, max(0, round((earned_weight / total_weight) * 100))) if total_weight > 0 else 0
    required_items = [item for item in audit_items if item.importance == "required"]
    required_total = len(required_items)
    required_present = sum(1 for item in required_items if item.status == "present")
    missing_required_count = sum(1 for item in required_items if item.status == "missing")
    present_count = sum(1 for item in audit_items if item.status == "present")
    partial_count = sum(1 for item in audit_items if item.status == "partial")
    missing_count = sum(1 for item in audit_items if item.status == "missing")

    if score >= 80 and missing_required_count == 0:
        grade: EvidenceAuditGrade = "ready"
        grade_label = "核心证据较齐备，可准备提交"
    elif score >= 45:
        grade = "needs_gap_fill"
        grade_label = "基础证据已具雏形，仍需补齐关键缺口"
    else:
        grade = "insufficient"
        grade_label = "关键证据明显不足，建议先完成取证固化"

    summary = (
        f"本案（{_SCENARIO_LABELS[scenario]}）证据链完整度参考评分 {score}/100："
        f"共 {len(audit_items)} 项要件，已备 {present_count} 项、待完善 {partial_count} 项、缺失 {missing_count} 项"
        f"（其中必备要件缺口 {missing_required_count} 项）。"
        "本评分仅客观反映材料齐备度，不构成胜诉承诺或裁判结果预测。"
    )

    gap_candidates = [item for item in audit_items if item.status != "present"]
    gap_candidates.sort(
        key=lambda item: (
            0 if item.importance == "required" else 1,
            0 if item.status == "missing" else 1,
            -item.weight,
            item.id,
        )
    )
    top_gaps = [
        f"【{'必备' if item.importance == 'required' else '建议'}】"
        f"{'补齐' if item.status == 'missing' else '完善'}「{item.title}」：{item.gap_advice}"
        for item in gap_candidates[:4]
    ]

    return EvidenceAuditReport(
        score=score,
        grade=grade,
        grade_label=grade_label,
        summary=summary,
        required_total=required_total,
        required_present=required_present,
        missing_required_count=missing_required_count,
        items=audit_items,
        top_gaps=top_gaps,
    )


def _build_chronology_index(
    *,
    workbench: Mapping[str, Any],
    bound_attachments: Sequence[AttachmentRecord],
    redactor: _TextRedactor,
) -> ChronologyIndex:
    relation_labels: dict[str, str] = {
        "supports": "支持",
        "opposes": "反驳",
        "related": "仅相关",
    }

    # Build reverse index: evidence_id -> linked claims
    claims_by_evidence: dict[str, list[EvidenceCatalogClaimLink]] = {}
    for claim in workbench.get("claims") or ():
        claim_id = str(claim["id"])
        claim_title = redactor.apply(str(claim.get("title") or ""))
        for link in claim.get("links") or ():
            ev_id = str(link["evidence_id"])
            rel = str(link.get("relation") or "related")
            if rel not in relation_labels:
                rel = "related"
            claims_by_evidence.setdefault(ev_id, []).append(
                EvidenceCatalogClaimLink(
                    claim_id=claim_id,
                    claim_title=claim_title,
                    relation=rel,  # type: ignore[arg-type]
                    relation_label=relation_labels[rel],
                    locator=redactor.apply(str(link.get("locator") or "")),
                )
            )

    catalog: list[EvidenceCatalogItem] = []
    evidence_label_by_id: dict[str, str] = {}
    logged_attachment_ids: set[str] = set()

    for idx, item in enumerate(workbench.get("evidence") or (), start=1):
        ev_id = str(item["id"])
        att_id = str(item["attachment_id"]) if item.get("attachment_id") else None
        if att_id:
            logged_attachment_ids.add(att_id)
        raw_status = str(item.get("status") or "missing")
        status_label = "已备" if raw_status in _READY_EVIDENCE_STATUSES else "待补"
        safe_name = redactor.apply(str(item.get("name") or ""))
        index_label = f"证据 {idx}"
        evidence_label_by_id[ev_id] = f"{index_label}：{safe_name}"
        catalog.append(
            EvidenceCatalogItem(
                index=idx,
                index_label=index_label,
                source="workbench",
                item_id=ev_id,
                attachment_id=att_id,
                name=safe_name,
                status=raw_status,
                status_label=status_label,
                purpose=redactor.apply(str(item.get("purpose") or "")),
                linked_claims=claims_by_evidence.get(ev_id, []),
                notes=redactor.apply(str(item.get("notes") or "")),
            )
        )

    # Append bound attachments of THIS case not yet logged in workbench evidence
    next_idx = len(catalog) + 1
    for att in bound_attachments:
        if att.id in logged_attachment_ids:
            continue
        safe_name = redactor.apply(att.original_name)
        index_label = f"证据 {next_idx}"
        pages = f"{att.page_count} 页" if att.page_count else "页数未标注"
        catalog.append(
            EvidenceCatalogItem(
                index=next_idx,
                index_label=index_label,
                source="bound_attachment",
                item_id=att.id,
                attachment_id=att.id,
                name=safe_name,
                status="collected",
                status_label="已绑定材料",
                purpose="本案已发送并绑定的原始材料（建议在证据台账补充证明目的）",
                linked_claims=[],
                notes=f"来源：本案对话绑定附件（{pages}）",
            )
        )
        next_idx += 1

    # Sort timeline ascending by happened_on (None last, tie-break by id)
    raw_timeline = list(workbench.get("timeline") or ())
    raw_timeline.sort(
        key=lambda x: (x.get("happened_on") is None, str(x.get("happened_on") or ""), str(x.get("id") or ""))
    )
    timeline_items: list[ChronologyTimelineItem] = []
    for event in raw_timeline:
        happened_on = str(event["happened_on"]) if event.get("happened_on") else None
        linked_labels = [
            evidence_label_by_id[str(ev_id)]
            for ev_id in (event.get("evidence_ids") or ())
            if str(ev_id) in evidence_label_by_id
        ]
        timeline_items.append(
            ChronologyTimelineItem(
                id=str(event["id"]),
                happened_on=happened_on,
                date_label=happened_on or "日期待补",
                title=redactor.apply(str(event.get("title") or "")),
                confirmed=bool(event.get("confirmed")),
                notes=redactor.apply(str(event.get("notes") or "")),
                linked_evidence_labels=linked_labels,
            )
        )

    return ChronologyIndex(timeline=timeline_items, evidence_catalog=catalog)


# ---------------------------------------------------------------------------
# Official Platform Filing Checklists (3 High-Frequency Scenarios + General)
# ---------------------------------------------------------------------------


def _citations_from_channels(refs: Sequence[str]) -> list[BattlePackCitation]:
    return [BattlePackCitation(ref=ref, summary=_CITATION_SUMMARIES[ref]) for ref in refs]


def _citation_metadata(record: StatuteRecord | None) -> BattlePackCitationMetadata:
    if record is None:
        return BattlePackCitationMetadata()

    try:
        url = urlsplit(record.source_url)
        official_source = (
            url.scheme == "https"
            and (url.hostname or "").endswith(".gov.cn")
            and url.username is None
            and url.password is None
        )
    except ValueError:
        official_source = False
    try:
        version_date = date.fromisoformat(record.effective_date)
        if version_date.isoformat() != record.effective_date:
            version_date = None
    except ValueError:
        version_date = None

    return BattlePackCitationMetadata(
        source_url=record.source_url if official_source else None,
        effective_date=version_date,
    )


def _make_field(
    *,
    field_id: str,
    label: str,
    raw_value: str,
    required: bool,
    char_limit: int,
    fill_tip: str,
    redactor: _TextRedactor,
) -> FilingChecklistField:
    value = redactor.apply(raw_value.strip())
    char_count = len(value)
    return FilingChecklistField(
        field_id=field_id,
        label=label,
        value=value,
        required=required,
        char_limit=char_limit,
        char_count=char_count,
        over_limit=char_count > char_limit,
        fill_tip=fill_tip,
    )


def _format_evidence_list_text(catalog: Sequence[EvidenceCatalogItem]) -> str:
    if not catalog:
        return "[待补充：请先在工作台登记或上传本案证据，再按「证据 1、证据 2…」顺序填入证明目的]"
    lines = []
    for item in catalog:
        purpose = item.purpose or "证明本案相关事实"
        lines.append(f"{item.index_label}：{item.name}（{item.status_label}）—— 证明目的：{purpose}")
    return "\n".join(lines)


def _format_timeline_lines(timeline: Sequence[ChronologyTimelineItem]) -> str:
    if not timeline:
        return ""
    lines = []
    for event in timeline:
        note = f"（{event.notes}）" if event.notes else ""
        ev_refs = f"[关联：{'、'.join(event.linked_evidence_labels)}]" if event.linked_evidence_labels else ""
        lines.append(f"- {event.date_label}：{event.title}{note}{ev_refs}")
    return "\n".join(lines)


def _build_filing_checklists(
    *,
    scenario: EffectiveScenario,
    confirmed_facts_by_key: Mapping[str, BattlePackConfirmedFact],
    chronology: ChronologyIndex,
    jurisdiction_label: str,
    small_claim_threshold_yuan: float | None,
    redactor: _TextRedactor,
) -> list[PlatformFilingChecklist]:
    def fact_val(key: str) -> Any:
        fact = confirmed_facts_by_key.get(key)
        return fact.value if fact is not None else None

    def fact_display(key: str) -> str | None:
        fact = confirmed_facts_by_key.get(key)
        return fact.display_value if fact is not None else None

    evidence_text = _format_evidence_list_text(chronology.evidence_catalog)
    timeline_text = _format_timeline_lines(chronology.timeline)
    threshold_hint = (
        f"（{jurisdiction_label}法定小额诉讼参考门槛约 {small_claim_threshold_yuan:,.0f} 元）"
        if small_claim_threshold_yuan is not None
        else "（具体小额诉讼门槛请以当地基层法院当年公示标准为准）"
    )

    if scenario == "rental_deposit":
        deposit_str = fact_display("deposit_amount") or "[待补充：实付押金总额（元）]"
        withheld_str = fact_display("withheld_amount") or "[待补充：房东/二房东拒退或扣减的押金金额（元）]"
        lease_end_str = fact_display("lease_end_date") or "[待补充：合同到期/实际退租交接日期]"
        reason_str = fact_display("landlord_reason") or "[待补充：房东给出的扣款理由或无正当理由拒退情况]"
        deduct_term = fact_val("contract_has_deduction_term")
        deduct_clause = (
            "租赁合同对上述情形未约定扣减押金条款。"
            if deduct_term is False
            else "租赁合同虽有扣减约定，但对方未提供合理损失与正规维修凭证。"
            if deduct_term is True
            else "[待补充：租赁合同关于押金返还时间及扣减情形的具体约定]"
        )
        damage_desc = fact_display("damage_description")
        damage_clause = f"争议房屋部位说明：{damage_desc}。" if damage_desc else ""
        timeline_block = f"\n关键时间线：\n{timeline_text}" if timeline_text else ""

        court_claims = (
            f"1. 判令被告立即向原告返还房屋租赁押金本金 {withheld_str}；\n"
            f"2. 判令被告支付逾期返还押金利息（以 {withheld_str} 为基数，自 {lease_end_str} 次日起至实际清偿之日止，"
            "按同期全国银行间同业拆借中心公布的一年期贷款市场报价利率 LPR 计算）；\n"
            "3. 判令本案案件受理费由被告承担。"
        )
        court_facts = (
            f"原告承租被告位于[待补充：省市区街道小区楼栋房号]的房屋，按约向被告支付押金 {deposit_str}。"
            f"原告已于 {lease_end_str} 腾空房屋并完成交接，无违约及非正常人为损坏。{damage_clause}"
            f"然而被告以「{reason_str}」为由扣减/拒退押金 {withheld_str}。{deduct_clause}"
            "经原告多次沟通催告，被告至今拒不返还，依法应承担返还押金及违约责任。"
            f"{timeline_block}"
        )
        hotline_facts = (
            f"本人承租[待补充：房屋所在小区及房号]房屋，签约出租方/中介为[待补充：房东姓名或长租公寓/中介企业全称]，"
            f"实付押金 {deposit_str}。已于 {lease_end_str} 正常退租交接，但对方以「{reason_str}」为由克扣押金 {withheld_str}，"
            f"{deduct_clause}请求转办属地住建/房管租赁监管部门或街道人民调解核查处理。"
            f"{timeline_block}"
        )

        return [
            PlatformFilingChecklist(
                platform_id="court_online",
                platform_name="人民法院在线服务（小额诉讼 / 房屋租赁合同纠纷）",
                official_entry="微信搜索「人民法院在线服务」小程序（实名认证后进入「我要立案—审判立案」）",
                recommended=True,
                applicable_note=f"房屋租赁押金纠纷事实清楚、标的额明确，优先向房屋所在地（合同履行地）或被告住所地基层法院在线立案{threshold_hint}。",
                pre_submit_checks=[
                    "核对被告为实际签约并收取押金的房东或二房东/公寓公司主体（附身份证信息或工商公示打印件）。",
                    "将租赁合同、转账电子凭证、退租视频截图、聊天记录按编号整理为清晰 PDF。",
                    "确认诉讼请求中押金本金、利息起算日与诉讼费承担条款表述一致。",
                ],
                citations=_citations_from_channels(
                    [
                        "住房租赁条例.第十条",
                        "住房租赁条例.第三十五条",
                        "民法典.第七百一十条",
                        "民事诉讼法.第二十四条",
                        "民事诉讼法.第一百六十五条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="court_jurisdiction_cause",
                        label="管辖法院与案由",
                        raw_value=f"管辖法院：{jurisdiction_label}[待补充：房屋所在区/县]基层人民法院；案由：房屋租赁合同纠纷（建议核对小额诉讼程序）",
                        required=True,
                        char_limit=200,
                        fill_tip="在小程序选择「合同履行地」即租赁房屋所在区县基层法院，通常最便于审理且不易被管辖权异议拖延。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="plaintiff_info",
                        label="原告信息（承租人）",
                        raw_value="姓名：[待补充：本人真实姓名]；身份证号：[待补充：18位身份证号]；现住址：[待补充：可收件地址]；送达手机号：[待补充：本人实名手机号]",
                        required=True,
                        char_limit=300,
                        fill_tip="必须与上传的身份证正反面照片一致，勾选同意电子送达可大幅加快立案与开庭通知速度。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="defendant_info",
                        label="被告信息（房东 / 二房东签约主体）",
                        raw_value="被告名称/姓名：[待补充：合同签约房东姓名或长租公寓/二房东企业全称]；证件号/统一社会信用代码：[待补充：身份证号或信用代码]；住所与联系方式：[待补充：登记地址及手机号]",
                        required=True,
                        char_limit=350,
                        fill_tip="谁签合同并收押金就告谁；个人房东缺身份证号时可先用微信/支付宝带公章转账凭证及租赁合同实名线索。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="litigation_claims",
                        label="诉讼请求（返还押金本金及利息）",
                        raw_value=court_claims,
                        required=True,
                        char_limit=500,
                        fill_tip="金额须写具体数字；若对部分水电费无争议，应扣除无争议水电费后写明净额，防止被要求补正诉状。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="facts_and_reasons",
                        label="事实与理由（签约 / 入住 / 退租交接 / 拒退）",
                        raw_value=court_facts,
                        required=True,
                        char_limit=1500,
                        fill_tip="按「签约付押 → 正常居住与退租交接 → 无正当理由扣款拒退 → 法律依据」四段陈述，避免情绪化措辞。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="evidence_list",
                        label="证据清单（按编号对应上传）",
                        raw_value=evidence_text,
                        required=True,
                        char_limit=1000,
                        fill_tip="上传文件命名建议与「证据 1、证据 2…」完全一致，视频类证据可截取关键帧并注明开庭出示原视频。",
                        redactor=redactor,
                    ),
                ],
            ),
            PlatformFilingChecklist(
                platform_id="platform_12345",
                platform_name="12345 政务服务热线 / 住建房管反映（辅助调解）",
                official_entry="拨打区号+12345 热线，或通过当地政务小程序/住建房管局租赁监管投诉入口提交",
                recommended=False,
                applicable_note="若签约方为长租公寓、房屋中介机构或存在违规隔断/未备案情形，可先通过 12345 转办住建房管部门或街道人民调解并行施压。",
                pre_submit_checks=[
                    "明确写清租赁房屋所在街道社区及中介/长租公寓工商注册全称。",
                    "说明诉求为「退还押金」并请求转办属地住建/房管租赁监管科或街道调解。",
                ],
                citations=_citations_from_channels(
                    [
                        "住房租赁条例.第十条",
                        "住房租赁条例.第三十五条",
                        "民法典.第七百一十条",
                        "民法典.第五百零九条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="hotline_subject",
                        label="涉事主体与房屋地址",
                        raw_value=f"涉事主体：[待补充：房东/中介/长租公寓全称]；房屋地址：{jurisdiction_label}[待补充：区县街道小区楼栋房号]",
                        required=True,
                        char_limit=250,
                        fill_tip="写明准确街道名称可避免 12345 派单退回或跨区流转耗时。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="hotline_content",
                        label="反映事实与具体诉求",
                        raw_value=hotline_facts,
                        required=True,
                        char_limit=800,
                        fill_tip="简明写清押金数额、退租日期及对方扣款理由，并保留 12345 工单编号用于后续诉讼佐证。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="hotline_evidence",
                        label="可提供佐证材料目录",
                        raw_value=evidence_text,
                        required=False,
                        char_limit=600,
                        fill_tip="12345 线上表单附件数有限，优先上传租赁合同关键页、押金转账截图与拒退聊天截图。",
                        redactor=redactor,
                    ),
                ],
            ),
        ]

    if scenario == "ecommerce_counterfeit":
        purchase_val = fact_val("purchase_amount")
        purchase_str = fact_display("purchase_amount") or "[待补充：商品实付价款（元）]"
        if isinstance(purchase_val, (int, float)) and not isinstance(purchase_val, bool) and purchase_val > 0:
            treble_val = max(round(float(purchase_val) * 3.0, 2), 500.0)
            treble_str = _format_yuan(treble_val) or "[待补充：三倍赔偿金额]"
            total_str = _format_yuan(round(float(purchase_val) + treble_val, 2)) or "[待补充：退一赔三合计金额]"
            compensation_clause = (
                f"依据《消费者权益保护法》第55条主张增加赔偿价款三倍（不足500元按500元计），"
                f"按已确认实付价款 {purchase_str} 核算参考赔偿金 {treble_str}，退赔合计 {total_str}（以消费欺诈成立为前提）"
            )
        else:
            compensation_clause = (
                "依据《消费者权益保护法》第55条主张增加赔偿商品价款的三倍（不足500元按500元计），"
                "具体金额为[待补充：实付价款×3，最低500元]（以消费欺诈成立为前提）"
            )
        purchase_date_str = fact_display("purchase_date") or "[待补充：下单购买日期]"
        received_date_str = fact_display("received_date") or "[待补充：物流签收日期]"
        issue_type_str = fact_display("issue_type") or "[待补充：假冒伪劣/虚假宣传/七天无理由拒退等争议类型]"
        auth_val = fact_val("has_authentication_evidence")
        auth_clause = (
            "本人已固定商品真伪核验/鉴定对比材料。"
            if auth_val is True
            else "[待补充：品牌官方核验结果、检测报告或假货细节对比说明]"
        )
        timeline_block = f"\n关键时间线：\n{timeline_text}" if timeline_text else ""

        c12315_facts = (
            f"本人于 {purchase_date_str} 在[待补充：电商平台名称及店铺全称]购买[待补充：商品品牌型号名称]，"
            f"订单号：[待补充：完整订单编号]，实付价款 {purchase_str}，于 {received_date_str} 签收。"
            f"收货查验发现争议问题为「{issue_type_str}」，存在以假充真/虚假宣传或无理拒退情形。{auth_clause}"
            "经联系商家及平台客服协商均未获依法妥善处理，现依法请求市场监管部门受理调解并核查商家违法线索。"
            f"{timeline_block}"
        )
        c12315_claims = (
            f"1. 责令被投诉人办理退货并全额退还实付货款 {purchase_str}，由被投诉人承担退货运费；\n"
            f"2. {compensation_clause}；\n"
            "3. 如查实存在销售假冒伪劣商品或虚假宣传违法行为，请求依法立案查处并书面反馈处理结果。"
        )
        court_claims = (
            f"1. 判令撤销/解除原被告间信息网络买卖合同，被告退还原告货款 {purchase_str}；\n"
            f"2. {compensation_clause}；\n"
            "3. 判令本案案件受理费及必要检测/邮寄费用由被告承担。"
        )

        return [
            PlatformFilingChecklist(
                platform_id="platform_12315",
                platform_name="全国 12315 平台（市场监管投诉 / 举报）",
                official_entry="微信/支付宝搜索「全国12315」小程序或访问 12315.cn（选择「我要投诉」，涉假货同步提交「我要举报」）",
                recommended=True,
                applicable_note="网购假货、虚假宣传及无理拒退优先提交全国 12315：「投诉」用于要求退货退款与三倍赔偿调解，「举报」用于促使市场监管对售假行为立案查处。",
                pre_submit_checks=[
                    "务必从电商商品详情页/店铺主页「店铺资质/证照亮照」处提取营业执照上的企业全称，切勿只填网店昵称。",
                    "若平台未亮照或营业执照信息无效，先联系平台客服索要商家主体信息并截屏留存（可依《消法》第44条一并投诉平台）。",
                    "将投诉内容控制在 800 字以内，附上订单截图、付款截图、开箱/假货对比图及鉴定材料。",
                ],
                citations=_citations_from_channels(
                    [
                        "消费者权益保护法.第五十五条",
                        "产品质量法.第四十条",
                        "消费者权益保护法.第四十四条",
                        "消费者权益保护法实施条例.第四十六条",
                        "电子商务法.第六十一条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="respondent_enterprise",
                        label="被投诉企业名称与营业执照信息",
                        raw_value="企业全称：[待补充：从电商详情页/店铺主页「证照亮照」提取营业执照完整名称]；统一社会信用代码：[待补充：18位信用代码]；注册地址：[待补充：营业执照登记住所]；平台店铺名：[待补充：店铺名称]",
                        required=True,
                        char_limit=300,
                        fill_tip="12315 搜索企业时须输入营业执照全称（如 XX 贸易有限公司 / XX 区 XX 商行）；切勿填错成电商平台总部，除非主张平台第44条责任。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="product_order_info",
                        label="商品 / 订单与争议金额信息",
                        raw_value=f"商品名称与规格：[待补充：品牌/型号/规格]；平台及订单号：[待补充：平台名 + 订单编号]；下单日期：{purchase_date_str}；签收日期：{received_date_str}；争议金额：{purchase_str}",
                        required=True,
                        char_limit=300,
                        fill_tip="「消费类型」选网络购物，金额填实付价款或主张退赔总额，务必保留订单号以便市监执法人员核验。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="complaint_requests",
                        label="投诉诉求（退货退款 + 消法第55条三倍赔偿）",
                        raw_value=c12315_claims,
                        required=True,
                        char_limit=400,
                        fill_tip="12315 诉求栏尽量简洁明确；勾选「退赔费用」「赔偿损失」并在正文写清依《消法》第55条主张退一赔三（不足500按500计）。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="complaint_facts",
                        label="投诉内容（事实与经过）",
                        raw_value=c12315_facts,
                        required=True,
                        char_limit=800,
                        fill_tip="12315 文本栏常见字数上限约 800–1000 字；先写交易要素，再写假货/拒退关键事实与拒绝记录，切忌堆砌情绪性表述。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="evidence_list",
                        label="上传证据清单（按顺序命名）",
                        raw_value=evidence_text,
                        required=True,
                        char_limit=800,
                        fill_tip="12315 附件数量有限，可将多张同类截图拼图或合并为清晰图片上传，核心必传：订单付款图、证照亮照图、假货对比/检测图、拒退聊天图。",
                        redactor=redactor,
                    ),
                ],
            ),
            PlatformFilingChecklist(
                platform_id="court_online",
                platform_name="人民法院在线服务（信息网络买卖合同纠纷）",
                official_entry="微信搜索「人民法院在线服务」小程序（或杭州/北京/广州互联网法院诉讼平台）",
                recommended=False,
                applicable_note=f"若 12315 调解未果或商家拒绝退赔，可直接向收货地（合同履行地）或被告住所地基层法院在线立案{threshold_hint}。",
                pre_submit_checks=[
                    "收货地基层法院通常对信息网络买卖合同纠纷有管辖权（民诉法第24条及司法解释）。",
                    "如同时附上 12315 受理/终止调解记录或市场监管处罚决定书，将大幅增强客观证明力。",
                ],
                citations=_citations_from_channels(
                    [
                        "消费者权益保护法.第五十五条",
                        "消费者权益保护法.第二十五条",
                        "网络消费司法解释（一）.第三条",
                        "民事诉讼法.第二十四条",
                        "民事诉讼法.第一百六十五条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="court_parties",
                        label="原被告主体信息",
                        raw_value="原告：[待补充：本人姓名、身份证号、住址、手机号]\n被告：[待补充：营业执照企业全称、统一社会信用代码、法定代表人、登记住所]",
                        required=True,
                        char_limit=400,
                        fill_tip="企业被告务必附国家企业信用信息公示系统截图，若为个体工商户须列明经营者姓名与字号。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="court_claims",
                        label="诉讼请求（退货退款及三倍赔偿）",
                        raw_value=court_claims,
                        required=True,
                        char_limit=500,
                        fill_tip="退货退款与三倍赔偿分项列明；若非假货而系七天无理由拒退，则删除第2项三倍赔偿，仅主张退货退款及运费。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="court_facts",
                        label="事实与理由（含 12315 维权经过）",
                        raw_value=c12315_facts + "\n此前投诉进展：[待补充：平台介入编号 / 12315 投诉编号及调解结果]。",
                        required=True,
                        char_limit=1500,
                        fill_tip="写明购买、收货、发现假货/拒退、核验过程及维权经过，便于立案法官快速核对要素。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="court_evidence",
                        label="证据目录",
                        raw_value=evidence_text,
                        required=True,
                        char_limit=1000,
                        fill_tip="确保每份证据与本案编号一致，标明来源（如电子数据/书证/物证）。",
                        redactor=redactor,
                    ),
                ],
            ),
        ]

    if scenario == "labor_wage_dismissal":
        monthly_wage_val = fact_val("monthly_wage")
        monthly_wage_str = fact_display("monthly_wage") or "[待补充：离职/争议前12个月平均应发月工资（元）]"
        tenure_val = fact_val("tenure_months")
        tenure_str = fact_display("tenure_months") or "[待补充：在职工作年限/月数]"
        arrears_str = (
            fact_display("wage_arrears_amount")
            or fact_display("claimed_amount")
            or "[待补充：拖欠工资/加班费具体金额（元）]"
        )
        event_date_str = (
            fact_display("termination_date")
            or fact_display("dispute_date")
            or "[待补充：辞退/拖欠工资发生日期]"
        )
        issue_type_str = fact_display("issue_type") or "[待补充：拖欠工资 / 违法辞退 / 加班费等具体争议类型]"
        term_reason = fact_display("termination_reason")
        reason_clause = f"单位给出的理由为「{term_reason}」，缺乏合法事实与程序依据。" if term_reason else ""
        overtime_kind_str = fact_display("overtime_kind")
        overtime_clause = f"涉及加班类型：{overtime_kind_str}。" if overtime_kind_str else ""
        signed_vol = fact_val("signed_voluntary_resignation")
        vol_warning = (
            "（特别提示：你已确认签署过自愿离职/结清类文件，主张2N/N需重点核对是否存在胁迫或保留未结工资项。）"
            if signed_vol is True
            else ""
        )

        # Deterministic N / 2N hint only when both monthly_wage and tenure_months are confirmed
        comp_hint = "[待补充：按工作年限每满1年付1个月工资核算经济补偿 N，违法解除按 2N 核算]"
        if (
            isinstance(monthly_wage_val, (int, float))
            and not isinstance(monthly_wage_val, bool)
            and isinstance(tenure_val, (int, float))
            and not isinstance(tenure_val, bool)
            and monthly_wage_val > 0
            and tenure_val > 0
        ):
            full_years = int(tenure_val // 12)
            rem_months = tenure_val - full_years * 12
            n_factor = full_years + (1.0 if rem_months >= 6 else 0.5 if rem_months > 0 else 0.0)
            n_val = round(n_factor * float(monthly_wage_val), 2)
            two_n_val = round(n_val * 2.0, 2)
            comp_hint = (
                f"按已确认月工资 {monthly_wage_str}、工龄 {tenure_str}（折算系数 N={n_factor:g}），"
                f"参考经济补偿 N 约 {_format_yuan(n_val)}，违法解除赔偿金 2N 约 {_format_yuan(two_n_val)}"
                "（最终口径须结合当地上年度社平工资三倍上限及完整流水核对）"
            )

        timeline_block = f"\n关键时间线：\n{timeline_text}" if timeline_text else ""

        labor_claims = (
            f"1. 裁决/责令被申请人足额支付拖欠工资/加班费合计 {arrears_str}；\n"
            f"2. 裁决被申请人支付违法解除劳动合同赔偿金（2N）或经济补偿金（N）：{comp_hint}；\n"
            "3. 裁决被申请人依法出具解除劳动合同证明并办理档案及社会保险关系转移手续。"
        )
        labor_facts = (
            f"申请人于[待补充：YYYY年MM月DD日]入职被申请人[待补充：用人单位工商全称]，担任[待补充：具体岗位]，"
            f"劳动合同履行地位于{jurisdiction_label}[待补充：实际办公地址]，约定/近12个月平均月工资为 {monthly_wage_str}，"
            f"累计工作 {tenure_str}。{event_date_str} 发生「{issue_type_str}」争议。{reason_clause}{overtime_clause}"
            f"被申请人至今未足额结清应发报酬及法定补偿/赔偿。{vol_warning}现依法申请劳动保障监察查处/劳动争议仲裁。"
            f"{timeline_block}"
        )

        return [
            PlatformFilingChecklist(
                platform_id="labor_inspection",
                platform_name="劳动保障监察 / 劳动争议仲裁在线申请",
                official_entry="微信小程序「全国根治欠薪线索反映平台」/ 当地 12333 人社政务网 / 微信小程序「劳动人事争议调解仲裁」",
                recommended=True,
                applicable_note="拖欠工资可先并行提交「劳动保障监察/根治欠薪平台」责令限期支付；违法辞退赔偿金（2N）、经济补偿（N/N+1）、加班费及未签合同二倍工资须向劳动合同履行地或单位所在地仲裁委申请劳动仲裁（仲裁免费，法定时效 1 年）。",
                pre_submit_checks=[
                    "务必核对用人单位工商注册全称（以劳动合同公章、社保参保单位、个税扣缴义务人为准），防止误告无资产关联公司。",
                    "切勿在未拿到书面赔偿方案前签署「个人原因自愿离职」「双方再无任何争议」确认书。",
                    "劳动仲裁法定时效一般为 1 年（自知道权利受侵害或离职之日起算），尽快留存书面主张记录。",
                ],
                citations=_citations_from_channels(
                    [
                        "劳动合同法.第三十条",
                        "劳动合同法.第三十一条",
                        "劳动合同法.第四十七条",
                        "劳动合同法.第八十七条",
                        "劳动法.第四十四条",
                        "劳动争议调解仲裁法.第九条",
                        "劳动保障监察条例.第九条",
                        "劳动争议调解仲裁法.第二十七条",
                        "劳动争议调解仲裁法.第二十八条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="employer_info",
                        label="被投诉 / 被申请人用人单位信息（工商全称）",
                        raw_value="用人单位全称：[待补充：与公章/社保/个税扣缴义务人一致的工商全称]；统一社会信用代码：[待补充：18位信用代码]；法定代表人：[待补充：姓名]；工商注册住所及实际办公地：[待补充：地址与联系电话]",
                        required=True,
                        char_limit=350,
                        fill_tip="须附国家企业信用信息公示系统打印件；若实际办公地与注册地不同，优先选实际办公地（劳动合同履行地）仲裁委。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="employment_wage_info",
                        label="入离职时间、岗位与工资标准",
                        raw_value=f"入职日期：[待补充：YYYY-MM-DD]；离职/争议日期：{event_date_str}；工作年限：{tenure_str}；岗位：[待补充：岗位名称]；月工资标准：{monthly_wage_str}；是否签书面劳动合同：{fact_display('has_written_contract') or '[待补充：是/否]'}",
                        required=True,
                        char_limit=350,
                        fill_tip="工资标准应按离职前 12 个月税前应发平均工资（含固定津贴、提成、奖金）核算，而非仅按基本底薪。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="labor_requests",
                        label="请求事项（欠薪 / 加班费 / N 或 2N 赔偿金）",
                        raw_value=labor_claims,
                        required=True,
                        char_limit=600,
                        fill_tip="每项请求须写明具体金额、计算基数与对应起止月份；无争议欠薪与 2N/N 赔偿金请分开列项，避免漏项。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="labor_facts_reasons",
                        label="事实与理由（入职 / 拖欠或辞退经过 / 催告）",
                        raw_value=labor_facts,
                        required=True,
                        char_limit=1500,
                        fill_tip="写明入职、发薪方式、欠薪或单方辞退的具体日期与经过；如属单位掌握考勤记录的，可注明请求仲裁庭责令单位举证。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="evidence_list",
                        label="证据清单（附证据来源及证明目的）",
                        raw_value=evidence_text,
                        required=True,
                        char_limit=1000,
                        fill_tip="按「证据 1、证据 2…」顺序整理，银行工资流水与个税截图须带公章/完整姓名以防质证被否认。",
                        redactor=redactor,
                    ),
                ],
            ),
            PlatformFilingChecklist(
                platform_id="court_online",
                platform_name="人民法院在线服务（仲裁后续起诉 / 欠薪支付令 / 强制执行）",
                official_entry="微信搜索「人民法院在线服务」小程序",
                recommended=False,
                applicable_note="劳动争议一般须「先裁后审」；收到非终局仲裁裁决 15 日内不服可在线起诉，裁决生效后单位拒不履行可直接申请法院强制执行；欠薪事实无争议时也可依法核对向基层法院申请支付令（劳动合同法第30条）。",
                pre_submit_checks=[
                    "确认已取得劳动仲裁裁决书或不予受理通知书（法定 15 日起诉期切勿逾期）。",
                    "劳动争议诉讼案件受理费仅 10 元/件（简易程序减半 5 元）。",
                ],
                citations=_citations_from_channels(
                    [
                        "劳动争议调解仲裁法.第五条",
                        "劳动合同法.第三十条",
                        "劳动合同法.第八十七条",
                        "民事诉讼法.第一百二十四条",
                    ]
                ),
                fields=[
                    _make_field(
                        field_id="court_labor_parties",
                        label="原被告信息及仲裁前置文书编号",
                        raw_value="原告：[待补充：劳动者姓名、身份证号、住址、手机号]\n被告：[待补充：用人单位工商全称、信用代码、住所]\n前置文书：[待补充：劳动仲裁裁决书/不予受理通知书文号及签收日期]",
                        required=True,
                        char_limit=400,
                        fill_tip="上传仲裁裁决书及送达回证是劳动争议法院立案的必备材料，用于核验是否在 15 日法定期限内起诉。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="court_labor_claims",
                        label="诉讼请求（与仲裁请求衔接）",
                        raw_value=labor_claims,
                        required=True,
                        char_limit=600,
                        fill_tip="诉讼请求原则上须与劳动仲裁阶段已提出且经前置程序的请求相衔接，新增独立请求可能被告知需另行仲裁。",
                        redactor=redactor,
                    ),
                    _make_field(
                        field_id="court_labor_evidence",
                        label="提交法院证据目录",
                        raw_value=evidence_text,
                        required=True,
                        char_limit=1000,
                        fill_tip="除原仲裁全部证据外，请把仲裁裁决书/笔录一并编入证据目录。",
                        redactor=redactor,
                    ),
                ],
            ),
        ]

    # general scenario
    confirmed_summary_parts = [f"{f.label}：{f.display_value}" for f in confirmed_facts_by_key.values()]
    confirmed_block = (
        "已确认核心要素：" + "；".join(confirmed_summary_parts) + "。"
        if confirmed_summary_parts
        else "[待补充：按时间顺序写明签约/付款日期、争议金额及对方违约事实]"
    )
    timeline_block = f"\n关键时间线：\n{timeline_text}" if timeline_text else ""

    return [
        PlatformFilingChecklist(
            platform_id="court_online",
            platform_name="人民法院在线服务（一般民事 / 合同纠纷网上立案）",
            official_entry="微信搜索「人民法院在线服务」小程序",
            recommended=True,
            applicable_note=f"协商与行政调解未果后，向被告住所地或合同履行地基层法院提交要素式民事起诉状{threshold_hint}。",
            pre_submit_checks=[
                "核实被告准确身份信息（自然人身份证号/住址或企业工商全称与统一社会信用代码）。",
                "逐项核对请求金额计算依据，并准备好编号证据目录与对应原件扫描件。",
            ],
            citations=_citations_from_channels(
                [
                    "民法典.第五百零九条",
                    "民法典.第五百七十七条",
                    "民事诉讼法.第一百二十二条",
                    "民事诉讼法.第一百二十四条",
                    "民事诉讼法.第一百六十五条",
                ]
            ),
            fields=[
                _make_field(
                    field_id="general_plaintiff",
                    label="原告信息",
                    raw_value="姓名：[待补充：本人真实姓名]；身份证号：[待补充：18位身份证号]；地址与送达手机号：[待补充：常住地址及实名手机号]",
                    required=True,
                    char_limit=300,
                    fill_tip="信息须与身份证一致，并开启电子送达。",
                    redactor=redactor,
                ),
                _make_field(
                    field_id="general_defendant",
                    label="被告信息",
                    raw_value="被告名称/姓名：[待补充：对方企业全称或个人姓名]；信用代码/身份证号：[待补充]；地址与联系方式：[待补充]",
                    required=True,
                    char_limit=350,
                    fill_tip="企业主体可从国家企业信用信息公示系统免费查询截图。",
                    redactor=redactor,
                ),
                _make_field(
                    field_id="general_claims",
                    label="诉讼请求",
                    raw_value="1. 判令被告退还/支付[待补充：具体本金/违约金金额（元）]；\n2. 判令本案案件受理费由被告承担。",
                    required=True,
                    char_limit=500,
                    fill_tip="诉讼请求须具体明确，可执行的金钱给付写明精确金额与利息起算标准。",
                    redactor=redactor,
                ),
                _make_field(
                    field_id="general_facts",
                    label="事实与理由",
                    raw_value=f"{confirmed_block}\n经协商催告，对方至今未依约履行，现依法提起诉讼。{timeline_block}",
                    required=True,
                    char_limit=1500,
                    fill_tip="按合同订立/付款 → 履约违约经过 → 催告拒绝顺序陈述，保持客观简明。",
                    redactor=redactor,
                ),
                _make_field(
                    field_id="evidence_list",
                    label="证据清单",
                    raw_value=evidence_text,
                    required=True,
                    char_limit=1000,
                    fill_tip="按「证据 1、证据 2…」顺序命名并上传清晰PDF或图片。",
                    redactor=redactor,
                ),
            ],
        ),
        PlatformFilingChecklist(
            platform_id="platform_12315",
            platform_name="全国 12315 平台（涉消费经营主体投诉）",
            official_entry="微信/支付宝搜索「全国12315」小程序或访问 12315.cn",
            recommended=False,
            applicable_note="若对方为消费经营者/商户/服务机构，可先通过 12315 发起免费行政调解。",
            pre_submit_checks=[
                "确认被投诉人为营业执照登记企业全称。",
                "简明写明交易时间、争议金额与具体退赔诉求。",
            ],
            citations=_citations_from_channels(
                [
                    "消费者权益保护法.第三十九条",
                    "消费者权益保护法实施条例.第四十六条",
                    "民法典.第五百零九条",
                ]
            ),
            fields=[
                _make_field(
                    field_id="general_12315_respondent",
                    label="被投诉企业名称",
                    raw_value="[待补充：营业执照企业全称及实际经营地址]",
                    required=True,
                    char_limit=250,
                    fill_tip="在 12315 搜索栏输入营业执照全称匹配目标企业。",
                    redactor=redactor,
                ),
                _make_field(
                    field_id="general_12315_content",
                    label="投诉内容与诉求",
                    raw_value=f"{confirmed_block}\n具体诉求：[待补充：明确退还/赔偿金额及履行要求]。{timeline_block}",
                    required=True,
                    char_limit=800,
                    fill_tip="控制在 800 字以内，写清核心交易要素与拒绝协商经过。",
                    redactor=redactor,
                ),
            ],
        ),
    ]


# ---------------------------------------------------------------------------
# Documents & Rebuttals Assembly
# ---------------------------------------------------------------------------


def _select_rebuttals(
    *,
    scenario: EffectiveScenario,
    session_scenario_id: str | None,
) -> list[RebuttalCard]:
    by_id = {item["id"]: item for item in OBJECTION_ITEMS}
    if scenario == "rental_deposit":
        selected_ids = [
            "rental_normal_wear_deduct",
            "rental_habitability_forfeit",
            "rental_sublessor_pass_buck",
            "general_sue_me_if_you_dare",
        ]
    elif scenario == "ecommerce_counterfeit":
        selected_ids = [
            "ecom_unboxed_no_return",
            "ecom_signed_means_accepted",
            "ecom_platform_or_courier_buck",
            "general_company_policy_final_say",
        ]
    elif scenario == "labor_wage_dismissal":
        selected_ids = [
            "labor_forced_voluntary_resign",
            "labor_unapproved_overtime",
            "labor_probation_arbitrary_fire",
            "general_sue_me_if_you_dare",
        ]
    else:
        contextual_map = {
            "prepaid_card": ["prepaid_no_refund_clause", "prepaid_inflated_original_price"],
            "training_refund": ["prepaid_no_refund_clause", "prepaid_inflated_original_price"],
            "food_safety_claim": ["food_only_refund_meal", "food_platform_disclaims_all"],
            "property_neighbor": ["property_cut_utilities_or_ignore_leak", "property_neighbor_denies_leak"],
        }
        extras = contextual_map.get(session_scenario_id or "", ["ecom_signed_means_accepted"])
        selected_ids = [
            *extras,
            "general_sue_me_if_you_dare",
            "general_company_policy_final_say",
        ][:4]

    cards: list[RebuttalCard] = []
    for item_id in selected_ids:
        raw = by_id[item_id]
        cards.append(
            RebuttalCard(
                id=raw["id"],
                category=raw["category"],
                category_label=_CATEGORY_LABELS[raw["category"]],
                objection_quote=raw["objection_quote"],
                legal_flaw=raw["legal_flaw"],
                trap_warning=raw["trap_warning"],
                scripts=RebuttalScripts(
                    mild=raw["scripts"]["mild"],
                    firm=raw["scripts"]["firm"],
                    ultimatum=raw["scripts"]["ultimatum"],
                ),
                citations=list(raw["citations"]),
            )
        )
    return cards


def _build_communication_summary(
    *,
    scenario: EffectiveScenario,
    confirmed_facts: Sequence[BattlePackConfirmedFact],
    evidence_audit: EvidenceAuditReport,
    chronology: ChronologyIndex,
    redactor: _TextRedactor,
) -> CommunicationSummary:
    scenario_title = _SCENARIO_LABELS[scenario]
    facts_line = (
        "、".join(f"{f.label}（{f.display_value}）" for f in confirmed_facts[:5])
        if confirmed_facts
        else "核心金额、日期与主体要素尚待确认补充"
    )
    ev_count = len(chronology.evidence_catalog)
    key_points = [
        f"明确争议焦点与已确认事实：{facts_line}。",
        f"当前已归集编号证据 {ev_count} 项（体检参考评分 {evidence_audit.score}/100），沟通时直接引用证据名称并保留全部书面回复。",
        "设定明确、合理的书面回复与履行截止日期（建议 3–5 个工作日），逾期即转入官方投诉/仲裁/在线立案。",
        "沟通全程保持冷静、只陈述客观事实与法条依据，避免辱骂、威胁曝光隐私或轻率签署放弃权利协议。",
    ]

    if scenario == "rental_deposit":
        draft = (
            "您好，关于本次房屋租赁押金退还事宜，本人已整理租赁合同、付款凭证、退租交接记录等材料"
            f"（{facts_line}）。依据《住房租赁条例》第10条及《民法典》第710条，无正当理由不得扣减押金，"
            "正常使用损耗不承担赔偿责任。请您于【3个工作日内】退还应退押金或提供合法扣款依据与正规票据；"
            "逾期未妥善处理的，本人将向 12345/住建部门反映并通过「人民法院在线服务」依法立案。"
        )
    elif scenario == "ecommerce_counterfeit":
        prepared_names = list(dict.fromkeys(
            name for item in evidence_audit.items if item.status == "present" for name in item.matched_evidence
        ))
        prepared_line = f"本人已整理以下材料：{'、'.join(prepared_names)}。" if prepared_names else ""
        confirmed_line = f"已确认的情况包括：{facts_line}。" if confirmed_facts else ""
        draft = (
            f"您好，我想就本次网购订单的售后争议与您协商。{confirmed_line}{prepared_line}"
            "依据《消费者权益保护法》第25条、第55条及《产品质量法》第40条，"
            "请贵店于【48小时内】依法办理退货退款并就消费欺诈/质量问题给出明确赔付方案；"
            "逾期本人将同步提交全国 12315 投诉举报并视情向法院在线起诉。"
        )
    elif scenario == "labor_wage_dismissal":
        draft = (
            "您好，关于本人劳动报酬/解除劳动合同结算事宜，本人已整理入职、工资流水及相关通知记录"
            f"（{facts_line}）。依据《劳动合同法》第30条、第47条、第87条及《劳动法》第44条、第50条，"
            "请贵司于【3个工作日内】书面确认结算明细并依法足额支付应发工资及法定补偿/赔偿，同时依法出具离职证明；"
            "逾期本人将向属地劳动保障监察部门投诉并依法申请劳动争议仲裁。"
        )
    else:
        draft = (
            f"您好，关于本次维权争议事宜，本人已整理相关事实与编号证据材料（{facts_line}）。"
            "依据《民法典》第509条、第577条等相关法律规定，请贵方于【3个工作日内】书面回复并履行退赔/整改义务；"
            "逾期本人将依法通过行政投诉、调解或人民法院在线立案途径维护合法权益。"
        )

    return CommunicationSummary(
        title=f"{scenario_title} · 书面协商与催告要点",
        key_points=[redactor.apply(point) for point in key_points],
        draft_snippet=redactor.apply(draft),
    )


def _build_documents_and_rebuttals(
    *,
    scenario: EffectiveScenario,
    session_scenario_id: str | None,
    workbench: Mapping[str, Any],
    confirmed_facts: Sequence[BattlePackConfirmedFact],
    evidence_audit: EvidenceAuditReport,
    chronology: ChronologyIndex,
    redactor: _TextRedactor,
) -> DocumentsAndRebuttals:
    versions = workbench.get("versions") or ()
    latest_version: SavedDocumentSnapshot | None = None
    if versions:
        latest = versions[-1]
        metadata = latest.get("metadata") if isinstance(latest.get("metadata"), Mapping) else {}
        raw_body = str(latest.get("body") or "")
        raw_notice = str(metadata.get("notice") or "")
        output_format = metadata.get("output_format")
        if output_format not in {"document", "communication"}:
            output_format = None
        missing_fields = [
            redactor.apply(str(item))
            for item in (metadata.get("missing_fields") or ())
            if isinstance(item, str)
        ]
        latest_version = SavedDocumentSnapshot(
            version_id=str(latest["id"]),
            title=redactor.apply(str(latest.get("title") or "")),
            output_format=output_format,
            created_at=str(latest.get("created_at") or ""),
            source_turn_id=str(latest.get("source_turn_id") or ""),
            body=redactor.apply(raw_body),
            is_ai_draft=_is_ai_draft_text(raw_body, raw_notice),
            missing_fields=missing_fields,
        )

    communication_summary = _build_communication_summary(
        scenario=scenario,
        confirmed_facts=confirmed_facts,
        evidence_audit=evidence_audit,
        chronology=chronology,
        redactor=redactor,
    )
    rebuttals = _select_rebuttals(
        scenario=scenario,
        session_scenario_id=session_scenario_id,
    )
    return DocumentsAndRebuttals(
        latest_version=latest_version,
        communication_summary=communication_summary,
        rebuttals=rebuttals,
        disclaimer=BATTLE_PACK_DISCLAIMER,
    )


# ---------------------------------------------------------------------------
# BattlePackService
# ---------------------------------------------------------------------------


class BattlePackService:
    """Unified per-case battle pack & official filing checklist assembly service."""

    def __init__(
        self,
        history: SessionHistoryService,
        *,
        jurisdiction_registry: JurisdictionRegistry | None = None,
        statute_paths: Sequence[Path] = (),
    ) -> None:
        self.history = history
        self.store = history.store
        self.registry = history.registry
        self.review = CaseReviewService(history)
        self.jurisdiction_registry = jurisdiction_registry
        self.statute_paths = statute_paths

    def build(
        self,
        session_id: str,
        *,
        owner_id: str,
        scenario: BattlePackScenarioInput = "auto",
        redact: bool = True,
    ) -> BattlePackResponse:
        session, records = self.review._snapshot(session_id, owner_id)
        if session.owner_id != owner_id or session.id != session_id:
            raise SessionNotFoundError()

        workbench = self.store.get_case_workbench(session_id, owner_id=owner_id)
        workbench_revision = int(workbench.get("revision") or 0)
        latest_turn = records[-1].turn
        latest_turn_id = latest_turn.id

        # 1. Bound attachments strictly scoped to this session and owner
        bound_records = _collect_bound_attachments(
            records=records,
            session_id=session_id,
            owner_id=owner_id,
        )
        snapshot_fingerprint = _compute_snapshot_fingerprint(
            session_id=session_id,
            latest_turn_id=latest_turn_id,
            workbench_revision=workbench_revision,
            bound_attachment_ids=[att.id for att in bound_records],
        )

        # 2. Confirmed facts ONLY (review_state == "confirmed")
        review_snapshot = self.review.render_snapshot(session_id, session, records)
        active_scenario_id = review_snapshot.get("scenario_id")
        playbook_slots = {}
        if active_scenario_id:
            try:
                playbook_slots = self.registry.get(active_scenario_id).slots.by_name
            except (KeyError, LookupError):
                playbook_slots = {}

        redactor = _TextRedactor(enabled=redact)

        meta = read_metadata(session.case_metadata)
        raw_case_title = meta.title or history_title(records[0].turn.user_message)

        confirmed_facts: list[BattlePackConfirmedFact] = []
        confirmed_facts_by_key: dict[str, BattlePackConfirmedFact] = {}
        for field in review_snapshot.get("fields") or ():
            if field.get("review_state") != "confirmed" or field.get("value") is None:
                continue
            key = str(field["key"])
            slot = playbook_slots.get(key)
            value_labels = getattr(slot, "value_labels", None) if slot is not None else None
            raw_value = field["value"]
            display_raw = _format_fact_value(
                key,
                raw_value,
                slot_type=str(field.get("type") or "string"),
                value_labels=value_labels,
            )
            display_value = redactor.apply(display_raw)
            safe_value = redactor.apply(raw_value) if isinstance(raw_value, str) else raw_value
            fact_obj = BattlePackConfirmedFact(
                key=key,
                label=str(field["label"]),
                value=safe_value,
                display_value=display_value,
                source_turn_id=str(field["source_turn_id"]) if field.get("source_turn_id") else None,
            )
            confirmed_facts.append(fact_obj)
            confirmed_facts_by_key[key] = fact_obj

        # 3. Scenario auto-detection + explicit override
        detected_scenario = _detect_scenario(
            session=session,
            records=records,
            active_scenario_id=active_scenario_id,
            confirmed_facts=confirmed_facts,
            workbench=workbench,
            case_title=raw_case_title,
        )
        effective_scenario: EffectiveScenario = (
            detected_scenario if scenario == "auto" else scenario
        )

        # 4. Jurisdiction metadata
        if self.jurisdiction_registry is not None:
            jurisdiction_label, small_claim_threshold_yuan, _ = _resolve_jurisdiction(
                self.jurisdiction_registry,
                session.jurisdiction,
            )
        else:
            jurisdiction_label = (
                session.jurisdiction.strip()
                if isinstance(session.jurisdiction, str) and session.jurisdiction.strip()
                else "全国通用参考（未指定省市）"
            )
            small_claim_threshold_yuan = None

        # 5. AI content detection (S0-3 aligned)
        has_ai_content = _detect_has_ai_content(records, workbench.get("versions") or ())

        # 6. Public bound attachment metadata & reminders (redacted when redact=True)
        bound_attachments = [
            BattlePackBoundAttachment(
                id=att.id,
                original_name=redactor.apply(att.original_name),
                media_type=att.media_type,
                page_count=att.page_count,
                turn_id=att.turn_id or latest_turn_id,
                confirmed_excerpt=redactor.apply((att.confirmed_text or "")[:160]),
            )
            for att in bound_records
        ]
        raw_reminders = sorted(
            workbench.get("reminders") or (),
            key=lambda item: (str(item.get("date") or ""), str(item.get("id") or "")),
        )
        reminders = [
            BattlePackReminderItem(
                id=str(item["id"]),
                title=redactor.apply(str(item.get("title") or "")),
                date=str(item.get("date") or ""),
                done=bool(item.get("done")),
            )
            for item in raw_reminders
        ]
        document_versions_count = len(workbench.get("versions") or ())

        # 7. Evidence audit, chronology index, platform filing checklists, docs & rebuttals
        evidence_audit = _build_evidence_audit(
            scenario=effective_scenario,
            workbench_evidence=workbench.get("evidence") or (),
            bound_attachments=bound_records,
            confirmed_facts_by_key=confirmed_facts_by_key,
            redactor=redactor,
        )
        chronology_index = _build_chronology_index(
            workbench=workbench,
            bound_attachments=bound_records,
            redactor=redactor,
        )
        filing_checklists = _build_filing_checklists(
            scenario=effective_scenario,
            confirmed_facts_by_key=confirmed_facts_by_key,
            chronology=chronology_index,
            jurisdiction_label=jurisdiction_label,
            small_claim_threshold_yuan=small_claim_threshold_yuan,
            redactor=redactor,
        )
        documents_and_rebuttals = _build_documents_and_rebuttals(
            scenario=effective_scenario,
            session_scenario_id=session.scenario_id,
            workbench=workbench,
            confirmed_facts=confirmed_facts,
            evidence_audit=evidence_audit,
            chronology=chronology_index,
            redactor=redactor,
        )

        citation_refs = dict.fromkeys(
            [citation.ref for checklist in filing_checklists for citation in checklist.citations]
            + [ref for card in documents_and_rebuttals.rebuttals for ref in card.citations]
        )
        statutes = lookup_verified_statutes(self.statute_paths, citation_refs)

        safe_case_title = redactor.apply(raw_case_title)
        generated_at = self.store._utc(None) if hasattr(self.store, "_utc") else datetime.now(UTC)

        return BattlePackResponse(
            session_id=session_id,
            case_title=safe_case_title,
            latest_turn_id=latest_turn_id,
            workbench_revision=workbench_revision,
            snapshot_fingerprint=snapshot_fingerprint,
            generated_at=generated_at,
            requested_scenario=scenario,
            detected_scenario=detected_scenario,
            detected_scenario_label=_SCENARIO_LABELS[detected_scenario],
            effective_scenario=effective_scenario,
            effective_scenario_label=_SCENARIO_LABELS[effective_scenario],
            available_scenarios=list(SCENARIO_OPTIONS),
            jurisdiction_label=jurisdiction_label,
            small_claim_threshold_yuan=small_claim_threshold_yuan,
            has_ai_content=has_ai_content,
            ai_disclosure=AI_DISCLOSURE_LABEL if has_ai_content else None,
            redacted=redact,
            redaction_summary=redactor.summary(),
            confirmed_facts=confirmed_facts,
            bound_attachments=bound_attachments,
            reminders=reminders,
            document_versions_count=document_versions_count,
            evidence_audit=evidence_audit,
            chronology_index=chronology_index,
            filing_checklists=filing_checklists,
            documents_and_rebuttals=documents_and_rebuttals,
            citation_metadata={ref: _citation_metadata(statutes.get(ref)) for ref in citation_refs},
            disclaimer=BATTLE_PACK_DISCLAIMER,
        )
