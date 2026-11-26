"""Traceable local contract checklist 2.0 (38 scenario risk rules + missing clause checks).

Zero LLM calls, zero AI quota consumption, never an automatic validity judgment.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from app.tools.materials import review_sources
from app.tools.schemas import MaterialReviewRequest

ContractType = Literal[
    "general",
    "rental",
    "labor",
    "renovation",
    "lending",
    "prepaid",
]

CONTRACT_TYPES: tuple[dict[str, str], ...] = (
    {"id": "general", "label": "通用合同"},
    {"id": "rental", "label": "租房合同"},
    {"id": "labor", "label": "劳动合同"},
    {"id": "renovation", "label": "装修合同"},
    {"id": "lending", "label": "民间借贷"},
    {"id": "prepaid", "label": "预付消费"},
)

CONTRACT_TYPE_LABELS: dict[str, str] = {
    item["id"]: item["label"] for item in CONTRACT_TYPES
}


class ContractReviewRequest(MaterialReviewRequest):
    contract_type: ContractType = "general"


@dataclass(frozen=True, slots=True)
class ContractRiskRule:
    rule_id: str
    category: ContractType
    severity: Literal["high", "medium"]
    pattern: str
    issue: str
    question: str
    suggestion: str
    suggested_replacement: str
    citation: str


@dataclass(frozen=True, slots=True)
class MissingClauseCheck:
    clause_id: str
    category: ContractType
    title: str
    importance: Literal["high", "medium"]
    detect_pattern: str
    reason: str
    suggested_clause: str
    citation: str


# ---------------------------------------------------------------------------
# Deterministic High-Risk Clause Rules (38 rules across general + 5 scenarios)
# Every citation exists in data/legal_library/2026-10-25/machine-statutes.jsonl or data/seed_statutes.yaml
# ---------------------------------------------------------------------------

RISK_RULES: tuple[ContractRiskRule, ...] = (
    # --- General pack (7 rules, always evaluated) ---
    ContractRiskRule(
        rule_id="gen_no_refund",
        category="general",
        severity="high",
        pattern=r"概不退款|不予退款|一律不退|不得退款",
        issue="退款条件过于绝对",
        question="是否区分未履行、经营者违约、消费者自身原因等不同情况？",
        suggestion="建议明确各类解除或退款情形、已实际履行部分的结算依据、退款期限及争议处理方式。",
        suggested_replacement="合同解除或提前终止的，双方应区分违约责任与实际履约进度进行结算；非因守约方原因解除的，应在7个工作日内原路退还尚未履行的对应款项。",
        citation="民法典.第四百九十七条",
    ),
    ContractRiskRule(
        rule_id="gen_sole_interpretation",
        category="general",
        severity="high",
        pattern=r"最终解释权|单方解释",
        issue="解释权单方保留",
        question="双方对条款理解不一致时如何协商，是否保留依法解决争议的渠道？",
        suggestion="建议改为：双方按合同目的和交易习惯协商解释，无法协商时依约定的合法争议解决渠道处理。",
        suggested_replacement="双方对本合同条款理解发生分歧的，应按照合同目的、诚实信用原则及交易习惯协商解释；协商不成的，依法提交有管辖权的人民法院或约定仲裁机构裁决。",
        citation="消费者权益保护法.第二十六条",
    ),
    ContractRiskRule(
        rule_id="gen_blanket_exemption",
        category="general",
        severity="high",
        pattern=r"不承担(?:任何)?责任|一概免责|概不负责|免责",
        issue="责任排除范围待核对",
        question="免责是否包含自身过错、人身损害或故意及重大过失造成的损失？",
        suggestion="建议列明具体责任范围和除外情形，删除一概免责表述，分别约定各方违约后的处理方式。",
        suggested_replacement="除法定不可抗力外，任何一方因过错造成对方人身损害或财产损失的，应依法承担相应赔偿责任；因故意或重大过失致损的不得免责。",
        citation="民法典.第五百零六条",
    ),
    ContractRiskRule(
        rule_id="gen_unilateral_change",
        category="general",
        severity="high",
        pattern=r"单方变更|随时调整|随时修改|无需通知即可修改",
        issue="单方变更条件不清",
        question="变更是否须双方同意，重大变化时另一方能否退出或结算？",
        suggestion="建议明确变更事由、通知期限及双方书面确认程序，对无法达成一致时的退出和结算作出约定。",
        suggested_replacement="本合同核心条款（含价款、履约内容、期限等）须经双方书面协商一致方可变更；若一方提出重大调整而另一方不同意的，不同意方有权无责解除合同并结算未履行款项。",
        citation="民法典.第五百四十三条",
    ),
    ContractRiskRule(
        rule_id="gen_auto_renewal",
        category="general",
        severity="medium",
        pattern=r"自动续费|自动续约|默认续期",
        issue="自动续约与取消流程待核对",
        question="是否有清楚的确认、扣费前提醒和便捷取消途径？",
        suggestion="建议写明续期长度、金额、提醒方式、取消路径及取消生效时间，并核对实际订购页面与提醒记录。",
        suggested_replacement="如开通自动续费，服务提供方应在每次扣费前不少于5日通过显著弹窗、短信等方式明确提醒续期时长及金额，并提供随时可一键取消且不设额外障碍的退订通道。",
        citation="消费者权益保护法实施条例.第十条",
    ),
    ContractRiskRule(
        rule_id="gen_excessive_penalty",
        category="general",
        severity="high",
        pattern=r"违约金.{0,12}(?:50%|百分之五十|100%|百分之一百|双倍|两倍|全额|全部费用)",
        issue="违约金比例可能畸高",
        question="约定违约金是否远超实际可能造成的损失，是否仅单方约束您这一方？",
        suggestion="建议将违约金调整为与实际损失相当的合理比例（常见不超过未履行部分或总价的20%–30%），并保持双方对等。",
        suggested_replacement="任何一方违约的，应向守约方支付相当于违约对应价款20%的违约金；约定的违约金低于或过分高于实际损失的，双方可依法请求调整。",
        citation="民法典.第五百八十五条",
    ),
    ContractRiskRule(
        rule_id="gen_remote_jurisdiction",
        category="general",
        severity="medium",
        pattern=r"(?:由|向).{0,10}(?:甲方|出租方|商家|公司|卖方)所在地.{0,8}(?:法院|仲裁)",
        issue="争议管辖可能增加异地维权成本",
        question="对方注册地是否与您所在地或合同履行地不同，是否存在异地诉讼/高额仲裁费负担？",
        suggestion="建议优先改为合同履行地或原告/被告住所地有管辖权的人民法院，慎重选择收费较高的商事仲裁条款。",
        suggested_replacement="因履行本合同发生的争议，双方应友好协商解决；协商不成的，任何一方均有权向合同履行地或被告住所地有管辖权的人民法院提起诉讼。",
        citation="民法典.第四百九十六条",
    ),
    # --- Rental pack (6 rules) ---
    ContractRiskRule(
        rule_id="rent_deposit_forfeit",
        category="rental",
        severity="high",
        pattern=r"押金.{0,12}(?:不退|不予退还|概不退还|没收|扣除全部)",
        issue="押金一概没收条款风险高",
        question="是否区分轻微违约、已结清费用与实际损失，明确无正当理由不得扣减押金？",
        suggestion="建议写明退租交接清点后押金的退还时限，仅在有合法凭证的实际欠费或人为损坏范围内据实抵扣。",
        suggested_replacement="租期届满或依法解除合同、承租人交还房屋并结清应付费用后，出租人应在3个工作日内将押金全额原路退还；确有人为损坏的，凭正规维修凭证据实扣减，余款退还。",
        citation="住房租赁条例.第十条",
    ),
    ContractRiskRule(
        rule_id="rent_tenant_bears_all_repair",
        category="rental",
        severity="high",
        pattern=r"(?:一切|全部|所有).{0,8}维修.{0,10}(?:承租人|乙方|租客)(?:自行)?承担|维修费用均由(?:承租人|乙方|租客)承担",
        issue="房屋维修义务全部转嫁租客",
        question="主体结构、水管电路老化及原配家电自然故障是否也被推给租客自费维修？",
        suggestion="建议区分自然老化故障（由出租人承担）与承租人人为使用不当损坏（由承租人承担）。",
        suggested_replacement="房屋主体结构、隐蔽水电管线及出租人提供的家电设施在正常使用下发生自然老化或故障的，由出租人在接到通知后3日内负责维修并承担费用；逾期未修的承租人可自行维修并在租金中抵扣。",
        citation="民法典.第七百一十二条",
    ),
    ContractRiskRule(
        rule_id="rent_wear_and_tear_charge",
        category="rental",
        severity="high",
        pattern=r"(?:自然损耗|正常磨损|折旧)[^，。；\n]{0,10}(?:(?<![不免])赔偿|(?<![不免])扣款|从押金中扣除|照价赔偿)",
        issue="要求承租人为正常磨损付费",
        question="房屋及家具日常居住后的自然折旧和正常损耗是否被要求照价赔偿或扣押金？",
        suggestion="依据《民法典》第710条，承租人按约定正常使用产生的自然损耗不承担赔偿责任，建议删除该扣费约定。",
        suggested_replacement="承租人按照约定及房屋居住性质正常使用房屋及室内设施，由此产生的自然损耗与正常磨损，承租人不承担赔偿或翻新费用。",
        citation="民法典.第七百一十条",
    ),
    ContractRiskRule(
        rule_id="rent_forced_eviction",
        category="rental",
        severity="high",
        pattern=r"停水|停电|断网|换锁|清理物品|强制腾退",
        issue="允许出租方单方停水电或强行换锁",
        question="发生租金或续约分歧时，对方是否有权未经司法程序直接断水电、换门锁或处置室内私人物品？",
        suggestion="建议删除停水停电、强行换锁及自行处置财物条款，改为书面催告并依法定程序解决。",
        suggested_replacement="租赁期间发生欠租或其他违约争议的，出租人应书面通知并给予不少于7日合理宽限期；任何一方不得采取停水、停电、换锁或擅自处置室内物品等自力救济行为，争议依法定途径解决。",
        citation="民法典.第七百零八条",
    ),
    ContractRiskRule(
        rule_id="rent_unilateral_rent_hike",
        category="rental",
        severity="high",
        pattern=r"(?:随时|单方).{0,6}(?:涨租|上调租金|调整租金)",
        issue="租期内单方涨租风险",
        question="合同约定的租赁期限内，租金是否被允许随市场行情单方上调？",
        suggestion="建议明确整个合同期内租金固定不变，续租租金调整需提前30日由双方书面协商确认。",
        suggested_replacement="本合同约定的租赁期限内，租金标准固定不变，出租人不得单方上调租金或新增未约定收费项目；租期届满续租的，租金由双方提前30日书面协商确定。",
        citation="民法典.第五百四十三条",
    ),
    ContractRiskRule(
        rule_id="rent_sale_terminates_lease",
        category="rental",
        severity="medium",
        pattern=r"(?:卖房|房屋出售).{0,10}(?:立即搬离|无条件解约|合同自动终止)",
        issue="“卖房即赶人”违背买卖不破租赁",
        question="出租人出售房屋时是否要求承租人无条件搬离且无补偿？",
        suggestion="依据《民法典》第725条，租期内房屋所有权变动不影响租赁合同效力；如需提前收回须双方协商一致并合理补偿。",
        suggested_replacement="租赁期内房屋所有权发生变动的，不影响本租赁合同的继续有效；若出租人确需提前收回房屋，须提前30日征得承租人书面同意并退还剩余租金、押金及支付相当于1个月租金的搬迁补偿。",
        citation="民法典.第七百二十五条",
    ),
    # --- Labor pack (7 rules) ---
    ContractRiskRule(
        rule_id="labor_probation_over_limit",
        category="labor",
        severity="high",
        pattern=r"试用期.{0,8}(?:7个月|七个月|8个月|八个月|9个月|九个月|12个月|十二个月|一年)|合同期.{0,6}(?:1年|一年).{0,10}试用期.{0,6}(?:3个月|三个月|6个月|六个月)",
        issue="试用期长度涉嫌超过法定上限",
        question="劳动合同期限与试用期是否符合法定上限（不满1年≤1个月，1至3年≤2个月，3年以上≤6个月）？",
        suggestion="建议核对合同期限与试用期对应关系，删除超期试用或重复约定试用期的表述。",
        suggested_replacement="双方约定试用期为【1/2/3/6】个月（严格不超过《劳动合同法》第十九条法定上限），且同一用人单位与同一劳动者仅约定一次试用期。",
        citation="劳动合同法.第十九条",
    ),
    ContractRiskRule(
        rule_id="labor_probation_low_wage",
        category="labor",
        severity="high",
        pattern=r"试用期.{0,12}(?:无工资|不发工资|50%|60%|70%|百分之五十|百分之六十|百分之七十)",
        issue="试用期工资低于法定80%底线",
        question="试用期工资是否低于转正约定工资的80%或当地最低工资标准？",
        suggestion="依据《劳动合同法》第20条，试用期工资不得低于约定工资的80%且不得低于当地最低工资标准。",
        suggested_replacement="劳动者在试用期的月工资为人民币【具体金额】元，不低于转正后约定工资的80%且不低于用人单位所在地最低工资标准。",
        citation="劳动合同法.第二十条",
    ),
    ContractRiskRule(
        rule_id="labor_illegal_penalty",
        category="labor",
        severity="high",
        pattern=r"(?:提前离职|辞职|解约).{0,12}(?:支付|承担|缴纳).{0,8}违约金|劳动者.{0,8}违约金",
        issue="违法设定劳动者辞职违约金",
        question="是否不存在专项技术培训服务期或竞业限制，却约定员工提前离职要赔违约金？",
        suggestion="除《劳动合同法》第22、23条规定的专项培训服务期和竞业限制外，用人单位不得与劳动者约定违约金。",
        suggested_replacement="劳动者提前30日以书面形式（试用期内提前3日）通知用人单位即可依法解除劳动合同，除法定专项技术培训服务期及竞业限制情形外，不承担任何违约金。",
        citation="劳动合同法.第二十五条",
    ),
    ContractRiskRule(
        rule_id="labor_waive_social_insurance",
        category="labor",
        severity="high",
        pattern=r"(?:自愿放弃|不缴纳|免缴|补贴代替).{0,8}(?:社保|社会保险|五险)",
        issue="放弃或以补贴代替社保条款违法",
        question="合同是否要求员工“自愿放弃社保”或用现金补贴代替依法参保？",
        suggestion="依法缴纳社会保险是国家强制义务，放弃社保承诺无效，建议删除并明确按实际工资基数足额参保。",
        suggested_replacement="用人单位应自用工之日起30日内依法为劳动者办理社会保险登记，并按国家及当地规定按月足额缴纳各项社会保险费。",
        citation="劳动法.第七十二条",
    ),
    ContractRiskRule(
        rule_id="labor_unpaid_overtime",
        category="labor",
        severity="high",
        pattern=r"加班费已包含|不支付加班费|自愿加班|无加班费|加班一律调休不发工资",
        issue="变相免除加班费支付义务",
        question="是否约定月薪“已包干加班费”或法定节假日加班仅调休不发工资？",
        suggestion="建议删除包干免付加班费条款，明确工作日150%、休息日不能补休200%、法定节假日300%的法定核算标准。",
        suggested_replacement="用人单位确因工作需要安排加班的，应依法按工作日150%、休息日不能安排补休200%、法定休假日300%（法定节假日不得以调休替代）的标准按月核算支付加班工资。",
        citation="劳动合同法.第三十一条",
    ),
    ContractRiskRule(
        rule_id="labor_unilateral_transfer",
        category="labor",
        severity="high",
        pattern=r"(?:无条件服从|任意调整|单方调整).{0,8}(?:岗位|工作地点|薪资|薪酬|降薪)",
        issue="赋予单位无条件调岗降薪权限",
        question="条款是否允许公司单方随意调岗、跨城调动或降薪而不需员工书面同意？",
        suggestion="变更劳动合同核心内容原则上应经双方协商一致并采用书面形式，建议限定调岗需合理且不得降低薪资。",
        suggested_replacement="变更工作岗位、工作地点或劳动报酬的，应经双方平等协商一致并签署书面变更协议；因生产经营需要确需合理调整岗位的，不得带有侮辱性或惩罚性且不得降低劳动者原有薪酬待遇。",
        citation="劳动合同法.第三十五条",
    ),
    ContractRiskRule(
        rule_id="labor_noncompete_no_comp",
        category="labor",
        severity="high",
        pattern=r"竞业限制.{0,15}(?:无补偿|不支付补偿|补偿已包含在工资中|超过两年|三年|五年)",
        issue="竞业限制无经济补偿或期限超2年",
        question="普通非涉密岗位是否被强加竞业限制，或未约定离职后按月支付的经济补偿及超2年期限？",
        suggestion="竞业限制仅适用于高管、高技及其他负有保密义务人员，期限不得超过2年，且离职后须按月支付经济补偿。",
        suggested_replacement="如劳动者确属负有保密义务的人员，竞业限制期限不超过2年，且在解除或终止劳动合同后，用人单位应按月向劳动者支付不低于离职前12个月平均工资30%的竞业限制经济补偿；未按月支付满3个月的，劳动者有权解除竞业限制约定。",
        citation="劳动合同法.第二十四条",
    ),
    # --- Renovation pack (6 rules) ---
    ContractRiskRule(
        rule_id="reno_open_ended_additions",
        category="renovation",
        severity="high",
        pattern=r"按实际发生结算|增项无上限|漏项另行计费|口头确认即可施工",
        issue="开口合同极易引发恶意增项",
        question="未做书面报价与签证确认的增项是否也可随意加价，是否缺乏增项上限约束？",
        suggestion="建议约定闭口总价或设置增项比例上限（如不超过总价5%），且未经业主书面签字确认的增项不予结算。",
        suggested_replacement="本工程采用闭口包干/预算上限方式，非因业主主动提出设计变更，施工方漏项不予增费；确需增项的，须提前出具书面报价单并经业主签字确认，累计增项不得超过合同总价的5%，未经书面确认的增项业主有权拒付。",
        citation="民法典.第七百七十条",
    ),
    ContractRiskRule(
        rule_id="reno_high_prepayment",
        category="renovation",
        severity="high",
        pattern=r"(?:首付|开工前支付|进场前支付).{0,10}(?:60%|70%|80%|90%|全款|百分之六十|百分之七十|百分之八十)",
        issue="开工前首付比例过高风险大",
        question="工程尚未动工或水电未验收便要求支付60%以上工程款，施工方停工或跑路如何保障？",
        suggestion="建议改为按施工节点分期付款（如开工20%–30%、水电验收后30%、泥木验收后30%、竣工验收合格且整改完毕后付尾款10%）。",
        suggested_replacement="工程款按阶段验收后支付：开工进场付25%，水电隐蔽工程验收合格付30%，泥木油漆验收合格付30%，竣工整体验收合格且整改完成后付尾款15%（可留5%质保金）。",
        citation="民法典.第七百八十二条",
    ),
    ContractRiskRule(
        rule_id="reno_no_delay_penalty",
        category="renovation",
        severity="high",
        pattern=r"工期顺延|延期不承担责任|不约定竣工日期|工期以实际为准",
        issue="工期约束缺失或无限顺延",
        question="合同是否缺乏明确竣工日期及施工方逾期每日违约金标准？",
        suggestion="建议写明具体开竣工日期、仅限不可抗力或业主书面确认变更方可顺延，并约定逾期每日违约金及超期解约权。",
        suggested_replacement="本工程总工期为【天数】日历天，自____年__月__日开工至____年__月__日竣工。非因不可抗力或业主书面确认的变更不得顺延；施工方逾期竣工的，每逾期一日按合同总价的万分之五（或每日【金额】元）支付违约金，逾期超过30日的业主有权解除合同。",
        citation="民法典.第五百七十七条",
    ),
    ContractRiskRule(
        rule_id="reno_no_warranty",
        category="renovation",
        severity="high",
        pattern=r"验收后概不负责|不提供质保|质保期不超过三个月|无保修",
        issue="缩水或免除法定最低保修期",
        question="水电管线、装饰装修及卫生间防水保修期是否低于法定2年/5年标准？",
        suggestion="依据《建设工程质量管理条例》第40条，有防水要求的防渗漏最低保修5年，电气管线、给排水管道和装修工程最低保修2年。",
        suggested_replacement="自竣工验收合格之日起，一般装饰装修及水电管线工程保修期不少于2年，有防水要求的厨卫及房间防渗漏保修期不少于5年；保修期内出现施工质量问题的，施工方应在接到通知后48小时内免费上门维修。",
        citation="建设工程质量管理条例.第四十条",
    ),
    ContractRiskRule(
        rule_id="reno_subcontract_hidden",
        category="renovation",
        severity="medium",
        pattern=r"有权任意转包|自行转包|发包方不得干涉分包",
        issue="允许施工方擅自转包导致质量失控",
        question="装修公司是否可能将工程违法转包给无资质游击队而逃避质量责任？",
        suggestion="建议禁止未经业主书面同意转包或分包主要工程，并明确即便经同意分包，总承包方仍对全部质量承担连带责任。",
        suggested_replacement="未经业主书面同意，施工方不得将本工程整体转包或将主体施工项目分包给第三方；擅自转包的，业主有权解除合同并要求施工方承担合同总价20%的违约金。",
        citation="民法典.第七百七十二条",
    ),
    ContractRiskRule(
        rule_id="reno_deemed_accepted",
        category="renovation",
        severity="medium",
        pattern=r"逾期未验收视为合格|入住即视为验收合格|付款即视为验收通过",
        issue="“默示视为验收合格”陷阱",
        question="隐蔽工程瑕疵或未完成整改时，是否可能因您搬入居住或付款而被直接认定验收合格？",
        suggestion="建议约定验收须以双方共同签署书面验收单为准，且付款或入住不免除施工方对隐蔽工程瑕疵及保修期的责任。",
        suggested_replacement="各阶段及竣工验收均须以双方共同到场核验并签署书面验收合格单为准；业主提前搬入、暂付部分款项或未及时验收的，均不免除施工方对施工质量瑕疵的整改及保修责任。",
        citation="民法典.第七百八十条",
    ),
    # --- Lending pack (6 rules) ---
    ContractRiskRule(
        rule_id="lend_deduct_interest_upfront",
        category="lending",
        severity="high",
        pattern=r"砍头息|预先扣除利息|先扣息|从本金中扣除利息|服务费从本金扣除",
        issue="涉嫌违规预先扣除“砍头息”",
        question="出借方是否从借款本金中预先扣除了利息、手续费或服务费？",
        suggestion="依据《民法典》第670条，借款利息不得预先在本金中扣除；预先扣除的，按实际到手借款数额返还并计息。",
        suggested_replacement="借款本金以出借人实际足额交付至借款人指定账户的金额为准，出借人不得以利息、服务费、咨询费等名义预先在本金中扣减任何款项。",
        citation="民法典.第六百七十条",
    ),
    ContractRiskRule(
        rule_id="lend_excessive_interest",
        category="lending",
        severity="high",
        pattern=r"月息[2-9]分|月利率[2-9]%|年利率(?:2[5-9]|[3-9]\d|1\d\d)%|日息千分之[1-9]|利滚利|复利计息",
        issue="约定利率或复利可能超过法定保护上限",
        question="换算年化利率是否超过合同成立时一年期LPR的四倍，或存在违法“利滚利”复利？",
        suggestion="民间借贷利率受司法保护上限约束（一年期LPR的4倍），超出部分不受法律保护，建议按合法明确的单利年化利率约定。",
        suggested_replacement="本笔借款按年利率【具体数值，不超过合同成立时一年期LPR的四倍】%计收单利，不计复利，不另行收取任何变相砍头息或服务费。",
        citation="民法典.第六百八十条",
    ),
    ContractRiskRule(
        rule_id="lend_cash_no_proof",
        category="lending",
        severity="medium",
        pattern=r"现金交付无凭证|无需转账记录|口头约定利息",
        issue="现金交付或口头利息易致举证困难",
        question="大额借款是否通过银行/微信/支付宝留痕交付，利息是否写明在书面借条中？",
        suggestion="大额借款务必通过实名银行转账并备注“借款”，同步在借条中写明转账账户与利率；自然人借款未书面约定利息视为无息。",
        suggested_replacement="出借人应通过银行转账方式向借款人本人实名账户（户名：____，账号：____）足额支付借款本金，并以银行转账回单作为借款实际交付的凭证。",
        citation="民法典.第六百七十九条",
    ),
    ContractRiskRule(
        rule_id="lend_collection_abuse",
        category="lending",
        severity="high",
        pattern=r"爆通讯录|上门催收|限制人身自由|强制扣押个人物品",
        issue="含违规暴力或侵权催收条款",
        question="条款是否试图授权对方骚扰亲友通讯录、非法上门或擅自扣押财物？",
        suggestion="任何侵害人身安全、人格尊严及非法处置财产的催收条款均属无效，建议立即删除并拒绝签署含此类条款的借贷协议。",
        suggested_replacement="如发生逾期还款，出借人应通过合法沟通、调解或向人民法院提起诉讼等法定方式主张权利，不得采取骚扰无关第三人、威胁恐吓或擅自扣押财物等违法催收行为。",
        citation="民法典.第五百零六条",
    ),
    ContractRiskRule(
        rule_id="lend_unilateral_acceleration",
        category="lending",
        severity="medium",
        pattern=r"随时要求提前还清|无理由宣布全部到期",
        issue="允许出借方无理由随时要求提前还款",
        question="在您按期履约的情况下，出借方是否有权无故单方宣布借款提前全部到期？",
        suggestion="建议明确仅在借款人发生实质逾期且经书面催告宽限期满仍未履约时，方可要求提前清偿。",
        suggested_replacement="借款人按约履行还款义务期间，出借人不得无故要求提前还款；仅当借款人逾期还款超过15日且经书面催告仍未补足时，出借人方可依法主张提前到期。",
        citation="民法典.第六百七十五条",
    ),
    ContractRiskRule(
        rule_id="lend_disguised_penalty",
        category="lending",
        severity="high",
        pattern=r"逾期.{0,8}(?:日违约金|滞纳金).{0,8}(?:1%|2%|千分之五|百分之)",
        issue="变相高额逾期滞纳金/违约金",
        question="逾期利息、违约金及其他费用合计折算年化是否远超一年期LPR的四倍上限？",
        suggestion="民间借贷逾期利息、违约金与其他费用总计受法定利率上限约束，建议明确合并上限不超过一年期LPR四倍。",
        suggested_replacement="借款人逾期还款的，自逾期之日起按未还本金以年利率【具体数值】%支付逾期利息；逾期利息、违约金及其他费用合并计算不得超过合同成立时一年期LPR的四倍。",
        citation="民法典.第五百八十五条",
    ),
    # --- Prepaid pack (6 rules) ---
    ContractRiskRule(
        rule_id="prep_expire_forfeit",
        category="prepaid",
        severity="high",
        pattern=r"过期作废|逾期清零|到期余额不退|有效期满余额归商家",
        issue="“过期作废/余额清零”霸王条款",
        question="预付卡或课程包到期后，未消费的剩余金额是否会被商家直接清零没收？",
        suggestion="依据2025年最高法《预付式消费司法解释》第9条，排除消费者退费或限制余额使用的格式条款无效，建议约定到期可免费顺延或退还余额。",
        suggested_replacement="预付卡/服务包有效期届满仍有未使用余额的，消费者有权选择免费办理延期继续使用，或申请扣除已消费部分后原路退还剩余本金。",
        citation="预付式消费司法解释.第九条",
    ),
    ContractRiskRule(
        rule_id="prep_no_transfer",
        category="prepaid",
        severity="high",
        pattern=r"不得转卡|禁止转让|仅限本人使用不得转赠|转卡收取.{0,8}(?:30%|40%|50%|高额)手续费",
        issue="不合理禁止转卡或收高额转卡费",
        question="消费者无法继续使用时，是否被完全禁止将预付卡转让给他人或被收取畸高手续费？",
        suggestion="依据《预付式消费司法解释》第11条，消费者依法转让预付式消费合同债权，通知到达经营者即发生效力。",
        suggested_replacement="消费者因个人原因无法继续消费的，有权将剩余预付权益转让给符合服务条件的第三人，自转让通知到达经营者时生效；经营者应免费或仅按合理工本费协助办理变更手续。",
        citation="预付式消费司法解释.第十一条",
    ),
    ContractRiskRule(
        rule_id="prep_original_price_deduct",
        category="prepaid",
        severity="high",
        pattern=r"退费按原价扣除|赠送课时按原价扣|按门市价扣减|不按折扣价结算",
        issue="退费一律按虚高原价扣费风险",
        question="若因商家原因导致退费，是否仍被要求按虚高门市原价扣减已消费部分？",
        suggestion="依据《预付式消费司法解释》第18、19条，非因消费者原因退费应按折扣价及优惠比例扣减；商家主张原价扣费亦须以真实合理原价为前提。",
        suggested_replacement="非因消费者原因解除合同退费的，已兑付商品或服务按实际折扣价及优惠比例扣减；因消费者原因退费的，应按双方确认的合理单价据实结算并在7个工作日内退还余款。",
        citation="预付式消费司法解释.第十八条",
    ),
    ContractRiskRule(
        rule_id="prep_no_cooling_off",
        category="prepaid",
        severity="high",
        pattern=r"一经售出概不退换|付款即不可反悔|开卡后一律不退",
        issue="剥夺预付消费7日冷静期退费权",
        question="条款是否直接排除了消费者自付款之日起7日内请求退还预付款本金的权利？",
        suggestion="依据《预付式消费司法解释》第14条，除法定例外情形外，消费者自付款之日起7日内有权请求返还预付款本金。",
        suggested_replacement="消费者自付款之日起7日内（不存在曾从经营者处获得过相同商品或服务等法定例外情形），有权无理由请求解除合同并全额返还预付款本金。",
        citation="预付式消费司法解释.第十四条",
    ),
    ContractRiskRule(
        rule_id="prep_relocation_no_refund",
        category="prepaid",
        severity="high",
        pattern=r"门店搬迁.{0,10}不得退费|更换老师.{0,10}不得退费|闭店转至其他门店不予退款",
        issue="门店搬迁/换师/闭店仍拒不退费",
        question="商家迁址造成明显不便、擅自更换核心师资或闭店转店时，是否仍限制消费者解约退费？",
        suggestion="依据《预付式消费司法解释》第13条，经营者变更场所造成明显不便或未经同意转让义务的，消费者有权解约退费。",
        suggested_replacement="如经营者变更服务场所给消费者造成明显不便、擅自降低服务标准或停业闭店的，消费者有权立即解除合同，经营者应按实际折扣价扣除已消费部分后全额退还剩余预付款并支付同期利息。",
        citation="预付式消费司法解释.第十三条",
    ),
    ContractRiskRule(
        rule_id="prep_unilateral_price_change",
        category="prepaid",
        severity="medium",
        pattern=r"课时费随时调整|权益以门店最新公告为准|保留修改会员权益的权利",
        issue="办卡后单方缩水会员权益或涨价",
        question="充值办卡后，商家是否可单方修改门店公告、限制预约名额或提高扣次标准？",
        suggestion="建议约定已购卡项的服务标准与扣费规则在有效期内保持不变，商家单方缩水权益时消费者有权无责退费。",
        suggested_replacement="消费者已购卡项对应的服务内容、预约规则及扣费标准在合同期内不得单方降低或涨价；经营者单方变更规则减损消费者权益的，消费者有权选择按原条件履约或解除合同全额退还余额。",
        citation="消费者权益保护法实施条例.第十七条",
    ),
)

# ---------------------------------------------------------------------------
# Missing Mandatory Clause Checks (3 universal + 5 per specific contract type)
# ---------------------------------------------------------------------------

MISSING_CLAUSE_CHECKS: tuple[MissingClauseCheck, ...] = (
    # --- General (3) ---
    MissingClauseCheck(
        clause_id="gen_missing_parties",
        category="general",
        title="缺少明确的签约主体身份与联系方式",
        importance="high",
        detect_pattern=r"身份证|统一社会信用代码|营业执照|法定代表人|住所|联系电话",
        reason="一旦发生违约需要投诉或起诉，缺少对方完整法定名称、身份证号或信用代码会导致难以立案。",
        suggested_clause="甲方（名称/姓名、统一社会信用代码/身份证号、住所、联系电话）：____；乙方（名称/姓名、统一社会信用代码/身份证号、住所、联系电话）：____。",
        citation="民事诉讼法.第一百二十二条",
    ),
    MissingClauseCheck(
        clause_id="gen_missing_breach_refund",
        category="general",
        title="缺少明确的违约责任与退费结算方式",
        importance="high",
        detect_pattern=r"违约责任|违约金|退还|退款|赔偿损失|解除合同",
        reason="未约定违约后果和退款期限时，对方违约后容易拖延结算或扯皮推责。",
        suggested_clause="任何一方不履行主要义务或履行不符合约定的，守约方书面催告后7日内未整改的，有权解除合同，违约方应在7个工作日内退还对应款项并承担违约责任。",
        citation="民法典.第五百七十七条",
    ),
    MissingClauseCheck(
        clause_id="gen_missing_dispute_resolution",
        category="general",
        title="缺少争议解决方式与管辖约定",
        importance="medium",
        detect_pattern=r"争议解决|人民法院|起诉|仲裁|管辖",
        reason="未写明争议解决条款可能引发管辖争议，建议明确约定友好协商不成时向合同履行地或被告住所地法院起诉。",
        suggested_clause="因本合同引起的或与本合同有关的任何争议，双方应先友好协商解决；协商不成的，任何一方均有权向合同履行地或被告住所地有管辖权的人民法院提起诉讼。",
        citation="民事诉讼法.第二十四条",
    ),
    # --- Rental (5) ---
    MissingClauseCheck(
        clause_id="rent_missing_deposit_rule",
        category="rental",
        title="缺少押金数额、退还时限与扣减条件",
        importance="high",
        detect_pattern=r"押金.{0,20}(?:退还|返还|工作日|日内|扣减)",
        reason="《住房租赁条例》第10条要求在合同中明确押金数额、返还时间及扣减情形，缺失极易引发退租克扣押金纠纷。",
        suggested_clause="承租人支付押金人民币____元。租赁期满或合同依法解除、交接完毕且结清水电燃气物业费后，出租人应在3个工作日内将押金无息原路退还；仅在有合法凭证的人为损坏或欠费范围内据实扣减。",
        citation="住房租赁条例.第十条",
    ),
    MissingClauseCheck(
        clause_id="rent_missing_repair_duty",
        category="rental",
        title="缺少房屋及家电维修责任划分",
        importance="high",
        detect_pattern=r"维修|修理|维护责任|自然损耗",
        reason="未明确维修归属时，热水器/空调/水管等自然老化故障常被房东推给租客买单。",
        suggested_clause="房屋主体结构、隐蔽管线及原有家电设施在正常使用下出现故障或自然老化的，由出租人在接到通知后3日内免费维修；逾期未修的，承租人可自行维修并凭票据在租金中抵扣。",
        citation="民法典.第七百一十三条",
    ),
    MissingClauseCheck(
        clause_id="rent_missing_handover_inventory",
        category="rental",
        title="缺少交房物品清单与水电气读数交接约定",
        importance="medium",
        detect_pattern=r"交接清单|物品清单|水表|电表|燃气表|交房验收",
        reason="入住未确认房屋现状与表底读数，退租时很难证明原有划痕或历史欠费与自己无关。",
        suggested_clause="交房当日双方共同核对室内家具家电明细、房屋现状并拍照/录像留存，登记水、电、燃气表底数并签字确认；退租交接以该清单为基准核对。",
        citation="民法典.第七百三十三条",
    ),
    MissingClauseCheck(
        clause_id="rent_missing_early_termination",
        category="rental",
        title="缺少提前解约通知期与违约金上限",
        importance="medium",
        detect_pattern=r"提前解约|提前退租|提前解除|违约金",
        reason="未约定提前解约规则时，一方突发变动容易产生高额赔偿争议。",
        suggested_clause="任何一方确需提前解除合同的，应提前30日书面通知对方并支付相当于1个月租金的违约金；经出租人同意由承租人协助找到新租客承接的，不收取违约金。",
        citation="民法典.第五百八十五条",
    ),
    MissingClauseCheck(
        clause_id="rent_missing_safety_habitability",
        category="rental",
        title="缺少居住安全、空气质量及渗漏瑕疵处理条款",
        importance="high",
        detect_pattern=r"甲醛|空气质量|环保|漏水|渗水|安全|适居",
        reason="新装修房或老旧房易现甲醛超标、漏水等问题，提前约定检测与无责解约权能大幅降低维权门槛。",
        suggested_clause="出租人保证房屋符合居住安全及室内空气质量国家标准、无严重渗漏隐患；如经检测甲醛等有害物质超标或出现影响正常居住的重大瑕疵经催告未修复的，承租人有权随时无责解除合同并全额退还押金及未住期间租金。",
        citation="民法典.第七百三十一条",
    ),
    # --- Labor (5) ---
    MissingClauseCheck(
        clause_id="labor_missing_wage_payday",
        category="labor",
        title="缺少明确工资构成与每月发薪日",
        importance="high",
        detect_pattern=r"(?:发薪日|每月\d+日发放|月(?:基本)?工资[^，。；\n]{0,12}\d+[^，。；\n]{0,4}元)",
        reason="工资结构模糊（如全拆成“绩效”或只写“按公司制度”）且无发薪日，极易引发降薪和拖欠工资争议。",
        suggested_clause="劳动者正常工作时间月基本工资为人民币____元（税前），于每月____日以货币形式按时足额发放至劳动者本人银行账户；遇节假日提前发放。",
        citation="劳动合同法.第十七条",
    ),
    MissingClauseCheck(
        clause_id="labor_missing_job_and_hours",
        category="labor",
        title="缺少明确工作岗位、地点及工时制度",
        importance="high",
        detect_pattern=r"(?:工作岗位|岗位|职务).{0,30}(?:工作地点|办公地点)|标准工时|每日工作|每周工作",
        reason="《劳动合同法》第17条明确规定工作内容、地点与工作时间是劳动合同必备条款，缺失易被随意调岗或变相无偿加班。",
        suggested_clause="劳动者担任____岗位，固定工作地点为____；实行标准工时制，每日工作不超过8小时，平均每周工作不超过40小时，每周至少休息1日。",
        citation="劳动合同法.第十七条",
    ),
    MissingClauseCheck(
        clause_id="labor_missing_social_insurance",
        category="labor",
        title="缺少依法缴纳社会保险与公积金约定",
        importance="high",
        detect_pattern=r"社会保险|社保|五险|公积金",
        reason="明确写明依法按实缴基数参保，有助于防范不缴、漏缴或按最低基数缴纳社保的风险。",
        suggested_clause="用人单位应自用工之日起依法为劳动者按月足额缴纳基本养老、基本医疗、工伤、失业、生育保险及住房公积金。",
        citation="劳动法.第七十二条",
    ),
    MissingClauseCheck(
        clause_id="labor_missing_probation_clarity",
        category="labor",
        title="缺少试用期期限与录用考核标准说明",
        importance="medium",
        detect_pattern=r"试用期|无试用期|转正",
        reason="若存在试用期却未写明期限、试用期工资及清晰录用条件，入职后容易产生超期试用或随意辞退争议。",
        suggested_clause="本合同试用期为____个月（或不设试用期），试用期月工资为人民币____元（不低于转正工资的80%）；具体录用条件以本合同附件书面载明为准。",
        citation="劳动合同法.第十九条",
    ),
    MissingClauseCheck(
        clause_id="labor_missing_overtime_rule",
        category="labor",
        title="缺少加班核算与加班费支付条款",
        importance="medium",
        detect_pattern=r"加班费|加班工资|150%|200%|300%|延长工作时间",
        reason="未明确加班费计算基数与支付规则，离职追索加班费时容易被按最低工资标准压低基数。",
        suggested_clause="用人单位安排加班的，以劳动者本合同约定月工资为基数，依法按工作日150%、休息日不能补休200%、法定休假日300%支付加班费。",
        citation="劳动法.第四十四条",
    ),
    # --- Renovation (5) ---
    MissingClauseCheck(
        clause_id="reno_missing_price_cap",
        category="renovation",
        title="缺少合同总价与增项上限/书面签证约定",
        importance="high",
        detect_pattern=r"增项|总价|预算|变更签证|闭口",
        reason="装修纠纷超半数源于“低价签约、中途天价增项”，必须写死总价构成及增项书面确认与比例上限。",
        suggested_clause="本工程合同总价为人民币____元（含详细报价清单）。非经业主书面签字确认的设计变更不予计费，施工方漏项费用自行承担，累计合理增项不得超过合同总价的5%。",
        citation="民法典.第五百一十条",
    ),
    MissingClauseCheck(
        clause_id="reno_missing_timeline_penalty",
        category="renovation",
        title="缺少明确竣工日期与延期违约金",
        importance="high",
        detect_pattern=r"(?:竣工日期|完工日期|总工期).{0,25}(?:延期|逾期|违约金)",
        reason="缺少明确完工日与每日逾期赔付标准，施工队极易拖延工期或同时跑多个工地。",
        suggested_clause="本工程于____年__月__日开工，____年__月__日竣工，总工期____天。施工方无正当理由逾期竣工的，每逾期一日按合同总价万分之五向业主支付违约金。",
        citation="民法典.第五百七十七条",
    ),
    MissingClauseCheck(
        clause_id="reno_missing_stage_acceptance",
        category="renovation",
        title="缺少分阶段验收与尾款留存节点",
        importance="high",
        detect_pattern=r"水电验收|阶段验收|分期付款|竣工验收|尾款",
        reason="不把付款与水电、泥木、竣工验收挂钩，后期发现返工问题将丧失制约筹码。",
        suggested_clause="工程款按水电、泥木、油漆、竣工四阶段经业主书面验收合格后分期支付，竣工验收合格且全部整改完成后付至95%，余5%作为质保金于保修满1年无质量问题后结清。",
        citation="民法典.第七百八十条",
    ),
    MissingClauseCheck(
        clause_id="reno_missing_material_spec",
        category="renovation",
        title="缺少主材辅材品牌、型号及环保等级清单",
        importance="medium",
        detect_pattern=r"品牌|型号|环保|甲醛|材料清单|E0|ENF",
        reason="只写“一线品牌/环保材料”不写具体型号，施工时常被以次充好偷换辅材。",
        suggested_clause="本工程所用主材及水电辅材的品牌、规格、型号、数量及环保等级（板材不低于ENF/E0级）详见附件《材料明细表》，未经业主书面同意不得更换，假一罚三。",
        citation="民法典.第七百八十一条",
    ),
    MissingClauseCheck(
        clause_id="reno_missing_warranty_clause",
        category="renovation",
        title="缺少竣工后保修期限（水电装修2年/防水5年）",
        importance="high",
        detect_pattern=r"保修|质保|防水.{0,10}5年|防水.{0,10}五年",
        reason="装修隐患常在入住后半年至两年爆发，写明法定保修期及响应时限是维权关键。",
        suggested_clause="自竣工验收合格之日起，室内装修及水电管线工程保修2年，厨卫防水防渗漏工程保修5年；保修期内施工方须在接到通知48小时内免费维修。",
        citation="建设工程质量管理条例.第四十条",
    ),
    # --- Lending (5) ---
    MissingClauseCheck(
        clause_id="lend_missing_id_numbers",
        category="lending",
        title="缺少借贷双方准确姓名与身份证号",
        importance="high",
        detect_pattern=r"身份证|公民身份号码|\d{17}[\dXx]",
        reason="仅写微信昵称或常见重名而无身份证号，起诉立案时难以满足“有明确被告”的法定条件。",
        suggested_clause="借款人：____（身份证号：____，现住址：____，联系电话：____）；出借人：____（身份证号：____）。",
        citation="民事诉讼法.第一百二十二条",
    ),
    MissingClauseCheck(
        clause_id="lend_missing_amount_delivery",
        category="lending",
        title="缺少大写本金金额与实际交付转账方式",
        importance="high",
        detect_pattern=r"(?:人民币|大写|本金).{0,25}(?:转账|银行|微信|支付宝|收讫|交付)",
        reason="自然人借款合同自实际提供借款时成立，写明大写本金及收款账户可避免金额篡改及是否实际交付的争议。",
        suggested_clause="今借到出借人人民币（大写）____元整（小写：¥____元），出借人通过银行转账支付至借款人本人实名账户（开户行及账号：____），借款人确认已足额收到。",
        citation="民法典.第六百七十九条",
    ),
    MissingClauseCheck(
        clause_id="lend_missing_repayment_date",
        category="lending",
        title="缺少明确还款日期或分期计划",
        importance="high",
        detect_pattern=r"还款日|还款期限|归还日期|分期还款|\d{4}年\d{1,2}月\d{1,2}日前(?:归还|还清)",
        reason="未写明还款期限虽可随时催告，但明确还款日能清晰固定逾期利息起算点与3年诉讼时效。",
        suggested_clause="借款人承诺于____年__月__日前一次性（或按附表分期）归还全部借款本息至出借人指定实名账户。",
        citation="民法典.第六百七十五条",
    ),
    MissingClauseCheck(
        clause_id="lend_missing_interest_clause",
        category="lending",
        title="缺少明确的借款利率及逾期利息约定",
        importance="medium",
        detect_pattern=r"利率|利息|无息|LPR|逾期利息",
        reason="依《民法典》第680条，自然人之间借款对利息没有约定或约定不明确的，依法视为没有利息。",
        suggested_clause="本笔借款借期内年利率为____%（或无息）；如借款人逾期未还，自逾期之日起按年利率____%（不超过合同成立时一年期LPR的四倍）计收逾期利息。",
        citation="民法典.第六百八十条",
    ),
    MissingClauseCheck(
        clause_id="lend_missing_signature_date",
        category="lending",
        title="缺少借款人签字按印与出具日期栏",
        importance="medium",
        detect_pattern=r"借款人(?:签字|签名|手印)|签章|出具日期|借款日期",
        reason="手写签名按印及明确签署日期能有效固定合同成立时间，避免事后否认真实性。",
        suggested_clause="借款人（手写签字并按指印）：________　　签署日期：____年__月__日",
        citation="民法典.第四百九十条",
    ),
    # --- Prepaid (5) ---
    MissingClauseCheck(
        clause_id="prep_missing_entity_info",
        category="prepaid",
        title="缺少经营者工商全称、信用代码及服务场所",
        importance="high",
        detect_pattern=r"统一社会信用代码|营业执照|公司|经营地址|服务场所",
        reason="许多健身房、教培店仅写门店简称且收款用个人码，跑路后难以锁定法律主体。",
        suggested_clause="经营者全称（与营业执照公章一致）：____；统一社会信用代码：____；实际服务场所地址：____；收款账户户名：____。",
        citation="消费者权益保护法实施条例.第二十二条",
    ),
    MissingClauseCheck(
        clause_id="prep_missing_service_unit_price",
        category="prepaid",
        title="缺少服务内容、次数、单价及折扣明细",
        importance="high",
        detect_pattern=r"单价|课时|次数|服务内容|折扣|实付",
        reason="未写明总次数、实付单价与赠送比例，退费时商家容易任意抬高单次扣费价格。",
        suggested_clause="服务项目名称：____；总次数/总课时：____次；实付总价：____元（折合单次实付单价：____元）；赠送次数/金额及折算方式：____。",
        citation="消费者权益保护法实施条例.第二十二条",
    ),
    MissingClauseCheck(
        clause_id="prep_missing_refund_settlement",
        category="prepaid",
        title="缺少退费条件、折算标准与退款时限",
        importance="high",
        detect_pattern=r"退费|退款|余额返还|7日内|七日内|冷静期",
        reason="预付消费必须写明7日冷静期退费、违约退费及余额结算周期，防止商家无限期拖延。",
        suggested_clause="自付款之日起7日内符合法定条件的，消费者可无理由申请全额退还预付款本金；合同解除后，双方按实付折扣价/合理单价结算已消费部分，经营者应在7个工作日内原路退还剩余本金。",
        citation="预付式消费司法解释.第十五条",
    ),
    MissingClauseCheck(
        clause_id="prep_missing_transfer_rule",
        category="prepaid",
        title="缺少预付卡/课时余额转让规则",
        importance="medium",
        detect_pattern=r"转让|转卡|变更使用人|转赠",
        reason="写明余额可依法通知转让，能在工作变动或搬家时低成本收回剩余价值。",
        suggested_clause="消费者在有效期内可将尚未消费的预付权益依法转让给第三人，自转让通知到达经营者时生效，经营者应配合办理会员信息变更。",
        citation="预付式消费司法解释.第十一条",
    ),
    MissingClauseCheck(
        clause_id="prep_missing_closure_notice",
        category="prepaid",
        title="缺少停业、搬迁或违约时的提前告知与清退机制",
        importance="high",
        detect_pattern=r"(?:停业|闭店|搬迁|迁址|歇业)[^，。；\n]{0,20}(?:提前|告知|通知|清退|退还|退款)",
        reason="《消费者权益保护法实施条例》第22条及司法解释要求经营者停业或迁移场所须提前告知并保障退费选择权。",
        suggested_clause="经营者如拟停业、歇业或迁移服务场所的，应提前30日通过短信、门店公告等方式显著告知消费者，并保证消费者可自主选择继续履约或解除合同全额退还剩余预付款及利息。",
        citation="预付式消费司法解释.第十三条",
    ),
)

# Backwards-compatible tuple kept for any direct caller importing RULES
RULES = tuple(
    (rule.pattern, rule.issue, rule.question, rule.suggestion)
    for rule in RISK_RULES
    if rule.category == "general"
)


def _active_rules(contract_type: ContractType) -> list[ContractRiskRule]:
    if contract_type == "general":
        return [rule for rule in RISK_RULES if rule.category == "general"]
    return [
        rule
        for rule in RISK_RULES
        if rule.category in ("general", contract_type)
    ]


def _active_missing_checks(contract_type: ContractType) -> list[MissingClauseCheck]:
    if contract_type == "general":
        return [check for check in MISSING_CLAUSE_CHECKS if check.category == "general"]
    return [
        check
        for check in MISSING_CLAUSE_CHECKS
        if check.category == contract_type
    ]


def review_contract(
    sources: list[dict[str, Any]],
    *,
    contract_type: ContractType = "general",
) -> dict[str, Any]:
    # Reuse the same bounded, cleaned source/paragraph boundary as material review.
    review_sources(sources)
    rules = _active_rules(contract_type)
    missing_checks = _active_missing_checks(contract_type)

    result = []
    combined_parts: list[str] = []
    for source in sources:
        paragraphs = [
            line.strip()
            for line in source["text"].splitlines()
            if line.strip()
        ]
        combined_parts.extend(paragraphs)
        findings = []
        for index, text in enumerate(paragraphs, 1):
            for rule in rules:
                if re.search(rule.pattern, text):
                    findings.append(
                        dict(
                            paragraph=index,
                            quote=text,
                            issue=rule.issue,
                            question=rule.question,
                            suggestion=rule.suggestion,
                            rule_id=rule.rule_id,
                            category=rule.category,
                            severity=rule.severity,
                            suggested_replacement=rule.suggested_replacement,
                            citation=rule.citation,
                        )
                    )
        result.append(
            dict(
                source_id=source["source_id"],
                name=source["name"],
                findings=findings,
            )
        )

    combined_text = "\n".join(combined_parts)
    missing_clauses = [
        dict(
            id=check.clause_id,
            title=check.title,
            importance=check.importance,
            reason=check.reason,
            suggested_clause=check.suggested_clause,
            citation=check.citation,
        )
        for check in missing_checks
        if not re.search(check.detect_pattern, combined_text)
    ]

    type_label = CONTRACT_TYPE_LABELS[contract_type]
    return dict(
        notice=(
            f"本地规则审查清单（当前规则包：{type_label}，共校验 {len(rules)} 项高危表述规则与 "
            f"{len(missing_checks)} 项必备条款提示）仅覆盖常见风险表述与缺失项提醒；未命中不代表无风险。"
            "段落来自已确认文字，不是PDF页码；问题、替换建议和缺失提醒不代表条款违法、无效或已完成专业法律审查。"
        ),
        contract_type=contract_type,
        contract_type_label=type_label,
        supported_contract_types=[dict(item) for item in CONTRACT_TYPES],
        rule_count_checked=len(rules),
        missing_clauses=missing_clauses,
        sources=result,
    )
