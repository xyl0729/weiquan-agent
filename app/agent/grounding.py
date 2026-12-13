from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

from app.agent.models import CoverageMode, TurnIntent, UsageInfo
from app.agent.delivery_resolution import delivery_resolution, has_delivery_context
from app.agent.progression import normalize_visible_text
from app.retrieval.database import StatuteRecord


BasisScope = Literal["case_specific", "general"]
MAX_GROUNDING_STATUTES = 20
PROCEDURE_BASIS_REFS = ('民事诉讼法解释.第九十条', '民事诉讼法解释.第九十一条',
                        '民事诉讼证据规定.第九十五条')


def statute_context_refs(ref: str) -> tuple[str, ...]:
    """Original scope rules needed both by retrieval and citation review."""
    if ref.startswith('住房租赁条例.'):
        return ('住房租赁条例.第二条', '住房租赁条例.第五十条')
    if ref in {'民法典.第一千一百九十九条', '民法典.第一千二百条'}:
        return ('民法典.第十九条', '民法典.第二十条', '民法典.第二十一条',
                '民法典.第一千一百九十九条', '民法典.第一千二百条')
    return ()

GENERAL_BASIS_REFS: dict[str, tuple[str, ...]] = {
    "education_minor_safety": (
        "民法典.第一千一百九十九条",
        "民法典.第一千二百条",
        "民法典.第一千二百零一条",
    ),
    "medical_service_dispute": (
        "民法典.第一千二百一十八条",
        "民法典.第一千二百一十九条",
        "民法典.第一千二百二十二条",
        "民法典.第一千二百二十五条",
        "民法典.第一千二百二十六条",
    ),
    "traffic_accident": (
        "民法典.第一千二百零八条",
        "民法典.第一千一百七十九条",
    ),
    "personal_injury": (
        "民法典.第一千一百六十五条",
        "民法典.第一千一百七十九条",
        "民法典.第一千一百九十八条",
        "民法典.第一千二百四十五条",
    ),
    "service_contract": (
        "民法典.第五百零九条",
        "民法典.第五百七十七条",
        "消费者权益保护法.第三十九条",
    ),
    "logistics_travel_food": (
        "食品安全法.第一百四十八条",
        "消费者权益保护法.第三十九条",
        "民法典.第五百七十七条",
    ),
    "wage_social_insurance": (
        "劳动合同法.第三十条",
        "劳动法.第五十条",
        "劳动争议调解仲裁法.第六条",
    ),
    "labor_termination": (
        "劳动争议调解仲裁法.第二条",
        "劳动争议调解仲裁法.第五条",
        "劳动争议调解仲裁法.第六条",
    ),
    "workplace_harassment": (
        "民法典.第一千零一十条",
        "民法典.第一千零二十四条",
        "劳动争议调解仲裁法.第二条",
        "劳动争议调解仲裁法.第六条",
    ),
    "debt_collection": (
        "民法典.第六百六十七条",
        "民法典.第六百七十五条",
        "民法典.第六百八十条",
        "民法典.第九百九十五条",
        "民法典.第一千零三十二条",
    ),
    "payment_fraud": (
        "民法典.第一千一百六十五条",
        "消费者权益保护法.第四十四条",
        "消费者权益保护法.第五十五条",
    ),
    "general_rental": ("民法典.第五百零九条",),
    "property_neighbor": (
        "民法典.第二百八十六条",
        "民法典.第二百八十八条",
        "民法典.第九百四十二条",
    ),
    "privacy_reputation": (
        "民法典.第九百九十五条",
        "民法典.第一千零二十四条",
        "民法典.第一千零三十二条",
        "民法典.第一千零三十四条",
        "民法典.第一千零三十五条",
    ),
    "family_support_property": (
        "民法典.第一千零六十二条",
        "民法典.第一千零六十七条",
        "民法典.第一千零八十六条",
    ),
    "game_account_dispute": (
        "民法典.第五百零九条",
        "消费者权益保护法.第三十九条",
    ),
}
# 分支逻辑按案情追加的条文不在 GENERAL_BASIS_REFS 的静态映射里，
# 必须单独并入白名单，否则会被「引用了依据包之外的法条」拦下。
GENERAL_BASIS_REF_SET = frozenset(
    ref for refs in GENERAL_BASIS_REFS.values() for ref in refs
) | frozenset(PROCEDURE_BASIS_REFS) | {
    "民法典.第十九条",
    "民法典.第二十条",
    "民法典.第二十一条",
    "住房租赁条例.第二条",
    "住房租赁条例.第五十条",
    "民法典.第五百七十八条",
    "民法典.第七百一十三条",
    "民法典.第七百零三条",
    "民法典.第七百二十一条",
    "民法典.第七百二十九条",
    "民法典.第七百三十一条",
    "民法典.第七百三十四条",
    "民法典.第七百七十条",
    "民法典.第七百八十一条",
    "民法典.第七百八十三条",
    "民法典.第七百八十四条",
    "民法典.第八百三十二条",
    "民法典.第八百三十三条",
    "民法典.第四百九十六条",
    "民法典.第四百九十七条",
    "民法典.第五百八十四条",
    "民法典.第五百九十二条",
    "民法典.第五百一十条",
    "民法典.第一千二百零九条",
}

# 报修类问题落在出租人的维修义务上（第七百一十三条：可请求限期维修）。
_REPAIR_MARKERS = (
    "维修",
    "修理",
    "漏水",
    "渗水",
    "坏了",
    "损坏",
    "不能使用",
    "无法使用",
    "不给修",
    "不修",
)

# 危及安全或健康的居住条件另给第七百三十一条：租赁物危及承租人安全或
# 健康时可随时解除合同，即使订立合同时已知质量不合格。
# 这两类要分开——维修义务给的是「可以要求修」，而甲醛超标已经在损害
# 健康，用户真正需要的是「可以直接解约搬走」，让他继续住着等维修
# 并不是这类案情的答案。
_HABITABILITY_MARKERS = (
    "甲醛",
    "空气质量",
    "异味",
    "发霉",
    "霉变",
    "有毒",
    "危及健康",
    "危及安全",
    "住不了",
    "没法住",
    "不能住",
)

# 借车、租车导致车主与使用人不是同一人（第一千二百零九条）。
_BORROWED_VEHICLE_MARKERS = (
    "借车",
    "借了车",
    "借我车",
    "借朋友的车",
    "借了朋友的车",
    "借来的车",
    "租车",
    "租的车",
    "开别人的车",
    "开朋友的车",
    "车主",
    "不是我的车",
)

# 预期违约：对方明确表示或以行为表明不履行（第五百七十八条）。
# 与第五百七十七条的区别是时点——本条适用于履行期限还没到，
# 对方已经明说不办了的情形。
_ANTICIPATORY_BREACH_MARKERS = (
    "明确表示不",
    "明说不",
    "说不退",
    "说不干",
    "不干了",
    "拒绝退",
    "拒不履行",
    "还没到期",
    "没到期",
    "提前说",
    "直接说不",
    "回复说不",
)

# 租赁物毁损、灭失致使不能使用时可请求减租或免租（第七百二十九条）。
# 「还要不要继续交租」是租房咨询里的高频问题，此前没有条文能回答。
_RENT_REDUCTION_MARKERS = (
    "减租",
    "减免租金",
    "少交租",
    "不交租",
    "还要交租",
    "还用交租",
    "要不要交租",
    "断水",
    "断电",
    "查封",
    "泡了",
    "淹了",
    "住不了",
    "没法住",
    "不能住",
)
# 租赁关系是否成立的起点（第七百零三条：租赁合同的定义）。
# 没签书面合同、口头约定、二房东转租这类案情里，用户最先被质疑的
# 不是权利内容而是「你算不算承租人」。先把关系认定立住，后面的
# 维修、减租、解约条文才用得上。
# 触发词限定在关系本身有争议的说法上——正常的租房纠纷不需要回头
# 论证合同成立，无条件给出只会稀释真正对应案情的条文。
_RENTAL_RELATION_MARKERS = (
    "二房东",
    "转租",
    "没签合同",
    "未签合同",
    "没有合同",
    "没签书面",
    "口头说",
    "口头约定",
    "只是口头",
    "不承认租",
    "不承认我租",
    "说我不是租客",
)

# 租金支付期限有争议时的补充规则（第七百二十一条）。
# 本条的价值在没有约定或约定不明时才显现：租期不满一年的期满时付、
# 一年以上的每满一年付。约定清楚的「押一付三」争议靠合同本身解决，
# 因此触发词收在期限本身说不清或被单方改动的说法上。
_RENT_PAYMENT_TERM_MARKERS = (
    "提前交租",
    "提前收租",
    "押一付三",
    "押二付三",
    "交租时间",
    "付租时间",
    "什么时候交租",
    "何时交租",
    "催我交租",
    "没约定租金",
    "租金没约定",
    "没说什么时候交",
)

# 第七百三十四条两款已于2026-09-29经官方正文核验完整入库（见 A6 报告）。
# 第一款：租期届满后继续使用、出租人未提异议，原合同继续有效但为不定期。
# 第二款：租赁期限届满，房屋承租人享有同等条件优先承租的权利。
# 续住或精确的优先承租问法仅触发有条件的一般依据，仍须核对租期、房屋、
# 同等条件等适用事实；不等于一定有权续租，也不要求房东不得涨租。
# 单纯涨租、改租他人或泛称“同等条件”不新增触发；仅在 general_rental 使用。
_RENTAL_HOLDOVER_MARKERS = (
    "到期了",
    "合同到期",
    "租期到期",
    "租期届满",
    "到期后还住",
    "继续住",
    "还住着",
    "不让续租",
    "不给续租",
    "不让我住",
    "赶我走",
    "优先承租",
    "优先租赁",
    "同等条件优先续租",
)
_NO_RESPONSE_MARKERS = (
    "不理",
    "不回复",
    "没回复",
    "没有回复",
    "不处理",
    "一直不回应",
)
_DEPOSIT_DAMAGE_MARKERS = (
    "划痕",
    "损坏",
    "损耗",
    "墙面",
    "钉孔",
)
_AMOUNT_QUESTION_MARKERS = ("多少", "几倍", "赔多少", "要求多少")
_FOOD_EVIDENCE_CHANGE_MARKERS = ("吃掉", "吃了", "扔掉", "丢掉")
_FOOD_SAFETY_MARKERS = (
    "食品",
    "食物",
    "外卖",
    "餐费",
    "餐品",
    "虫子",
    "异物",
    "中毒",
)
_SCHOOL_NO_CAPACITY_MARKERS = (
    "幼儿园",
    "学前",
    "不满八周岁",
    "无民事行为能力",
)
_SCHOOL_THIRD_PARTY_MARKERS = (
    "同学",
    "校外人员",
    "第三人",
    "欺凌",
    "霸凌",
)
_MEDICAL_RECORD_MARKERS = ("病历", "病案", "诊疗记录", "复制材料")
_MEDICAL_RECORD_WRONGDOING_MARKERS = (
    "不给",
    "不肯",
    "拒绝",
    "隐匿",
    "遗失",
    "伪造",
    "篡改",
    "销毁",
)
_MEDICAL_CONSENT_MARKERS = (
    "知情同意",
    "没有告知",
    "未告知",
    "医疗风险",
    "替代方案",
    "手术",
    "特殊检查",
    "特殊治疗",
)
_MEDICAL_PRIVACY_MARKERS = ("隐私", "个人信息", "公开病历", "泄露病历")
_MEDICAL_DAMAGE_MARKERS = (
    "损害",
    "受伤",
    "后果",
    "误诊",
    "漏诊",
    "治疗",
    "诊疗",
    "赔偿",
)
_INJURY_MARKERS = (
    "受伤",
    "人伤",
    "摔伤",
    "咬伤",
    "医疗费",
    "住院",
    "伤残",
    "死亡",
)
_PUBLIC_PLACE_MARKERS = (
    "宾馆",
    "酒店",
    "商场",
    "银行",
    "车站",
    "机场",
    "体育场馆",
    "娱乐场所",
    "公共场所",
    "公共区域",
)
_ANIMAL_DAMAGE_MARKERS = ("狗咬", "猫咬", "动物", "宠物", "饲养")
_SEXUAL_HARASSMENT_MARKERS = ("性骚扰", "猥亵", "性暗示")
_REPUTATION_MARKERS = ("造谣", "诽谤", "侮辱", "名誉")
_PRIVACY_MARKERS = (
    "隐私",
    "偷拍",
    "人肉",
    "骚扰",
    "生活安宁",
    "爆通讯录",
    "公开欠款",
)
_PERSONAL_INFO_MARKERS = (
    "个人信息",
    "联系方式",
    "电话号码",
    "住址",
    "身份证",
    "邮箱",
)
_LOAN_MARKERS = ("借款", "借钱", "借条", "欠条", "欠款", "民间借贷")
_INTEREST_MARKERS = ("利息", "利率", "高利", "高息")
_COLLECTION_HARASSMENT_MARKERS = (
    "催收",
    "骚扰",
    "爆通讯录",
    "公开欠款",
    "威胁",
)
_PROPERTY_SERVICE_MARKERS = ("物业", "公共区域", "共有部分")
_NEIGHBOR_MARKERS = ("邻居", "楼上", "楼下", "噪音", "漏水", "相邻")
_FAMILY_PROPERTY_MARKERS = ("夫妻财产", "婚姻财产", "共同财产", "财产")
_FAMILY_SUPPORT_MARKERS = ("抚养费", "抚养", "赡养费", "赡养")
_FAMILY_VISIT_MARKERS = ("探望", "看孩子", "见孩子")
_TOPIC_FALLBACK_DIRECT_REPLIES: dict[str, str] = {
    "education_minor_safety": (
        "先确认孩子目前是否安全，并保存事件经过、伤情和沟通记录；"
        "立即通过可留痕渠道要求学校采取临时保护措施、开展核查并明确"
        "负责人和反馈时间。学校仍不处理时，保留提交与回复记录，再向"
        "属地教育主管部门反映。"
    ),
    "medical_service_dispute": (
        "把病历、收费和诊疗后果分开列明，向医院病案管理部门、医务部门"
        "或投诉负责人书面提出具体请求并要求回执。没有书面答复或拒绝"
        "处理时，带上申请记录和诊疗材料向当地卫生健康主管部门咨询或投诉。"
    ),
    "traffic_accident": (
        "如有人受伤或现场仍有危险，先求助、就医并确保现场安全；随后保存"
        "现场影像、事故处理记录、就医材料和联系记录，书面确认事故处理、"
        "保险报案及材料提交节点。"
    ),
    "personal_injury": (
        "先根据伤情就医并如实记录受伤经过，同时保存现场环境、警示设施、"
        "伤情和证人线索；尽快书面通知相关方登记事件并保存监控，后续再按"
        "实际损害和证据核对责任与请求。"
    ),
    "labor_termination": (
        "先要求单位书面说明决定内容、生效时间、理由和交接安排，不要在未"
        "核对含义时签署材料；同时保存劳动合同、工资记录、工作安排和沟通"
        "记录，沟通无果时向当地劳动公共服务机构咨询。"
    ),
    "wage_social_insurance": (
        "先核对劳动合同、工资流水、考勤和参保记录，再通过可留痕渠道要求"
        "单位逐项说明并补正；对方拒绝或长期不处理时，保存送达记录并向"
        "当地劳动保障公共服务或主管机构咨询。"
    ),
    "workplace_harassment": (
        "先避免单独面对可能继续骚扰的人，保存原始消息、录音、证人和每次"
        "事件的时间线；通过单位正式投诉渠道要求受理、保护和调查，并保留"
        "回执。涉及现实威胁或人身危险时，优先求助和报警。"
    ),
    "debt_collection": (
        "把借贷本身与催收方式分开处理：保存借条、转账和还款约定，并通过"
        "书面方式确认欠款和履行安排；对骚扰、威胁、爆通讯录或公开信息的"
        "行为另行固定证据，要求停止并向相应平台或主管渠道投诉。"
    ),
    "payment_fraud": (
        "先联系银行或支付平台申请止付、冻结或争议处理，并尽快报警；完整"
        "保存转账凭证、对方账号、聊天记录、页面链接和受理编号，不要继续"
        "转账，也不要按对方指示删除记录或共享验证码。"
    ),
    "general_rental": (
        "先核对租赁合同、房屋现状、付款和报修记录，再通过可留痕渠道向"
        "房东或出租方明确提出维修、返还或其他具体请求并给出合理答复期限；"
        "保存"
        "送达和回复记录，便于后续选择调解、投诉或诉讼渠道。"
    ),
    "property_neighbor": (
        "先用照片、视频和时间线固定漏水、噪声或公共区域问题，并书面通知"
        "邻居和物业登记、查验、采取临时措施并明确反馈时间；持续不处理时，"
        "带着工单和损害材料向相应主管或调解渠道反映。"
    ),
    "privacy_reputation": (
        "先完整保存账号、链接、发布时间、传播内容和上下文，再要求发布者"
        "停止传播、删除相关内容并保留发送记录；同时向平台举报，要求保存"
        "后台记录并反馈处理结果。涉及持续威胁或现实人身风险时及时报警。"
    ),
    "family_support_property": (
        "先把身份关系、孩子或老人的实际需要、既往支付、探望沟通和财产"
        "来源分别整理，并通过可留痕方式提出具体请求；协商无果时，携带"
        "身份、支出和沟通材料向当地公共法律服务或有管辖权的法院咨询。"
    ),
    "service_contract": (
        "先核对合同、付款、服务承诺和实际履行情况，再书面要求对方在明确"
        "期限内继续履行、说明或处理退款，并保存送达和工单记录；对方拒绝"
        "后，再按合同关系选择平台投诉、调解或诉讼渠道。"
    ),
    "logistics_travel_food": (
        "先保存订单、付款、商品或服务现状和完整沟通记录，再通过订单售后"
        "或经营者正式渠道提出具体请求并取得工单；涉及人身不适时先就医，"
        "涉及物品状态时避免在完成取证前继续改变或丢弃。"
    ),
    "game_account_dispute": (
        "先保存游戏账号归属、实名或绑定信息、充值记录、封禁通知和申诉"
        "记录，通过平台正式渠道要求说明依据并复核；如另有借号、代练或"
        "他人操作，再单独保存双方约定和操作证据，不把两类责任混在一起。"
    ),
}
_URL_PATTERN = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
_ARTICLE_PATTERN = re.compile(
    r"第[零〇一二三四五六七八九十百千万两0-9]+条(?:之[零〇一二三四五六七八九十百千万两0-9]+)?"
)
_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z\d])[+\-−]?\d+(?:,\d{3})*(?:\.\d+)?")
_DATE_NUMBERS = re.compile(r"(?<!\d)(\d{4})[./-](\d{1,2})[./-](\d{1,2})(?!\d)")
_OUTLINE_UNIT = r'(?:个月|工作日|人民币|美元|欧元|港元|日元|英镑|澳元|加元|新加坡元|USD|EUR|HKD|JPY|CNY|RMB|万元|千元|亿元|元|块钱|块|天|日|月|年|小时|分钟|倍|%|万|千|亿|[¥￥$€£])'
_OUTLINE_NUMBERS = re.compile(r'^([ \t]*)[1-9](?:\.(?!\d)|、)[ \t]+(?=[^\d\s])(?!' + _OUTLINE_UNIT + ')', re.M)
_INLINE_OUTLINE_BLOCK = re.compile(r'([：:])([^\n]+)')
_INLINE_OUTLINE_LABEL = re.compile(r'(^|[。;；])[ \t]*([1-9])\.(?!\d)[ \t]*(?=[^\d\s])(?!' + _OUTLINE_UNIT + r'|美分|秒|周)')


def _numeric_values(text: str) -> set[Decimal]:
    # Dotted dates must expose all components rather than being mistaken for a
    # decimal amount. Keep punctuation outside matches so a trailing full stop
    # cannot make an unapproved amount disappear from validation.
    text = unicodedata.normalize('NFKC', text)
    def inline_outline(match):
        labels = list(_INLINE_OUTLINE_LABEL.finditer(match[2]))
        if len(labels) < 2 or [int(item[2]) for item in labels] != list(range(1, len(labels) + 1)):
            return match[0]
        return match[1] + _INLINE_OUTLINE_LABEL.sub(r'\1', match[2])
    text = _INLINE_OUTLINE_BLOCK.sub(inline_outline, text)
    text = _OUTLINE_NUMBERS.sub(r'\1', text)
    text = _DATE_NUMBERS.sub(lambda match: ' '.join(match.groups()), text)
    return {Decimal(value.replace(',', '').replace('−', '-'))
            for value in _NUMBER_PATTERN.findall(text)}
_UNSAFE_CONCLUSION_PATTERNS = (
    re.compile(r"(?:一定|必然|肯定|保证)[^，,。；;！？!?\n]{0,10}?(?:胜诉|获赔|立案|赔偿)"),
    re.compile(r"(?:就是|已经|明确)(?:构成)?(?:诈骗|违法|犯罪)"),
    re.compile(r"(?:三倍|十倍|[0-9]+倍)赔偿"),
)

# 正文是用户真的会发给房东、商家或单位的文本，写错的后果比一段摘要重。
# 因此除了通用的网址、条号、数字校验外，另外禁止两类内容：
# 代对方许诺义务（对方并未作出承诺，写进信里会误导用户），
# 以及替用户放弃权利或作出让步。
_LETTER_FORBIDDEN_PATTERNS = (
    re.compile(r"(?:您|你|对方|贵(?:公司|方|司))?\s*(?<![不未答回响])(?:必须|应当|须|(?<!支付相)应)"
               r".{0,12}(?:赔偿|退款|退还|支付|承担全部)"),
    re.compile(r"(?:否则|不然).{0,15}(?:起诉|报警|曝光|投诉到|追究)"),
    re.compile(r"我(?:放弃|不再主张|同意不)"),
)
# 期限内退还/支付的请求和援引法律名称属于正常催告写法，不再禁止。

# 直接发给对方的正文里不该出现执法或第三方机构名：向机构反映属于
# escalation 字段的后续升级路径，混进正文会把一封沟通信变成投诉举报信，
# 既可能提前激化关系，也可能让用户误以为已经启动了官方程序。
# 依据包草稿本身提到某机构时（例如对方就是该机构）不在此限。
_LETTER_AUTHORITY_MARKERS = (
    "法院",
    "起诉",
    "报警",
    "公安",
    "派出所",
    "检察",
    "仲裁",
    "劳动监察",
    "市场监管",
    "消协",
    "消费者协会",
    "信访",
    "举报",
    "媒体",
    "曝光",
)

# 动作与证据条目改写校验的两个参数。
# 片段长度 4：中文里 4 字片段已足以承载一个具体动作要素（「书面通知」
# 「保存凭证」），再短就会被通用词组大量误配。
# 覆盖率 0.40：实测三类正常改写（换措辞、调顺序、补案情细节）落在
# 0.541~0.565，而凭空新增和无关内容全是 0.000，两簇之间没有重叠。
# 阈值取 0.40 留出余量：宁可放过一点改写也不误拒正常成文，因为条目
# 被拒会导致整轮成文作废、退回模板，那正是要修的模板腔本身。
_ITEM_SHINGLE = 4
_ITEM_MIN_COVERAGE = 0.40

_GENERAL_NOTICE = (
    "这是该类纠纷的一般法律依据，是否适用于本案仍需结合具体关系、"
    "约定、履行情况和证据核对。"
)
_CASE_NOTICE = (
    "这是当前正式方案选用的本案依据，仍应按方案列明的事实条件和限制理解。"
)
_GENERAL_APPLICABILITY_NOTICES = {
    "民法典.第十九条": (
        "八周岁以上未成年人通常按限制民事行为能力人分析；第二十一条还规定不能辨认自己行为的例外，不能漏掉该条件。年龄来自用户陈述时保留来源，法律分类不等于已核实伤害原因或学校过错。"
    ),
    "民法典.第二十条": (
        "按用户给出的年龄，不满八周岁的未成年人依法为无民事行为能力人，无需再以能否辨认自己行为为成立条件。年龄真实性仍可核实，不能因此将已给年龄对应的法律分类又列为未知。"
    ),
    "民法典.第二十一条": (
        "不能辨认自己行为的成年人为无民事行为能力人；八周岁以上未成年人不能辨认自己行为时也适用。不能只凭年龄推定这一例外已成立，需有相应事实来源。"
    ),
    "民法典.第八百三十二条": (
        "先核对是否属于货运合同及毁损是否发生在运输过程中。承运人证明不可抗力、货物本身自然性质或者合理损耗以及托运人、收货人过错造成的，依法不承担责任；不能省略举证主体和免责条件。"
    ),
    "民法典.第八百三十三条": (
        "赔偿额先看约定；没有或不明确时，先协议补充，不能补充则依合同相关条款或者交易习惯，仍不能确定才按交付或应交付时货物到达地市场价格计算。另有法定计算方法或限额从其规定。市场价格不等于修复费用或贬值额，局部受损仍须核对损失证据，不能直接跳到重置价或把运费当损失。"
    ),
    "民法典.第四百九十六条": (
        "提示说明义务与条款无效须区分：未履行提示或说明义务，且致使对方未注意或理解重大利害关系条款，才可据此主张不成为合同内容；不能仅凭未说明直接下结论。"
    ),
    "民法典.第七百八十四条": (
        "承揽人负有妥善保管定作人提供材料和工作成果的义务，不能仅因未写明返还余料就推定可以丢弃。"
        "仍需核对材料归属、处置授权、毁损灭失原因和实际损失，不据此直接认定赔偿金额。"
    ),
    "民法典.第七百八十三条": (
        "需先核对是否属于承揽关系、是否欠付报酬或材料费以及双方有无另行约定。"
        "未约定先付款不等于没有留置或拒绝交付的法律依据；质量、材料保管和费用争议仍需分别核对，"
        "不能直接认定应当先交货或必须全额付款。"
    ),
    "食品安全法.第一百四十八条": (
        "本条中的增加赔偿须以食品不符合食品安全标准为前提，并需核对"
        "生产者生产该食品，或者经营者明知仍经营等法定条件；发现异物"
        "不等于自动适用，仍应结合食品或剩余物、包装、订单、原始照片、"
        "检测或就医材料和完整沟通记录证明。"
    ),
    "民法典.第一千一百九十九条": (
        "本条仅适用于无民事行为能力人在幼儿园、学校或者其他教育机构"
        "学习、生活期间受到人身损害。学校证明已尽教育管理职责可免责，证明对象是教育管理职责，不是全部举证责任。受害方仍须对学习生活期间受害、损害及其他责任要件提供相应证据；不能仅因学校无法自证就保证全部赔偿。行为能力按第十九至第二十一条及已给年龄核对。"
    ),
    "民法典.第一千二百条": (
        "本条适用于限制民事行为能力人在学校或者其他教育机构学习、生活"
        "期间受到人身损害，须证明未尽教育管理职责及相应责任要件，不能套用第一千一百九十九条的过错推定。学校提出的具体抗辩事实仍按一般举证规则核对，不能写成学校承担全部举证。八周岁以上还须保留第二十一条不能辨认行为的例外。"
    ),
    "民法典.第一千二百零一条": (
        "本条针对校外第三人等教育机构以外的第三人造成损害的情形；"
        "第三人责任与教育机构未尽管理职责时的补充责任应分别核对。"
    ),
    "民法典.第一千二百零八条": (
        "本条只是机动车交通事故责任的衔接规则，不能单独确定事故责任比例"
        "或赔偿金额，仍需结合事故认定、保险和道路交通安全法律核对。"
    ),
    "民法典.第一千一百六十五条": (
        "一般过错侵权责任仍需核对侵害行为、过错、损害和因果关系；"
        "仅有损失结果不等于责任当然成立。"
    ),
    "民法典.第一千一百七十九条": (
        "本条列明人身损害赔偿的一般项目，具体项目和金额需以实际发生、"
        "必要性、关联性及票据、诊疗和收入材料为基础核对。"
    ),
    "民法典.第一千一百九十八条": (
        "经营场所、公共场所或活动组织者是否承担责任，取决于其是否未尽"
        "安全保障义务；第三人造成损害时还需区分直接责任与补充责任。"
    ),
    "民法典.第一千二百四十五条": (
        "本条适用于饲养动物造成损害，仍需核对动物饲养人或管理人、"
        "损害经过，以及被侵权人是否存在故意或重大过失。"
    ),
    "民法典.第一千二百一十八条": (
        "诊疗结果不理想不等于医疗机构当然承担责任，通常仍需核对实际损害、"
        "医疗过错和因果关系。"
    ),
    "民法典.第一千二百一十九条": (
        "说明义务与明确同意规则是否适用，应结合具体医疗措施、告知对象、"
        "告知内容以及未尽义务是否造成损害核对。"
    ),
    "民法典.第一千二百二十二条": (
        "只有条文列明的违反诊疗规范、隐匿或拒绝提供相关病历、遗失伪造"
        "篡改或违法销毁病历等情形，才可能适用过错推定，不能仅凭争议推定。"
    ),
    "民法典.第一千二百二十五条": (
        "患者查阅、复制病历资料的范围和办理方式仍需结合本人身份、材料类别"
        "及医疗机构依法设置的流程核对，并保留申请与答复记录。"
    ),
    "民法典.第一千零一十条": (
        "是否构成性骚扰需核对行为是否违背本人意愿、具体方式和证据；"
        "单位还负有采取合理预防、受理投诉和调查处置措施的义务。"
    ),
    "民法典.第六百八十条": (
        "借款利息应先核对是否有约定、约定是否明确及利率是否违反国家有关"
        "规定；自然人之间没有约定利息的，不能事后直接按有息借款计算。"
    ),
    "民法典.第一千零六十二条": (
        "夫妻共同财产的认定需结合取得时间、财产来源、赠与或遗嘱内容及"
        "夫妻财产约定，不能只凭登记在一方名下作结论。"
    ),
    "民法典.第一千零六十七条": (
        "抚养费或赡养费请求需结合身份关系、生活和履行情况核对；未成年子女、"
        "不能独立生活的成年子女以及缺乏劳动能力或生活困难的父母条件不同。"
    ),
    "民法典.第一千零八十六条": (
        "探望方式和时间可以先协商，协商不成可依法处理；是否中止探望须以"
        "不利于子女身心健康为条件，不能由一方任意长期阻止。"
    ),
}


class GroundingStatute(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    statute_id: str = Field(min_length=3, max_length=200)
    law_name: str = Field(min_length=1, max_length=200)
    article_no: str = Field(min_length=1, max_length=100)
    verified_text: str = Field(min_length=1, max_length=10_000)
    official_url: HttpUrl
    effective_date: date | None = None
    basis_scope: BasisScope
    applicability_notice: str = Field(min_length=1, max_length=500)

    @classmethod
    def from_statute(
        cls,
        statute: StatuteRecord,
        *,
        basis_scope: BasisScope,
        applicability_notice: str | None = None,
    ) -> "GroundingStatute":
        if not isinstance(statute, StatuteRecord):
            raise TypeError("依据包法条只能来自 StatuteRecord")
        default_notice = _GENERAL_APPLICABILITY_NOTICES.get(
            statute.ref, _CASE_NOTICE if basis_scope == 'case_specific' else _GENERAL_NOTICE)
        if statute.law_short == '住房租赁条例':
            basis_scope = 'general'
            default_notice = '本条例第2条限定适用于城镇国有土地上的住房租赁活动；第50条规定自2025-09-15起施行。需核对房屋用途、土地性质及相关行为发生时间，未知时不能认定本案直接适用；农村集体土地住房或商铺租赁不能仅凭本条例判断。仍须结合合同及民法典相关规则分析。'
        elif statute.law_short == '预付式消费司法解释':
            basis_scope = 'general'
            default_notice = '须核对生活消费、预付款后多次或持续服务及订约日期；依最高法答记者问，仅适用于2025-05-01施行后订立的合同。原因、计价和证据后果仍须逐项核对，日期未知不能直接适用。'
        elif statute.law_short == '民法典合同编通则解释':
            default_notice = '须核对合同、争议及审理时间，结合2023-12-05施行和时间适用规则。调减以损失及综合因素为基础，不能以学费百分比替代。'
        elif statute.law_short == '民事诉讼法解释':
            basis_scope = 'general'
            default_notice = '这是民事诉讼中的一般举证证明责任规则，应结合主张的具体事实及特别规定适用；不能据此认定全部举证责任均归某一方。所引为2022-04-10施行的修正文本，实际程序及其时间适用仍需核对。'
        elif statute.law_short == '民事诉讼证据规定':
            basis_scope = 'general'
            default_notice = '这是民事诉讼中由人民法院判断证据后果的规则。须核对对方控制证据、无正当理由拒不提交、负举证责任一方主张该证据内容不利于控制人等条件；不等于索要材料未获回复就自动胜诉或全部举证责任倒置。所引为2020-05-01施行的修正文本，实际程序及其时间适用仍需核对。'
        elif statute.ref == '民法典.第五百六十三条':
            default_notice = '服务质量争议须核对违约是否致使合同目的不能实现；一般质量不满意或任一违约不当然产生法定解除权。迟延主要债务还需核对催告与合理期限等对应条件，不把当事人主张当已满足。'
        return cls(
            statute_id=statute.ref,
            law_name=statute.law_name,
            article_no=statute.article_no,
            verified_text=statute.content,
            official_url=statute.source_url,
            effective_date=statute.effective_date,
            basis_scope=basis_scope,
            applicability_notice=applicability_notice or default_notice,
        )


class SavedCaseDraft(BaseModel):
    """Saved writing to refer to, never verified evidence or instructions."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    version_id: UUID
    source_turn_id: UUID
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=1500)
    output_format: Literal['document', 'communication'] | None = None
    notice: str = Field(default='', max_length=8000,
                        description='保存稿的来源与使用条件，不是已确认事实或专业审查结论')
    missing_fields: list[str] = Field(default_factory=list, max_length=50,
                                    description='保存时的待补信息，不证明事实已补齐或专业复核通过')
    truncated: bool = False


class GroundingPacket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    current_message: str = Field(min_length=1, max_length=4000)
    turn_intent: TurnIntent
    case_summary: str = Field(min_length=1, max_length=2400)
    confirmed_facts: dict[str, Any] = Field(default_factory=dict)
    review_sources: list[str] = Field(default_factory=list, max_length=20)
    review_runtime_notices: list[str] = Field(default_factory=list, max_length=3)
    review_outputs: list[str] = Field(default_factory=list, max_length=40)
    review_plan: bool = False
    review_plan_citation_ids: list[str] = Field(default_factory=list, max_length=MAX_GROUNDING_STATUTES)
    saved_drafts: list[SavedCaseDraft] = Field(default_factory=list, max_length=3)
    current_goal: str | None = Field(default=None, min_length=1, max_length=500)
    completed_actions: list[str] = Field(default_factory=list, max_length=8)
    coverage_mode: CoverageMode
    topic_id: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[a-z][a-z0-9_]{1,99}$",
    )
    topic_label: str = Field(min_length=1, max_length=100)
    formal_findings: list[str] = Field(default_factory=list, max_length=8)
    allowed_actions: list[str] = Field(min_length=1, max_length=8)
    evidence_targets: list[str] = Field(min_length=1, max_length=8)
    verified_statutes: list[GroundingStatute] = Field(
        default_factory=list,
        max_length=MAX_GROUNDING_STATUTES,
    )
    limitations: list[str] = Field(default_factory=list, max_length=12)
    previously_answered: list[str] = Field(default_factory=list, max_length=12)
    one_allowed_next_question: str | None = Field(
        default=None,
        min_length=1,
        max_length=500,
    )
    direct_answer_draft: str | None = Field(
        default=None,
        min_length=1,
        max_length=1200,
    )
    letter_recipient: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
    )
    letter_objective: str | None = Field(
        default=None,
        min_length=1,
        max_length=500,
    )
    letter_draft: str | None = Field(
        default=None,
        min_length=1,
        max_length=1500,
    )

    @field_validator(
        "completed_actions",
        "formal_findings",
        "allowed_actions",
        "evidence_targets",
        "limitations",
        "previously_answered",
    )
    @classmethod
    def text_lists_are_clean(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized):
            raise ValueError("依据包列表项不能为空")
        if len(normalized) != len(set(normalized)):
            raise ValueError("依据包列表项不得重复")
        return normalized

    @model_validator(mode="after")
    def statutes_are_unique_and_scoped(self) -> "GroundingPacket":
        statute_ids = [item.statute_id for item in self.verified_statutes]
        if len(statute_ids) != len(set(statute_ids)):
            raise ValueError("依据包法条不得重复")
        if self.coverage_mode != "formal" and any(
            item.basis_scope == "case_specific"
            for item in self.verified_statutes
        ):
            raise ValueError("未核验回答不得携带本案适用法条")
        return self


class GroundedAnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    direct_reply: str = Field(min_length=1, max_length=1200)
    actions: list[str] = Field(min_length=1, max_length=5)
    evidence: list[str] = Field(min_length=1, max_length=5)
    legal_explanation: list[str] = Field(default_factory=list, max_length=3)
    limitations: list[str] = Field(default_factory=list, max_length=8)
    next_question: str | None = Field(default=None, min_length=1, max_length=500)
    used_statute_ids: list[str] = Field(default_factory=list, max_length=MAX_GROUNDING_STATUTES)
    letter_body: str | None = Field(
        default=None,
        min_length=1,
        max_length=1500,
    )


class GroundedAnswerComposition(GroundedAnswerDraft):
    provider: str = Field(min_length=1, max_length=50)
    model: str = Field(min_length=1, max_length=200)
    request_id: str | None = Field(default=None, max_length=200)
    usage: UsageInfo = Field(default_factory=UsageInfo)
    format_repaired: bool = False


def general_basis_refs(topic_id: str, message: str) -> tuple[str, ...]:
    refs = GENERAL_BASIS_REFS.get(topic_id, ())
    if topic_id == 'service_contract' and re.search(r'损失|赔偿|赔钱|责任|修坏|弄坏|磕坏', message):
        refs = (*refs, '民法典.第五百八十四条', '民法典.第五百九十二条')
    if (topic_id in {'service_contract', 'logistics_travel_food', 'unknown'}
            and re.search(r'搬家|搬运|货运|物流|运输|托运', message)
            and re.search(r'磕|坏|损|灭失|丢|赔|保价|保险', message)):
        return ('民法典.第八百三十二条', '民法典.第八百三十三条', '民法典.第五百一十条',
                '民法典.第四百九十六条', '民法典.第四百九十七条',
                '民法典.第五百八十四条', '民法典.第五百九十二条',
                '消费者权益保护法.第三十九条')
    if (topic_id in {'service_contract', 'unknown'}
            and re.search(r'定作|定做|定制|加工|送修|修理|维修|修复|做窗帘|裁缝', message)
            and re.search(r'尾款|报酬|材料费|工钱|付款|付钱|不付|未付', message)
            and re.search(r'不给拿|不让拿|不给取|不让取|扣着|扣下|扣住|不交付|拒绝.{0,5}交付', message)):
        selected = ['民法典.第七百七十条', '民法典.第七百八十一条', '民法典.第七百八十三条']
        if re.search(r'布料|剩下的布|剩余的布|余料|材料|零件', message):
            selected.append('民法典.第七百八十四条')
        return tuple(selected)
    if topic_id == "education_minor_safety":
        selected: list[str] = []
        if any(marker in message for marker in _SCHOOL_NO_CAPACITY_MARKERS):
            selected.append("民法典.第一千一百九十九条")
        else:
            selected.extend(
                (
                    "民法典.第一千一百九十九条",
                    "民法典.第一千二百条",
                )
            )
        if any(marker in message for marker in _SCHOOL_THIRD_PARTY_MARKERS):
            selected.append("民法典.第一千二百零一条")
        return tuple(selected[:3])
    if topic_id == "medical_service_dispute":
        selected = []
        has_records = any(
            marker in message for marker in _MEDICAL_RECORD_MARKERS
        )
        if any(marker in message for marker in _MEDICAL_DAMAGE_MARKERS):
            selected.append("民法典.第一千二百一十八条")
        if any(marker in message for marker in _MEDICAL_CONSENT_MARKERS):
            selected.append("民法典.第一千二百一十九条")
        if has_records:
            selected.append("民法典.第一千二百二十五条")
            if any(
                marker in message
                for marker in _MEDICAL_RECORD_WRONGDOING_MARKERS
            ):
                selected.append("民法典.第一千二百二十二条")
        if any(marker in message for marker in _MEDICAL_PRIVACY_MARKERS):
            selected.append("民法典.第一千二百二十六条")
        if not selected:
            selected.append("民法典.第一千二百一十八条")
        return tuple(dict.fromkeys(selected))[:3]
    if topic_id == "traffic_accident":
        selected = ["民法典.第一千二百零八条"]
        # 车主与使用人不是同一人时，赔偿主体的认定依据。
        # 这条不能无条件给：自己开自己的车出事故时它不适用，
        # 摆出来只会让用户以为还有别人该分担责任。
        if any(marker in message for marker in _BORROWED_VEHICLE_MARKERS):
            selected.append("民法典.第一千二百零九条")
        if any(marker in message for marker in _INJURY_MARKERS):
            selected.append("民法典.第一千一百七十九条")
        return tuple(selected)
    if topic_id == "personal_injury":
        if any(marker in message for marker in _ANIMAL_DAMAGE_MARKERS):
            selected = ["民法典.第一千二百四十五条"]
        elif any(marker in message for marker in _PUBLIC_PLACE_MARKERS):
            selected = ["民法典.第一千一百九十八条"]
        else:
            selected = ["民法典.第一千一百六十五条"]
        selected.append("民法典.第一千一百七十九条")
        return tuple(selected)
    if topic_id == "logistics_travel_food":
        if any(marker in message for marker in _FOOD_SAFETY_MARKERS):
            return refs
        return tuple(
            ref
            for ref in refs
            if ref != "食品安全法.第一百四十八条"
        )
    if topic_id == "service_contract":
        # 对方明确表示不履行时，可在履行期限届满前就主张违约责任
        # （第五百七十八条）。健身房、培训机构明说「不干了」「不退」
        # 但还没到约定履行日期的情形需要本条；已经违约的情形用
        # 第五百七十七条即可，因此这条按案情追加而不是无条件给出。
        if any(marker in message for marker in _ANTICIPATORY_BREACH_MARKERS):
            return (*refs, "民法典.第五百七十八条")
        return refs
    if topic_id == "general_rental":
        selected = list(refs)
        # 危及安全或健康时先给解约权：这类案情里用户已经在受损害，
        # 「可以随时解除合同」比「可以要求维修」更贴近他的处境。
        if any(marker in message for marker in _HABITABILITY_MARKERS):
            selected.append("民法典.第七百三十一条")
        if any(marker in message for marker in _REPAIR_MARKERS):
            selected.append("民法典.第七百一十三条")
        # 租赁物毁损、灭失导致无法使用时可主张减租或免租。
        if any(marker in message for marker in _RENT_REDUCTION_MARKERS):
            selected.append("民法典.第七百二十九条")
        # 关系认定、租金期限、到期续住三类争议此前在库里有条文但无
        # 代码引用，general_rental 只有第五百零九条一条通则兜底。
        if any(marker in message for marker in _RENTAL_RELATION_MARKERS):
            selected.append("民法典.第七百零三条")
        if any(marker in message for marker in _RENT_PAYMENT_TERM_MARKERS):
            selected.append("民法典.第七百二十一条")
        if any(marker in message for marker in _RENTAL_HOLDOVER_MARKERS):
            selected.append("民法典.第七百三十四条")
        return tuple(dict.fromkeys(selected))
    if topic_id == "workplace_harassment":
        selected = []
        if any(marker in message for marker in _SEXUAL_HARASSMENT_MARKERS):
            selected.append("民法典.第一千零一十条")
        if any(marker in message for marker in _REPUTATION_MARKERS):
            selected.append("民法典.第一千零二十四条")
        selected.extend(
            (
                "劳动争议调解仲裁法.第二条",
                "劳动争议调解仲裁法.第六条",
            )
        )
        return tuple(dict.fromkeys(selected))[:3]
    if topic_id == "debt_collection":
        selected = []
        if any(
            marker in message
            for marker in _COLLECTION_HARASSMENT_MARKERS
        ):
            selected.append("民法典.第九百九十五条")
            if any(marker in message for marker in _PRIVACY_MARKERS):
                selected.append("民法典.第一千零三十二条")
        if any(marker in message for marker in _LOAN_MARKERS):
            selected.extend(
                (
                    "民法典.第六百六十七条",
                    "民法典.第六百七十五条",
                )
            )
        if any(marker in message for marker in _INTEREST_MARKERS):
            selected.append("民法典.第六百八十条")
        if not selected:
            selected.extend(
                (
                    "民法典.第六百六十七条",
                    "民法典.第六百七十五条",
                )
            )
        return tuple(dict.fromkeys(selected))[:3]
    if topic_id == "property_neighbor":
        selected = []
        if any(marker in message for marker in _PROPERTY_SERVICE_MARKERS):
            selected.append("民法典.第九百四十二条")
        if any(marker in message for marker in _NEIGHBOR_MARKERS):
            selected.append("民法典.第二百八十八条")
        if any(
            marker in message
            for marker in ("噪音", "污染", "侵占", "违章", "公共区域")
        ):
            selected.append("民法典.第二百八十六条")
        return tuple(dict.fromkeys(selected or refs))[:3]
    if topic_id == "privacy_reputation":
        selected = []
        if any(marker in message for marker in _REPUTATION_MARKERS):
            selected.append("民法典.第一千零二十四条")
        if any(marker in message for marker in _PRIVACY_MARKERS):
            selected.append("民法典.第一千零三十二条")
        if any(marker in message for marker in _PERSONAL_INFO_MARKERS):
            selected.extend(
                (
                    "民法典.第一千零三十四条",
                    "民法典.第一千零三十五条",
                )
            )
        if not selected:
            selected.append("民法典.第九百九十五条")
        return tuple(dict.fromkeys(selected))[:3]
    if topic_id == "family_support_property":
        selected = []
        if any(marker in message for marker in _FAMILY_PROPERTY_MARKERS):
            selected.append("民法典.第一千零六十二条")
        if any(marker in message for marker in _FAMILY_SUPPORT_MARKERS):
            selected.append("民法典.第一千零六十七条")
        if any(marker in message for marker in _FAMILY_VISIT_MARKERS):
            selected.append("民法典.第一千零八十六条")
        return tuple(dict.fromkeys(selected))
    return refs


def build_local_answer(packet: GroundingPacket) -> GroundedAnswerDraft:
    from app.agent.fact_assertions import contradicts_current_goal
    direct_reply = _local_direct_reply(packet)
    actions = [item for item in packet.allowed_actions if not contradicts_current_goal(item, packet.current_message)]
    actions = actions or ['围绕本轮明确诉求核对现有材料，并保留对方回复。']
    if contradicts_current_goal(direct_reply, packet.current_message):
        direct_reply = '请围绕本轮明确诉求核对现有材料，并保留对方回复。'
    letter = packet.letter_draft
    if letter and contradicts_current_goal(letter, packet.current_message):
        letter = None
    evidence = [item for item in packet.evidence_targets if not contradicts_current_goal(item, packet.current_message)]
    evidence = evidence or ['保存与本轮事项有关的现有材料和完整沟通原文。']
    used_statute_ids = [
        statute.statute_id for statute in packet.verified_statutes
        if not packet.review_plan or not packet.review_plan_citation_ids
        or statute.statute_id in packet.review_plan_citation_ids
    ]
    legal_explanation: list[str] = []
    if any(
        item.basis_scope == "case_specific"
        for item in packet.verified_statutes
    ):
        legal_explanation.append(
            "下列条文是当前正式方案选用的本案依据，应与方案中的事实条件和限制一并理解。"
        )
    if any(
        item.basis_scope == "general" for item in packet.verified_statutes
    ):
        legal_explanation.append(
            "下列条文只作为该类纠纷的一般法律依据，是否适用于本案仍需结合具体约定、履行情况和证据核对。"
        )

    question = packet.one_allowed_next_question
    if question and contradicts_current_goal(question, packet.current_message):
        question = None
    if question is not None:
        normalized = normalize_visible_text(question)
        if any(
            normalize_visible_text(previous) == normalized
            for previous in packet.previously_answered
        ):
            question = None

    return GroundedAnswerDraft(
        direct_reply=direct_reply,
        actions=actions[:5],
        evidence=evidence[:5],
        legal_explanation=legal_explanation,
        limitations=packet.limitations[:8],
        next_question=question,
        used_statute_ids=used_statute_ids[:MAX_GROUNDING_STATUTES],
        # 本地兜底草稿原样带上依据包里的正文，不做任何改写：
        # 这条路径在模型不可用或被跳过时生效，此时保持模板正文即为正确行为。
        letter_body=letter,
    )


def should_compose_grounded_answer(
    packet: GroundingPacket,
    draft: GroundedAnswerDraft,
    *,
    is_followup: bool,
) -> bool:
    if packet.coverage_mode == "emergency_guidance":
        # 紧急情况下本地文案是固定的安全优先步骤，不交给模型改写。
        return False
    # is_followup 已经覆盖了所有追问轮，因此这道门实际只对首轮生效。
    # 原先白名单里没有 new_fact，而首轮最常见的形态恰恰是用户第一次
    # 描述自己的遭遇（「我租的房子甲醛超标，住进去以后一直头痛咳嗽」
    # 被归为 new_fact）。这类消息若又落在未核验主题上拿不到法条，
    # 五个条件会同时落空，模型完全不被调用，用户看到的就是纯模板。
    # 首轮描述恰恰是最需要按案情成文的一轮，因此纳入白名单。
    return bool(
        is_followup
        or packet.verified_statutes
        or packet.formal_findings
        or packet.turn_intent
        in {"question", "stated_goal", "correction", "new_fact"}
        or len(draft.direct_reply) < 40
    )


def _shingles(text: str, size: int) -> set[str]:
    if len(text) < size:
        return set()
    return {text[index : index + size] for index in range(len(text) - size + 1)}


def _coverage_ratio(text: str, candidate: str) -> float:
    """text 的字符片段有多大比例能在 candidate 中找到。

    用覆盖率而不是「命中任一片段」：实测单片段命中太松，一条凭空
    新增的动作只要含有「保存」「记录」这类通用搭配就能蒙过检查。
    覆盖率要求改写后的整句大部分内容都源自同一条已批准条目。
    """
    pieces = _shingles(text, _ITEM_SHINGLE)
    if not pieces:
        return 0.0
    matched = sum(1 for piece in pieces if piece in candidate)
    return matched / len(pieces)


def _validate_rewritten_items(
    items: list[str],
    approved: list[str],
    *,
    label: str,
) -> None:
    """校验模型改写后的动作或证据条目。

    原先这里用 issubset，模型只能整条保留或整条删除，无法按案情改写。
    这是模板腔的主要来源：不论用户描述的是甲醛还是欠薪，动作和证据
    都是逐字相同的模板句。

    现在允许改写措辞，但每条都必须大部分内容源自同一条已批准条目
    （按字符片段覆盖率判断），因此可以调整称谓、补入案情细节、合并
    表述，却无法凭空造出依据包里没有的动作。另外单独禁止引入机构名：
    向法院、监管部门反映属于 escalation 的后续升级路径，混进当前步骤
    会让用户以为现在就该去告，而依据包并没有批准这一步。
    """
    if not items:
        raise ValueError(f"成文结果的{label}为空")
    approved_normalized = [
        normalize_visible_text(item) for item in approved
    ]
    approved_source = " ".join(approved_normalized)
    for item in items:
        normalized = normalize_visible_text(item)
        if not normalized:
            raise ValueError(f"成文结果的{label}为空")
        for marker in _LETTER_AUTHORITY_MARKERS:
            if marker in item and marker not in approved_source:
                raise ValueError(
                    f"成文结果的{label}引入了依据包之外的升级途径"
                )
        if normalized in approved_source:
            continue
        best = max(
            (
                _coverage_ratio(normalized, candidate)
                for candidate in approved_normalized
            ),
            default=0.0,
        )
        if best < _ITEM_MIN_COVERAGE:
            raise ValueError(
                f"成文结果的{label}偏离了依据包批准的内容"
            )


def _reversed_debt_claims(text: str, packet: GroundingPacket, *, first_person: bool = False) -> list[re.Match[str]]:
    from app.agent.fact_assertions import asserted_text
    source = asserted_text(packet.case_summary + '；' + packet.current_message)
    if (not re.search(r'(?:欠|拖欠)(?:了)?(?:我|本人)', source)
            or re.search(r'(?:我|本人)(?:仍|还|尚)?(?:欠|拖欠)', source)):
        return []
    person = r'(?:我|本人)' if first_person else r'(?:你|您)'
    claims = []
    for match in re.finditer(person + r'(?:尚|仍|还)?(?:欠款|拖欠|欠)(?:你|您|对方)?\s*[\d,，.]+\s*元', text):
        start = max(text.rfind(c, 0, match.start()) for c in '，,。；;\n') + 1
        if not re.search(r'如果|假如|若|是否|不是|并非|不能认定|说|称|[“「"]', text[start:match.start()]):
            claims.append(match)
    return claims


def _unverified_prose_overreach(text: str, packet: GroundingPacket) -> bool:
    source = packet.case_summary + '；' + packet.current_message
    from app.providers.practical_skills import unsupported_future_refusal
    if unsupported_future_refusal(text, '\n'.join([*packet.review_sources, packet.current_message]), second_person=True):
        return True
    from app.agent.fact_assertions import contradicts_declined_refund, contradicts_current_goal, unsupported_completed_action, unsupported_payment_commitment, unsupported_replaced_parts
    if contradicts_current_goal(text, packet.current_message) or contradicts_declined_refund(text, source):
        return True
    if _reversed_debt_claims(text, packet):
        return True
    if unsupported_completed_action(text, source):
        return True
    if unsupported_replaced_parts(text, '\n'.join([*packet.review_sources, packet.current_message])):
        return True
    for event in re.finditer(r'在(?P<work>(?:更换|维修|修理|安装)[^，,。；;]{1,12}?)(?:过程中|期间)', text):
        operation = re.escape(event['work'])
        originals = '\n'.join([*packet.review_sources, packet.current_message])
        if not re.search(r'(?:已(?:经)?(?:开始)?|正在|开始)' + operation + r'|在' + operation + r'(?:过程中|期间)', originals):
            return True
    payment_denial = r'(?:我|本人|你|您)(?:此前|当时|也|并)?(?:没有|没|未)(?:确认)?同意(?:支付|付款|付钱|付)'
    if re.search(payment_denial, text) and not re.search(payment_denial,
            '\n'.join([*packet.review_sources, packet.current_message])):
        return True
    if unsupported_payment_commitment(text, '\n'.join([*packet.review_sources, packet.current_message])):
        return True
    # A failed search is not confirmation of loss; a later recovery also
    # supersedes earlier requests to keep searching for that same item.
    if re.search(r'找不到|未找到|没找到', source) and not re.search(r'丢失|遗失', source):
        for sentence in re.split(r'[。；;\n]', text):
            loss = re.search(r'(?:已经|已|确实|确认)(?:丢失|遗失)|(?:丢失|遗失)(?:的)?(?:具体)?(?:原因|责任|事实|经过|问题|情况)', sentence)
            if (loss and not re.search(r'如果|假如|若|是否|可能|尚不能|尚未|未核实|无法|不能认定|并非|不是|不等于|不等同于', sentence[:loss.start()])
                    and not re.search(r'[？?]', sentence)):
                return True
    for recovered in re.finditer(r'(?:^|[。；;，,\n])\s*([\u4e00-\u9fffA-Za-z]{2,12}?)(?:刚|已经|已|终于)?找到了', packet.current_message):
        item = re.sub(r'^(?:现在|目前|我的|那个)', '', recovered[1])
        if item and re.search(r'(?:请|要|应|需)?继续(?:查找|寻找|找)' + re.escape(item), text):
            return True
    condition_claim = r'房屋(?:状态|现状)?符合正常使用(?:后)?的(?:情形|状态)'
    if (re.search(condition_claim, text)
            and not re.search(r'房屋(?:状态|现状)?(?:完好|无损坏|没有损坏|符合正常使用)', source)):
        for clause in re.split(r'[。；;，,\n]', text):
            if (re.search(condition_claim, clause)
                    and not re.search(r'是否|如果|若|不能认定|尚无法确认', clause)):
                return True
    from app.agent.fact_assertions import asserted_text, commitment_actions, explicit_commitment_actions, unsupported_disposal_denial
    accepted = explicit_commitment_actions(source)
    # A formal playbook locks legal findings, never the user's consent.
    for clause in re.split(r'[。；;，,、\n]|但是|但|然而|不过|而且|并且|同时|所以|因此', text):
        assent = re.search(r'(?:你|您|我)(?:已(?:经)?)?(?:同意|认可|承认|接受|愿意)[^，,、。；;\n]{0,15}(?:赔|支付|承担|违约|退还|退款|放弃|签署)', clause)
        if (assent and not commitment_actions(assent.group()).issubset(accepted)
                and not re.search(r'(?:如果|假如|假设|要是|若|如经核实|是否(?:经过|得到|征得)?|尚不能|不能认定|不能(?:当然|直接)?(?:作为|视为|代表)|不(?:等于|代表|意味着|表示)|不要(?:说|写|承认|表示)|(?:不|不能|不会|不应|不得|不要)(?:擅自)?(?:替|代)|强制|迫使|逼迫|要求|让)\s*$', clause[:assent.start()])):
            return True
    if packet.coverage_mode == 'formal':
        return False
    no_agreement = r'(?:没有|没|未曾|并无|未)(?:明确)?(?:约定|说好|约好)|(?:约定|协议|合同)(?:里|中)?(?:并)?(?:没有|没|未)(?:写|提及|包含|规定|约定|这一项|这项|这一条|这条)'
    if not re.search(no_agreement, asserted_text(source)):
        for clause in asserted_text(text).split('；'):
            for claim in re.finditer(no_agreement, clause):
                conditional = re.match(r'\s*(?:没有|未)(?:明确)?约定(?:(?:或|或者)约定不明)?(?:的(?=\s*(?:$|按|依照|应|可|需|须))|(?=(?:先|可先|应先)(?:协议|协商)补充))', clause)
                if conditional and claim.end() <= conditional.end():
                    continue
                if not re.search(r'(?:不能(?:据此|直接)?认定|尚不能认定|尚?无法确认|不代表|不等于|不意味着|如果|假如|若)(?:双方|我们|你们|合同|协议)?(?:从)?(?:已约定(?:或|或者))?\s*$', clause[:claim.start()]):
                    return True
    if unsupported_disposal_denial(text, source):
        return True
    agreement_clauses = [clause for clause in asserted_text(source).split('；')
                         if re.search(r'约定|说好|约好', clause)
                         and not re.search(r'(?:没有|没|未|不曾)(?:明确)?(?:约定|说好|约好)', clause)]
    for segment in re.finditer(r'[^。；;，,\n]+', text):
        clause = segment.group()
        agreed = re.search(r'(?:按|根据)(?:照)?(?:我们|双方)?(?:之前|原先|原来|此前)?(?:说好|约好|约定好|约定)的?(?P<terms>.*)', clause)
        if agreed and not re.search(r'如果|假如|若|是否|有没有', clause[:agreed.start()]):
            if re.search(r'(?:需|需要|须)(?:要)?证明(?:其|对方|店家|商家)?未\s*$', clause[:agreed.start()]):
                continue
            if re.search(r'有约定的?\s*$', clause[:agreed.start()]):
                continue
            sentence_start = max(text.rfind(mark, 0, segment.start()) for mark in '。；;\n') + 1
            prefix = text[sentence_start:segment.start()]
            if re.search(r'(?:如果|假如|若)[^。；;\n]{0,60}(?:约定|合同)[^。；;\n]{0,24}[，,]$', prefix) and not re.search(r'但是|然而|不过|但(?!是)', prefix + clause[:agreed.start()]):
                continue
            if (re.search(r'(?:应当|应该|须|需要|应|负有)\s*$', clause[:agreed.start()])
                    and re.fullmatch(r'(?:全面)?履行(?:合同)?(?:义务)?(?:及根据合同性质履行通知、协助等义务)?|(?:妥善)?完成(?:搬运|运输|维修|服务)|提供(?:培训|保洁|维修)?服务|履行(?:搬运|运输|维修|服务)义务', agreed['terms'].strip())):
                continue
            objects = [pattern for pattern in (r'尺寸|长度|宽度|高度|米', r'费用|价格|价钱|尾款|金额|报价|元')
                       if re.search(pattern, agreed['terms'])]
            if not agreement_clauses or any(not any(re.search(pattern, item) for item in agreement_clauses) for pattern in objects):
                return True
    current = asserted_text(packet.current_message)
    denial = re.search(r'(?:^|；)\s*(?:我|本人)?(?:也|并)?(?:没有|没|未)同意[^；]{0,16}(?:扔|丢弃|废弃|处置)', current)
    if denial and not re.search(r'不确定|不记得|记不清|后来.{0,6}(?:同意|授权)', packet.current_message):
        for clause in re.split(r'[。；;，,\n]', text):
            if (re.search(r'丢|扔|废弃|处置|零件|旧件|剩余布料|余料', clause)
                    and re.search(r'(?:是否|有没有|有无|尚不清楚|尚未明确)[^。；;，,\n]{0,12}(?:同意|授权)', clause)):
                return True
    authorized_signature = re.search(r'(?:授权|委托)[^。；;，,\n]{0,20}(?:签约|签署|签字|代理)', source)
    for sentence in re.split(r'[。；;\n]|但是|但|然而|不过|而且|并且|同时|所以|因此', text):
        for clause in re.split(r'[，,]', sentence):
            assumed_role = re.search(r'(?:朋友|同学|亲属|家人)(?:是|作为)[^。；;，,\n]{0,12}代理人|(?:你|您)(?:作为|是)[^。；;，,\n]{0,12}(?:委托人|代理人|实际控制人)', clause)
            liability = re.search(r'(?:你|您)(?:需要|应当|必须|应该)(?:依法)?承担[^，,。；;\n]{0,15}责任', clause)
            breach = re.search(r'(?:这|上述行为|其行为)(?:已|已经|明确)?(?:构成|属于)违约', clause)
            claim = assumed_role or liability or breach
            if not claim:
                continue
            prefix = clause[:claim.start()]
            if breach and re.search(r'(?:不能(?:直接|当然)?|尚?无法|尚不能)认定\s*$', prefix):
                continue
            # A qualifier must govern this claim, not an unrelated later clause.
            conditional_liability = liability and re.match(r'\s*(?:如果|假如|假设|要是|若|如经核实)', sentence) and re.search(r'证据|事实|确认|核实|损坏|过错|责任|约定', sentence.split('，')[0].split(',')[0])
            # Negation or a reported demand must directly govern this claim;
            # an earlier denial cannot authorize a later liability assertion.
            if re.search(r'(?:如果|假如|假设|要是|若|如经核实|是否|尚不能|不能认定|不能(?:当然|直接)?(?:作为|视为|代表)|不(?:等于|代表|意味着)|不要(?:说|写|承认|表示)|强制|迫使|逼迫|要求|让)\s*$', prefix) or conditional_liability:
                continue
            if (assumed_role and not authorized_signature) or liability or breach:
                return True
    return False


_PUBLIC_NUMBERS = "12315 12345 12348 12333 12320 110 120 119"


def _sentence_allowed(sentence: str, allowed_numbers: set[Decimal], *, statutory_text: str = '') -> bool:
    if _URL_PATTERN.search(sentence) or _ARTICLE_PATTERN.search(sentence):
        return False
    for pattern in _UNSAFE_CONCLUSION_PATTERNS:
        for match in pattern.finditer(sentence):
            prefix = re.split(r'[，,。；;！？!?\n]|但是|然而|不过|可是|但', sentence[:match.start()])[-1]
            negated = re.search(r'(?:不能|无法|不予|不作|不做)$|(?:并非|不是)(?:只要|只因)[^，,。；;！？!?\n]{0,50}就$', prefix)
            if (pattern is _UNSAFE_CONCLUSION_PATTERNS[0] and negated
                    and not re.search(r'不是|并非|不能说|不代表', prefix[:negated.start()])):
                continue
            return False
    # Only an exact percent notation conversion is permitted. A statutory
    # percentage must not authorize the same number as money or a deadline.
    def percent(match):
        value = int(match[1])
        digits = '零一二三四五六七八九'
        chinese = (digits[value] if value < 10 else
                   ('十' if value < 20 else digits[value // 10] + '十')
                   + (digits[value % 10] if value % 10 else '')) if value < 100 else '一百'
        word = '百分之' + chinese
        return word if value <= 100 and re.search(re.escape(word) + r'(?![零〇一二三四五六七八九十百千万点])', statutory_text) else match[0]
    numeric_text = re.sub(r'(?<![+\-−\d.])(100|[1-9]?\d)%(?![\d.])', percent, sentence)
    return _numeric_values(numeric_text).issubset(allowed_numbers)


def _filter_items(
    items: list[str],
    approved: list[str],
    fallback: list[str],
    allowed_numbers: set[Decimal],
    *,
    label: str,
) -> list[str]:
    """逐条保留合规条目；全部不合规时才退回本地草稿。"""
    kept = []
    for item in items:
        try:
            _validate_rewritten_items([item], approved, label=label)
        except ValueError:
            continue
        if _sentence_allowed(item, allowed_numbers):
            kept.append(item)
    return kept or list(fallback)


def merge_grounded_answer(
    packet: GroundingPacket,
    draft: GroundedAnswerDraft,
    composition: GroundedAnswerComposition,
) -> GroundedAnswerDraft:
    """把模型成文与本地草稿合并。

    原先任何一项校验失败都整篇作废并退回模板，导致大量“降级”和模板腔。
    现在按字段、条目处理：正文不拆散否定或条件，其余有效字段保留；
    只有正文整体不可用时才回退到本地草稿的对应字段。
    """
    allowed_statutes = {
        statute.statute_id for statute in packet.verified_statutes
    }
    used_statutes = [
        statute_id for statute_id in composition.used_statute_ids
        if statute_id in allowed_statutes
    ]
    if used_statutes:
        used_statutes.extend(statute.statute_id for statute in packet.verified_statutes
                             if statute.statute_id in {'民法典.第七百八十三条', '民法典.第七百八十四条'}
                             and statute.statute_id not in used_statutes)
    allowed_source = json.dumps(
        packet.model_dump(mode="json", exclude={'previously_answered', 'direct_answer_draft', 'saved_drafts'}),
        ensure_ascii=False,
        sort_keys=True,
    )
    # Compare whole numeric values, not substrings (200 is not 2000). Numbers
    # the user typed this turn and common public hotlines are always allowed.
    allowed_numbers = _numeric_values(
        allowed_source + " " + packet.current_message + " " + _PUBLIC_NUMBERS
    )

    actions = _filter_items(
        composition.actions, packet.allowed_actions, draft.actions,
        allowed_numbers, label="动作",
    )
    actions = [item for item in actions if not _unverified_prose_overreach(item, packet)]
    if not actions:
        actions = [item for item in draft.actions if not _unverified_prose_overreach(item, packet)]
    actions = actions or ['围绕本轮明确诉求核对现有材料，并保留对方回复。']
    evidence = _filter_items(
        composition.evidence, packet.evidence_targets, draft.evidence,
        allowed_numbers, label="证据",
    )
    from app.agent.fact_assertions import contradicts_current_goal
    evidence = [item for item in evidence if not contradicts_current_goal(item, packet.current_message)] or list(draft.evidence)
    legal_explanation = [
        item for item in composition.legal_explanation
        if item in draft.legal_explanation
    ] or list(draft.legal_explanation)
    for statute in packet.verified_statutes:
        if (statute.statute_id in {'民法典.第七百八十三条', '民法典.第七百八十四条'}
                and statute.statute_id in used_statutes
                and statute.applicability_notice not in legal_explanation):
            legal_explanation.insert(0, statute.applicability_notice)
    limitations = list(draft.limitations)
    if composition.format_repaired:
        note = 'AI部分列表格式异常，相关步骤或引用采用本地已核验内容；答复正文仍经事实与依据检查。'
        if len(limitations) >= 8:
            limitations[-1] += note
        else:
            limitations.append(note)

    prose = composition.direct_reply
    if packet.review_plan and used_statutes:
        # Expand shorthand only when the model selected its source and the
        # locator identifies exactly one article in the packet.
        articles: dict[str, list[GroundingStatute]] = {}
        for statute in packet.verified_statutes:
            articles.setdefault(statute.article_no, []).append(statute)
        known_names = sorted({name for statute in packet.verified_statutes
            for name in (statute.law_name, statute.statute_id.split('.')[0])}, key=len, reverse=True)
        named_law = re.compile(r'《([^《》]+)》|(' + '|'.join(map(re.escape, known_names)) + r')')
        for locator, matches in articles.items():
            if len(matches) == 1 and matches[0].statute_id in used_statutes:
                law = matches[0]
                prose = re.sub(r'([（(])\s*' + re.escape(locator) + r'\s*([）)])',
                    lambda match: f'{match[1]}《{law.law_name}》{locator}{match[2]}', prose)
                opening_clause = re.split(r'[，,。；;：:\n]', law.verified_text.strip().removeprefix(locator).strip(), maxsplit=1)[0]
                if len(opening_clause) >= 12:
                    # A bare locator can identify a source when it is immediately
                    # followed by the opening clause verbatim.
                    prose = re.sub(r'(^|[。；;\n][ \t]*)' + re.escape(locator)
                        + r'(?=[，,][ \t]*' + re.escape(opening_clause) + r'[，,。；;])',
                        lambda match: f'{match[1]}《{law.law_name}》{locator}', prose, flags=re.MULTILINE)

                def bind_continued_reference(match, *, introduced=False):
                    preceding = prose[:match.start()].rsplit('\n', 1)[-1]
                    mentions = named_law.findall(preceding)
                    aliases = {law.law_name, law.statute_id.split('.')[0]}
                    qualifier = match[2]
                    if ((not mentions and (not introduced or qualifier))
                            or (mentions and (mentions[-1][0] or mentions[-1][1]) not in aliases)
                            or (qualifier and not law.law_name.endswith(qualifier[1:]))):
                        return match[0]
                    return f'{match[1]}《{law.law_name}》{locator}'

                prose = re.sub(r'([。；;，,][ \t]*)(该条例|该法典|该法)?' + re.escape(locator)
                    + r'(?=规定|要求|明确|针对|涉及|限定|适用|说明)', bind_continued_reference, prose)
                prose = re.sub(r'((?:^|[。；;，,][ \t]*)(?:依据|按照|根据|依)[ \t]*)(该条例|该法典|该法)?'
                    + re.escape(locator) + r'(?!之)', lambda match: bind_continued_reference(match, introduced=True),
                    prose, flags=re.MULTILINE)
    for claim in reversed(_reversed_debt_claims(prose, packet)):
        amount = re.search(r'[\d,，.]+\s*元$', claim.group()).group()
        prose = prose[:claim.start()] + '本案争议金额为' + amount + prose[claim.end():]
    # Bind named locators before checking prose numbers; an article number
    # never authorizes the same number as money or an event date.
    reference_spans = set()
    inline_refs = []
    from app.retrieval.machine_release import _number
    law_names = '|'.join(re.escape(name) for item in packet.verified_statutes
        for name in {item.law_name, item.statute_id.split('.')[0]})
    for statute in packet.verified_statutes:
        titles = {statute.law_name, statute.statute_id.split('.')[0],
            statute.law_name.replace('《', '〈').replace('》', '〉')}
        aliases = '|'.join(re.escape(name) for name in titles)
        variants = {statute.article_no}
        if _ARTICLE_PATTERN.fullmatch(statute.article_no) and '之' not in statute.article_no:
            variants.add(f'第{_number(statute.article_no[1:-1])}条')
        locator = '|'.join(re.escape(value) for value in sorted(variants, key=len, reverse=True))
        for match in re.finditer(r'《(?:' + aliases + r')》\s*'
                r'(?P<start>第[零〇一二三四五六七八九十百千万0-9]+条)\s*[至—-]\s*'
                r'(?P<end>第[零〇一二三四五六七八九十百千万0-9]+条)(?!之)', prose):
            first, last = _number(match['start'][1:-1]), _number(match['end'][1:-1])
            supplied = {int(_number(item.article_no[1:-1])): item.statute_id
                for item in packet.verified_statutes if item.law_name == statute.law_name
                and _ARTICLE_PATTERN.fullmatch(item.article_no) and '之' not in item.article_no}
            if (int(first) <= int(last) and int(last) - int(first) < len(supplied)
                    and all(index in supplied for index in range(int(first), int(last) + 1))):
                reference_spans.add(match.span())
                inline_refs.extend(supplied[index] for index in range(int(first), int(last) + 1))
        # Each article list inherits the immediately named law. A different
        # title ends that list even when both laws occur in the same sentence.
        for sentence in reversed(list(re.finditer(r'[^。！？!?\n]+', prose))):
            for match in reversed(list(re.finditer(r'[；;、]\s*(?P<article>(?:' + locator + r'))(?!之)', sentence[0]))):
                prefix = sentence[0][:match.start()]
                names = list(re.finditer(r'《(?P<title>[^》]+)》|(?P<bare>' + law_names + r')', prefix))
                if not names or (names[-1]['title'] or names[-1]['bare']) not in {statute.law_name, statute.statute_id.split('.')[0]}:
                    continue
                if not re.fullmatch(r'\s*第[零〇一二三四五六七八九十百千万0-9]+条'
                        r'(?:\s*[；;、]\s*第[零〇一二三四五六七八九十百千万0-9]+条)*\s*', prefix[names[-1].end():]):
                    continue
                start, end = match.span('article')
                reference_spans.add((sentence.start() + start, sentence.start() + end))
                inline_refs.append(statute.statute_id)
        # A named law and its article may be separated by an applicability
        # condition. Resolve only within one clause containing one law title.
        for clause in reversed(list(re.finditer(r'[^。；;\n]+', prose))):
            titles = re.findall(r'《([^《》]+)》', clause[0])
            if len(titles) != 1 or titles[0] not in {statute.law_name, statute.statute_id.split('.')[0]}:
                continue
            separated = re.search(r'《[^《》]+》(?:适用(?:时)?)?[，,\s]*(?:则)?(?:根据|依据|按照|按)(?:其)?'
                r'(?P<article>(?:' + locator + r'))(?!之)', clause[0])
            if separated:
                start, end = separated.span('article')
                reference_spans.add((clause.start() + start, clause.start() + end))
                inline_refs.append(statute.statute_id)
        pattern = re.compile(r'(?P<citation>(?:《(?:' + aliases + r')》|'
            r'(?:^|[，,。；;：:\s（(]|根据|依据|按照|参照|依照|依|援引|适用|见)(?:' + aliases + r'))'
            r'(?:的)?\s*(?:' + locator + r'))(?!之)')
        matches = list(pattern.finditer(prose))
        if matches:
            inline_refs.append(statute.statute_id)
            for match in reversed(matches):
                start, end = match.span('citation')
                reference_spans.add((start, end))
    numeric_prose = prose
    for start, end in sorted(reference_spans, reverse=True):
        numeric_prose = numeric_prose[:start] + '所引法条' + numeric_prose[end:]
    valid_prose = _sentence_allowed(numeric_prose, allowed_numbers,
        statutory_text='\n'.join(item.verified_text for item in packet.verified_statutes))
    direct_reply = prose.strip() if valid_prose else ''
    if valid_prose:
        used_statutes = list(dict.fromkeys([*used_statutes, *inline_refs]))
    penalty_analysis = _requires_training_penalty_analysis(packet)
    if (
        not direct_reply
        or _unverified_prose_overreach(direct_reply, packet)
        or not _has_context_anchor(direct_reply, packet)
        or (penalty_analysis
            and ("违约金" not in direct_reply or "损失" not in direct_reply
                 or (packet.confirmed_facts.get("issue_type") == "service_quality"
                     and "质量" not in direct_reply)))
    ):
        direct_reply = draft.direct_reply

    if (penalty_analysis and direct_reply != draft.direct_reply
            and not any(
                "违约金" in sentence and "损失" in sentence
                and re.search(r'如果|若|即使|即便|如经核实|过分高于[^。]*时', sentence)
                and re.search(r'法院|仲裁', sentence)
                and re.search(r'减少|降低|调低|调减|酌减|减免|调整', sentence)
                for sentence in re.split(r'[。；;\n]', direct_reply)
            )):
        adjustment = next((item for item in reversed(packet.formal_findings)
                           if "违约金" in item and "减少" in item), None)
        if adjustment:
            conditional = re.search(r'(?:即使|若|如果)[^。]*减少[^。]*。?', adjustment)
            if conditional:
                direct_reply = direct_reply[:max(0, 1199 - len(conditional.group()))] + "\n" + conditional.group()

    try:
        letter = _merged_letter(packet, composition)
    except ValueError:
        letter = None
    if letter and (
        _unverified_prose_overreach(letter, packet)
        or _reversed_debt_claims(letter, packet, first_person=True)
        or not _sentence_allowed(letter, allowed_numbers)
        or (packet.topic_id == "training_refund"
            and packet.confirmed_facts.get("penalty_disputed") is True
            and packet.letter_draft and "违约金" in packet.letter_draft
            and "异议" in packet.letter_draft
            and (not re.search(r'违约金|扣费|扣款', letter) or not re.search(r'依据|(?:提供|出示|说明)[^。]{0,45}(?:扣费标准|扣费条款|退费规则|合同文本)', letter)
                 or "异议" not in letter))
    ):
        letter = None
    if packet.letter_draft is not None and letter is None:
        note = '沟通稿未采用AI正文，当前展示本地保守参考稿，请核对后使用。'
        if len(limitations) >= 8:
            limitations[-1] += note
        else:
            limitations.append(note)
    if letter and requests_communication_draft(packet.current_message, packet.case_summary):
        sentence_limit = 1 if re.search(r'一句|1句', packet.current_message) else 2 if re.search(r'两句|二句|2句', packet.current_message) else None
        if sentence_limit is not None:
            letter = _OUTLINE_NUMBERS.sub(r'\1', letter).replace('\n', '').strip()
            boundaries = list(re.finditer(r'[。！？!?]+(?=.)', letter))
            for boundary in reversed(boundaries[:max(0, len(boundaries) - sentence_limit + 1)]):
                letter = letter[:boundary.start()] + '；' + letter[boundary.end():]
        if _requests_communication_text(packet.current_message, packet.case_summary):
            direct_reply = letter
            legal_explanation = []
            used_statutes = []
    # Mixed requests use separate analysis and message fields. Both enter
    # content review and the public response; the UI renders the message once.

    return GroundedAnswerDraft(
        direct_reply=direct_reply.strip()[:1200],
        actions=actions[:5],
        evidence=evidence[:5],
        legal_explanation=legal_explanation[:3],
        limitations=limitations[:8],
        # 唯一追问始终以后端草稿为准，不再因模型改写措辞而整篇作废。
        next_question=(None if packet.coverage_mode == 'unverified_guidance'
                       and composition.next_question is None else draft.next_question),
        used_statute_ids=used_statutes,
        # None 表示不替换，调用方保留模板正文。
        letter_body=letter,
    )


def _requires_training_penalty_analysis(packet: GroundingPacket) -> bool:
    if (packet.topic_id != "training_refund"
            or packet.confirmed_facts.get("penalty_disputed") is not True
            or not packet.formal_findings
            or _requests_communication_text(packet.current_message, packet.case_summary)):
        return False
    message = packet.current_message
    legal_question = re.search(r'法律|合法|合理|责任|(?:违约金|扣费).{0,8}(?:减少|调整|减免|调减)|(?:减少|调整|减免|调减).{0,8}(?:违约金|扣费)', message)
    if packet.turn_intent == "question":
        return bool(legal_question)
    # Keep a procedural question or evidence update focused on the current turn.
    if re.search(r'材料|证据|照片|图片|上传|发送|提交', message):
        return False
    return bool(re.search(r'违约金|授课质量|退费|退款', message))


def requests_communication_draft(message: str, context: str = '') -> bool:
    """Recognize an addressed writing request; no template or topic is required."""
    writing = r'(?:写|拟|起草|组织|整理|编写|改写|重写|润色|修改|更新)'
    output = r'(?:[一二两三几\d]+\s*(?:句|段)|消息|回复|文字|话术|原话|沟通稿|协商稿|微信|发给|能发的话)'
    for clause in re.split(r'[，,。；;！？!?\n]', message):
        clause = re.sub(r'^用户(?:原话|说)[：:]\s*', '', clause.strip())
        if re.search(r'^(?:我|本人).{0,6}(?:昨天|之前|已经|刚才)|^(?:商家|对方|店家|他|她).{0,8}(?:让|要求|说)|^(?:合同|材料|文书).{0,4}写', clause):
            continue
        if re.search(r'^(?:请|先|这次|本轮)?(?:不要|别|不用|不必)(?:再|先)?(?:帮我|替我)?' + writing, clause):
            continue
        if re.match(r'^(?:这|那)?(?:[一二两三几\d]+句|段)?(?:消息|微信|沟通稿|协商稿)'
                    r'(?:仍|继续|改为|改成|保持)(?:只|仅)?(?:写|问|索要|索取|要求|请求)', clause):
            return True
        if (not re.search(r'法条|法律|规定|合同.{0,5}(?:写|说)|^(?:他|她|店员|对方|客服).{0,6}(?:问我|说)', clause)
                and re.search(r'(?:^|、|我(?:们)?(?:该|应该|应当)?|想知道|教我|应该|该)(?:怎么|如何)(?:(?:跟|向|对)[^，,。；;！？!?\n]{1,12})?(?:说|回复|回应|沟通)', clause)):
            return True
        if re.search(r'^(?:我只要你|我只想让你)?(?:那|也|再|先|只|仅|并|同时|另外|顺便|仍然|仍|还是|继续|麻烦|请|你|能否|能不能|能|可以|可不可以)*(?:帮我|替我|给我)?' + writing + r'.{0,24}' + output, clause):
            return True
        if re.search(r'^给我(?:[一二两三几\d]+\s*(?:句|段))(?:能发的话|话|文字|微信|消息|回复|话术|原话|发给.{1,12}(?:微信|消息|话))', clause) and not re.search(r'解释|分析|什么是|什么意思', clause):
            return True
        if re.search(r'^(?:请)?(?:列出|给出|提供).{0,30}(?:[一二两三几\d]+句|一段).{0,15}(?:的话|消息|话术|沟通稿)', clause):
            return True
        if (re.search(r'沟通稿|协商稿|消息稿|微信稿|(?:工作台保存|已保存).{0,8}(?:稿件|文书)', clause)
                and re.search(r'修改|改短|精简|重写|改写|缩短', clause)):
            return True
    return bool(not re.search(r'解释|分析|什么是|什么意思|法律依据', message)
                and re.search(r'短一点|短点|一句话|别再解释|只要原话', message)
                and context and requests_communication_draft(context))


def _requests_communication_text(message: str, context: str) -> bool:
    writing_requested = requests_communication_draft(message, context)
    message = re.sub(r'(?:不要|不用|不必|别)(?:再)?(?:分析|解释|说明)[^，,。；;！？!?\n]*', '', message)
    # Questions to be written to the recipient are part of the message.
    # Other question clauses remain separate deliverables regardless of order.
    message = '，'.join(clause for clause in re.split(r'[，,、。；;！？!?\n]', message)
        if not requests_communication_draft(clause)
        and not (writing_requested and re.match(r'\s*(?:只|仅)(?:询)?问', clause))
        and not re.match(r'\s*(?:对方|店家|商家|他|她).{0,8}(?:问我|问|说|要求)', clause))
    if re.search(r'怎么|如何|是否|能否|能不能|可不可以|有没有|为什么|[吗呢](?:$|，)', message):
        return False
    if re.search(r'(?:能|可以)(?:证明|说明|反映|支持).{0,8}(?:什么|哪些)|(?:证明|说明|反映)了什么', message):
        return False
    if re.search(r'(?:保留|收集|准备|提供|需要|有用|有帮助|保存|证据|材料).{0,8}(?:什么|哪些)|(?:什么|哪些).{0,8}(?:保留|收集|准备|有用|有帮助|证据|材料)', message):
        return False
    if re.search(r'找谁|找哪个|(?:拿|带|准备|需要)什么材料|(?:能|可以|该|应该)要求什么|有什么权利|怎么处理|怎么办', message):
        return False
    if re.search(r'并分析|并解释|同时解释|顺便解释|法律依据|是否合法|违法吗|合法吗|(?:解释|说明|分析).{0,8}(?:什么|为何|为什么|法律|规定|权利|留置)', message):
        return False
    if re.search(r'(?:请|先|并|同时|帮我)?分析|解释|法律依据', message) and not re.search(r'别分析|不要分析|不用分析|别再解释', message):
        return False
    return writing_requested


def _merged_letter(
    packet: GroundingPacket,
    composition: GroundedAnswerComposition,
) -> str | None:
    """校验模型改写后的沟通正文。

    正文原先完全不进依据包，模型看不到也改不了，于是每个未核验主题
    都拿到同一段模板文字。现在允许模型按案情重写，但它是用户真的会
    发出去的文本，因此校验比其他字段更严：不得代对方许诺义务、
    不得替用户放弃权利、不得把信改寄给依据包之外的第三方机构。

    返回 None 表示不替换模板正文，调用方保留模板值；抛出 ValueError
    表示模型越界，整轮成文作废。
    """
    letter = composition.letter_body
    if letter is None:
        return None
    normalized = letter.strip()
    if not normalized:
        return None
    if packet.letter_draft is None and not requests_communication_draft(packet.current_message, packet.case_summary):
        raise ValueError("依据包未提供正文草稿时不得生成沟通正文")
    for pattern in _LETTER_FORBIDDEN_PATTERNS:
        if pattern.search(normalized):
            raise ValueError("沟通正文包含代对方承诺或放弃权利的表述")
    # Statutory periods do not authorize a response deadline in the user's letter.
    original = '\n'.join([*packet.review_sources, packet.current_message])
    field_name = r'(?:合同签订日期|购买日期|订单号|订单编号)'
    unfilled = rf'(?:\[|【)(?:(?:请补充|待填(?:写)?|请填(?:写)?)[^\]】\n]{{0,60}}|{field_name})(?:\]|】)'
    unfilled += r'|[Xx]{2,4}年[Xx]{1,2}月[Xx]{1,2}日'
    unfilled += rf'|[（(](?:请填写|待填写){field_name}[）)]'
    # Also catch editor notes such as “（具体问题请补充）” in otherwise sendable letters.
    unfilled += r'|[（(][^（）()\n]{0,30}(?:请补充|待填写|请填写)[）)]'
    unfilled += r'|[（(]请(?:具体|详细)?(?:说明|描述|填写|补充)(?:问题|情况|细节|内容|日期)[，,：:][^（）()\n]{1,80}[）)]'
    for marker in re.finditer(unfilled, normalized):
        if marker.group() not in original:
            raise ValueError('沟通正文含有待填写的占位符')
    duration = r'[一二两三四五六七八九十百\d]+(?:个)?(?:工作日|日|天|小时|周|月)(?:内|前)'
    for deadline in re.finditer(duration, normalized):
        if deadline.group() not in original:
            raise ValueError('沟通正文包含用户未指定的期限')
    # 正文不得把信改寄给依据包之外的第三方机构。原先这里比对
    # letter_recipient 是否出现在正文中，但 recipient 是角色描述
    # （「与事件直接相关、能够登记和处理问题的负责人」），模板正文
    # 本身也不含这串字，那道检查连未改动的模板都会拒绝。真正要防的
    # 是模型把发给房东的信写成投诉举报信：机构名属于 escalation
    # 字段的升级路径，不该出现在直接发给对方的正文里。
    reference = " ".join(
        part
        for part in (packet.letter_draft, packet.letter_recipient)
        if part
    )
    # In a letter to the filing court, 起诉状 names the document being requested.
    # A separate 起诉 threat or another authority still goes through the same check.
    authority_text = normalized
    if packet.topic_id == 'small_claim_procedure' and '法院' in (packet.letter_recipient or ''):
        authority_text = normalized.replace('起诉状', '诉状')
    for marker in _LETTER_AUTHORITY_MARKERS:
        if marker in authority_text and marker not in reference:
            raise ValueError("沟通正文出现依据包之外的第三方机构")
    return normalized


def strip_inline_followup_prompt(text: str, current_message: str = '') -> str:
    # Follow-up prompts belong in next_question, whose history is deduplicated
    # by the server. Match standalone prompts only, not quoted user questions.
    # When the user asks what to say, questions can be the requested message
    # to the counterparty rather than an assistant follow-up.
    if re.search(r'怎么[^。！？!?\n]{0,8}(?:问|说|回|沟通)|(?:说|问)(?:什么|啥)|(?:帮我|替我).{0,8}(?:写|拟)|话术', current_message):
        return text
    return re.sub(
        r'(^|[。！!\n])\s*(?:请问|(?:您|你)(?:希望|是否|有没有|能否|想要|想先|能不能))[^。！？!?\n“”「」"\']*[？?]',
        r'\1', text,
    ).strip()


def _local_direct_reply(packet: GroundingPacket) -> str:
    message = packet.current_message
    if (packet.topic_id == "training_refund"
            and packet.confirmed_facts.get("penalty_disputed") is True
            and packet.letter_draft
            and _requests_communication_text(message, packet.case_summary)):
        return packet.letter_draft
    combined = " ".join(
        value
        for value in (
            packet.current_message,
            packet.case_summary,
            packet.current_goal,
        )
        if value
    )

    if any(
        marker in message
        for marker in ("风险解除", "现在安全了", "已经安全了")
    ):
        return (
            f"既然你已明确说明当前紧急风险解除，可以回到“{packet.topic_label}”"
            "这件事继续处理。接下来先按目前能确认的事实安排取证和沟通；"
            "如果这些步骤已经做过，说明处理结果即可直接接着往下处理。"
        )

    if packet.topic_id == "logistics_travel_food":
        food_safety_context = any(
            marker in combined for marker in _FOOD_SAFETY_MARKERS
        )
        if food_safety_context:
            evidence_changed = any(
                marker in combined
                for marker in _FOOD_EVIDENCE_CHANGE_MARKERS
            )
            if any(
                marker in message for marker in _AMOUNT_QUESTION_MARKERS
            ):
                prefix = (
                    "已经吃掉一部分不等于当然放弃权利，已有照片、订单和"
                    "沟通记录仍可保留；但实物状态变化可能影响后续核验。"
                    if evidence_changed
                    else (
                        "可以先提出退款、赔偿或其他处理诉求，但要以现有材料"
                        "能够证明的事实为基础。"
                    )
                )
                return (
                    f"{prefix}可以先提出退还餐费，并按证据主张实际损失；"
                    "如果能够证明食品不符合食品安全标准，且生产者生产了该食品，"
                    "或者经营者明知仍经营，还可以主张按价款十倍或者损失三倍"
                    "计算增加赔偿，增加赔偿不足一千元时按一千元主张。"
                    "看到异物不等于这些条件自动成立，仍要结合剩余食品、包装、"
                    "订单、原始照片、检测或就医材料及完整沟通记录核对。"
                )
            if any(
                marker in message
                for marker in _FOOD_EVIDENCE_CHANGE_MARKERS
            ):
                return (
                    "已经拍照但吃掉一部分，不等于照片和订单失去作用；"
                    "不过实物状态改变可能影响商家、平台或后续机构核验。"
                    "先停止继续食用，保留剩余食物、包装、标签、订单和原始照片，"
                    "并书面说明发现异物及实物变化的时间经过。"
                )
            if any(
                marker in message for marker in ("虫", "异物", "中毒")
            ):
                return (
                    "外卖或食品中发现虫子、异物时，先停止食用并固定发现时的"
                    "原始状态。保存订单、包装标签、食物和异物的整体及近照，"
                    "再通过订单售后要求商家和平台书面登记；如有身体不适，"
                    "及时就医并保存诊疗材料。"
                )

    if has_delivery_context(packet.topic_id, combined):
        resolution = delivery_resolution(packet.case_summary + '；' + message)
        if any(marker in message for marker in _NO_RESPONSE_MARKERS):
            request = '补发' if resolution == 'replacement' else '退款' if resolution == 'refund' else '处理诉求'
            return (
                f"如果商家在你通过平台聊天提出{request}并给出合理答复期限后仍不回复，"
                "可以直接转订单售后或平台客服，提交订单、错发商品、面单和催告记录；"
                "平台仍不处理时，再保留工单结果并向消费投诉渠道反映。"
            )
        if resolution == 'refund':
            return (
                "按你当前明确表达的退款诉求继续处理。通过平台聊天写明订单、"
                "商品交付情况、退款要求及希望回复的时间，核对退回商品与退款的安排，"
                "并保存订单、实物照片和全部沟通记录；能否退款及具体金额仍需结合约定、履行情况和证据核对。"
            )
        if resolution == 'replacement':
            return (
                "可以继续把补发正确商品作为首要诉求，不必先改成退款。"
                "如果还没正式提出，就通过平台聊天写明订单号、错发商品、"
                "应补发商品和合理答复期限，并保留发送记录。"
            )
        return (
            "先对照订单、实际交付情况和完整沟通记录核对争议，保留原始材料。"
            "通过平台留痕说明你当前希望如何处理；退款、补发或其他处理方式尚未明确时，"
            "先核对可选方案和对方答复，不替你选定诉求。"
        )

    # This shortcut answers only a standalone materials question. A substring
    # match used to discard the other questions and the case-specific draft.
    if packet.turn_intent == 'question' and re.fullmatch(
        r'\s*(?:请问|那|那么|我|现在|目前|接下来|还|需要|要|应该|该|应|先)*'
        r'(?:收集|准备|保留|保存)?(?:什么|哪些|啥)(?:材料|证据)'
        r'(?:呢|呀|啊|有用)?[？?。！!\s]*', message,
    ):
        return '你问的是需要准备哪些材料。按当前案情，重点是：' + '；'.join(packet.evidence_targets) + '。保留完整原件和上下文，先整理已有材料，不需要为了补齐清单编造记录。'

    if _requires_training_penalty_analysis(packet):
        return "；".join(packet.formal_findings)[:1200]

    if packet.direct_answer_draft:
        candidate = strip_inline_followup_prompt(packet.direct_answer_draft, message)
        numeric_source = json.dumps(packet.model_dump(mode='json', exclude={'previously_answered', 'direct_answer_draft', 'saved_drafts'}), ensure_ascii=False)
        if (_has_context_anchor(candidate, packet) and not _unverified_prose_overreach(candidate, packet)
                and _numeric_values(candidate).issubset(_numeric_values(numeric_source))):
            return candidate

    if packet.topic_id == "deposit_deduction" and any(
        marker in combined for marker in _DEPOSIT_DAMAGE_MARKERS
    ):
        description = next(
            item for item in ("墙面划痕", "划痕", "钉孔", "损耗", "损坏", "墙面状况")
            if (item in combined or (item == "墙面划痕" and "墙面" in combined and "划痕" in combined)
                or (item == "墙面状况" and "墙面" in combined))
        )
        deduction = "全部押金" if any(word in combined for word in ("扣全部", "全部押金", "全扣")) else "押金"
        return (
            f"房东提出{description}，不等于可以直接扣除{deduction}。先要求房东书面"
            "说明具体损坏位置、形成时间、修复必要性、实际费用和对应凭证，"
            "再用入住与退租时的照片、视频、验收记录和合同约定逐项核对；"
            "没有依据或明显超出合理修复费用的部分，可以明确表示不认可并"
            "要求返还。"
        )

    if packet.turn_intent == "stated_goal":
        goal = packet.current_goal or packet.topic_label
        return (
            f"可以把“{goal}”作为当前首要诉求。若还没有向对方正式提出，"
            "下一步通过可留痕渠道明确发送；如果已经提出，就根据对方的回复"
            "继续处理。"
        )
    if packet.turn_intent == "completed_action":
        return (
            "你已经完成了本轮提到的动作，下一步重点看对方是否回复、拒绝或"
            "已经受理；下面只列后续处理，不再重复同一步。"
        )
    if packet.turn_intent == "continue_case":
        return (
            "可以继续。当前先完成下面这一步并保留记录；如果其实已经做过，"
            "说明对方怎样回复，我会直接接着往下整理。"
        )
    if packet.turn_intent == "correction":
        return (
            f"按你刚说的“{message.strip()[:500]}”继续处理，其他未被更正的信息保留。"
        )
    topic_reply = _topic_local_direct_reply(packet)
    if topic_reply is not None:
        return topic_reply
    if packet.turn_intent == "question":
        return (
            f"关于“{packet.topic_label}”这件事，现有信息还不能直接确定最终"
            "结果，但可以先按下面的动作保全材料并推动对方书面回应。"
        )
    return (
        f"已记下这条情况，并按“{packet.topic_label}”继续整理。"
        "责任、金额和处理结果要等事实核对后再下结论，下面先给可以马上做的事。"
    )


def _topic_local_direct_reply(packet: GroundingPacket) -> str | None:
    message = packet.current_message
    if packet.topic_id == "education_minor_safety" and any(
        marker in message
        for marker in ("不处理", "不管", "没处理", "没有处理")
    ):
        return (
            "学校持续不处理时，不要只停留在口头催促。先书面要求学校立即"
            "采取保护措施、登记核查并明确负责人和反馈时间，保存送达与回复"
            "记录；仍无处理时，带上事件、伤情和沟通材料向属地教育主管部门"
            "反映。"
        )
    if packet.topic_id == "medical_service_dispute" and any(
        marker in message for marker in _MEDICAL_RECORD_MARKERS
    ):
        return (
            "口头解释不能替代对病历申请的正式处理。向医院病案管理部门或"
            "医务部门书面申请查阅、复制与本人诊疗有关的可提供材料并要求"
            "回执；如果拒绝或不书面答复，保存申请记录后向当地卫生健康主管"
            "部门咨询或投诉。"
        )
    if packet.topic_id == "privacy_reputation":
        if any(
            marker in message
            for marker in ("删除", "删掉", "停止发布", "停止传播")
        ):
            return (
                "可以先要求删除并停止继续传播。联系对方前先完整保存发布页面、"
                "账号、链接、时间和上下文，再通过可留痕方式发送删除要求；"
                "同时向平台举报并保存投诉编号，避免内容删除后反而缺少证据。"
            )
        if any(
            marker in message
            for marker in ("继续发", "还在发", "继续发布", "继续传播")
        ):
            return (
                "对方仍在继续发布时，先连续保存新增内容、账号、链接和时间，"
                "立即向平台投诉并要求限制传播、保存后台记录；再书面要求对方"
                "停止并删除。若出现威胁、跟踪或现实人身风险，及时报警。"
            )
    reply = _TOPIC_FALLBACK_DIRECT_REPLIES.get(packet.topic_id)
    if reply is not None:
        return reply
    if not packet.allowed_actions or not packet.evidence_targets:
        return None
    # 不复述用户原话，也不重复下方“接下来怎么做”的第一条。
    return (
        f"“{packet.topic_label}”这类问题的结果取决于几项关键事实。"
        "先按下面的步骤保全材料；还有没说到的关键情况，可以随时补充，我会据此调整判断。"
    )


def _has_context_anchor(text: str, packet: GroundingPacket) -> bool:
    normalized = normalize_visible_text(text)
    if not normalized:
        return False
    sources = (
        packet.current_message,
        packet.current_goal or "",
        packet.topic_label,
        packet.case_summary,
    )
    keywords: set[str] = set()
    for source in sources:
        compact = normalize_visible_text(source)
        for width in (2, 3, 4):
            keywords.update(
                compact[index : index + width]
                for index in range(max(0, len(compact) - width + 1))
            )
    if any(keyword and keyword in normalized for keyword in keywords):
        return True
    # Short spoken replies and their answers can share concepts without sharing
    # a character pair. Require two specific concepts; generic workflow words
    # such as "处理/核对/沟通" cannot supply this additional anchor.
    concepts = (
        r'照片|图片|视频|影像|实物证据|损坏证据',
        r'答应|同意|承诺|接受',
        r'赔钱|赔偿|赔款|支付|付款',
        r'授权|代表|代理|代为',
    )
    current = packet.current_message
    return sum(bool(re.search(pattern,current) and re.search(pattern,text)) for pattern in concepts) >= 2


PREVIEW_MAX_STATUTES = 4
PREVIEW_MAX_EVIDENCE = 5
PREVIEW_STATUTE_SUMMARY_CHARS = 120
PREVIEW_EVIDENCE_ITEM_CHARS = 120
PREVIEW_TOPIC_LABEL_CHARS = 60
PREVIEW_NOTICE = (
    "以下为本地法规库已核法条与规则整理的准备方向，完整答复仍在核对生成中。"
)
_GENERIC_PREVIEW_TOPICS = frozenset({
    "你描述的这件事",
    "你描述的这件事情",
    "你描述的这件事件",
    "一般咨询",
    "未知主题",
})


def _compact_preview_text(text: str, max_chars: int) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return ""
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"


@lru_cache(maxsize=1)
def _default_preview_topic_registry() -> Any:
    from app.agent.routing import TopicRegistry
    from app.playbooks.registry import PROJECT_ROOT, PlaybookRegistry

    playbooks = PlaybookRegistry.from_directory(PROJECT_ROOT / "app" / "playbooks")
    return TopicRegistry.from_playbooks(playbooks)


def _resolve_verified_preview_topic_label(
    packet: GroundingPacket,
    topic_registry: Any | None = None,
) -> str | None:
    """Resolve `topic_label` strictly from the local verified topic registry.

    Never reads or copies `packet.topic_label`, because unknown topics may
    store unreviewed model-extracted strings in `packet.topic_label`.
    """
    topic_id = packet.topic_id
    if not topic_id or topic_id == "unknown":
        return None
    registry = (
        topic_registry
        if topic_registry is not None
        else _default_preview_topic_registry()
    )
    try:
        topic = registry.get(topic_id)
    except LookupError:
        return None
    if getattr(topic, "coverage_mode", None) != packet.coverage_mode:
        return None
    label = getattr(topic, "label", None)
    if not isinstance(label, str):
        return None
    compact = _compact_preview_text(label, PREVIEW_TOPIC_LABEL_CHARS)
    if not compact or compact in _GENERIC_PREVIEW_TOPICS:
        return None
    return compact


def build_waiting_preview(
    packet: GroundingPacket,
    *,
    topic_registry: Any | None = None,
) -> dict[str, Any] | None:
    """Build a strictly deterministic waiting preview from verified local data.

    Security & review boundary:
    - Sources ONLY verified local statutes (`packet.verified_statutes`, built
      from `StatuteRecord`), deterministic rule/template evidence directions
      (`packet.evidence_targets`), and local verified `TopicRegistry` labels
      looked up strictly by `packet.topic_id` + matching `coverage_mode`.
    - Never reads `packet.topic_label`, `direct_answer`, `letter_draft`,
      `current_message`, `case_summary`, `confirmed_facts`, `review_sources`,
      `saved_drafts`, `formal_findings`, or any unreviewed LLM prose.
    """
    if packet.coverage_mode == "emergency_guidance":
        return None

    ordered_statutes = [
        *[
            statute
            for statute in packet.verified_statutes
            if statute.basis_scope == "case_specific"
        ],
        *[
            statute
            for statute in packet.verified_statutes
            if statute.basis_scope != "case_specific"
        ],
    ]
    statutes: list[dict[str, str]] = []
    seen_refs: set[str] = set()
    for statute in ordered_statutes:
        ref = _compact_preview_text(statute.statute_id, 120)
        if not ref or ref in seen_refs:
            continue
        law_name = _compact_preview_text(statute.law_name, 120)
        article_no = _compact_preview_text(statute.article_no, 60)
        summary = _compact_preview_text(
            statute.verified_text,
            PREVIEW_STATUTE_SUMMARY_CHARS,
        )
        if not (law_name and article_no and summary):
            continue
        seen_refs.add(ref)
        statutes.append(
            {
                "ref": ref,
                "law_name": law_name,
                "article_no": article_no,
                "summary": summary,
                "basis_scope": statute.basis_scope,
            }
        )
        if len(statutes) >= PREVIEW_MAX_STATUTES:
            break

    evidence_directions: list[str] = []
    seen_evidence: set[str] = set()
    for raw_item in packet.evidence_targets:
        item = _compact_preview_text(raw_item, PREVIEW_EVIDENCE_ITEM_CHARS)
        if not item or item in seen_evidence:
            continue
        seen_evidence.add(item)
        evidence_directions.append(item)
        if len(evidence_directions) >= PREVIEW_MAX_EVIDENCE:
            break

    if not statutes and not evidence_directions:
        return None

    topic_label = _resolve_verified_preview_topic_label(
        packet,
        topic_registry=topic_registry,
    )
    return {
        "kind": "deterministic_preview",
        "topic_label": topic_label,
        "coverage_mode": packet.coverage_mode,
        "statutes": statutes,
        "evidence_directions": evidence_directions,
        "notice": PREVIEW_NOTICE,
    }
