"""Pure deterministic legal calculators with verified statute citations.

Zero LLM calls, zero AI quota consumption, transparent step-by-step arithmetic.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.jurisdiction.rules import JurisdictionRegistry
from app.tools.schemas import clean_text


LEGAL_DISCLAIMER = (
    "本计算结果仅依据现行国家法律、行政法规、司法解释及公开统计参考数据按确定性公式试算，"
    "仅供维权前估算与核对参考，不构成法律意见或对仲裁、诉讼结果的承诺；"
    "具体金额请结合证据、当地人社部门及受理法院最新公布标准核实。"
)

DEFAULT_LPR_1Y_PCT = 3.0
WORKDAYS_PER_MONTH = Decimal("21.75")
HOURS_PER_WORKDAY = Decimal("8")

_STATUTE_CATALOG: dict[str, dict[str, str]] = {
    "劳动合同法.第四十条": {
        "ref": "劳动合同法.第四十条",
        "law_name": "中华人民共和国劳动合同法",
        "article_no": "第四十条",
        "summary": "用人单位无过失性辞退未提前三十日书面通知的，可额外支付一个月工资作为代通知金（N+1）。",
    },
    "劳动合同法.第四十七条": {
        "ref": "劳动合同法.第四十七条",
        "law_name": "中华人民共和国劳动合同法",
        "article_no": "第四十七条",
        "summary": "经济补偿每满一年支付一个月工资，六个月以上不满一年按一年算，不满六个月付半个月；高薪超当地社平工资三倍的按三倍封顶且年限最高十二年。",
    },
    "劳动合同法.第八十二条": {
        "ref": "劳动合同法.第八十二条",
        "law_name": "中华人民共和国劳动合同法",
        "article_no": "第八十二条",
        "summary": "用工满一个月不满一年未订立书面劳动合同的，用人单位应当每月支付二倍工资（差额最多十一个月）。",
    },
    "劳动合同法.第八十七条": {
        "ref": "劳动合同法.第八十七条",
        "law_name": "中华人民共和国劳动合同法",
        "article_no": "第八十七条",
        "summary": "用人单位违法解除或终止劳动合同的，应当依照经济补偿标准的二倍支付赔偿金（2N）。",
    },
    "劳动法.第四十四条": {
        "ref": "劳动法.第四十四条",
        "law_name": "中华人民共和国劳动法",
        "article_no": "第四十四条",
        "summary": "工作日延长工作时间支付不低于150%、休息日加班不能补休支付不低于200%、法定休假日加班支付不低于300%的工资报酬。",
    },
    "职工带薪年休假条例.第五条": {
        "ref": "职工带薪年休假条例.第五条",
        "law_name": "职工带薪年休假条例",
        "article_no": "第五条",
        "summary": "对职工应休未休的年休假天数，单位应当按照该职工日工资收入的300%支付年休假工资报酬（含正常工作期间已发100%，另付200%差额）。",
    },
    "劳动争议调解仲裁法.第二十七条": {
        "ref": "劳动争议调解仲裁法.第二十七条",
        "law_name": "中华人民共和国劳动争议调解仲裁法",
        "article_no": "第二十七条",
        "summary": "劳动争议申请仲裁的时效期间为一年；劳动关系存续期间拖欠劳动报酬的，自劳动关系终止之日起一年内提出。",
    },
    "消费者权益保护法.第二十三条": {
        "ref": "消费者权益保护法.第二十三条",
        "law_name": "中华人民共和国消费者权益保护法",
        "article_no": "第二十三条",
        "summary": "耐用商品或者装饰装修等服务，消费者自接受之日起六个月内发现瑕疵发生争议的，由经营者承担有关瑕疵的举证责任。",
    },
    "消费者权益保护法.第二十五条": {
        "ref": "消费者权益保护法.第二十五条",
        "law_name": "中华人民共和国消费者权益保护法",
        "article_no": "第二十五条",
        "summary": "网络、电视、电话、邮购等方式销售商品，除法定例外情形外，消费者有权自收到商品之日起七日内无理由退货。",
    },
    "消费者权益保护法.第五十五条": {
        "ref": "消费者权益保护法.第五十五条",
        "law_name": "中华人民共和国消费者权益保护法",
        "article_no": "第五十五条",
        "summary": "经营者提供商品或者服务有欺诈行为的，应当增加赔偿购买价款或服务费用的三倍；增加赔偿金额不足五百元的，为五百元。",
    },
    "食品安全法.第一百四十八条": {
        "ref": "食品安全法.第一百四十八条",
        "law_name": "中华人民共和国食品安全法",
        "article_no": "第一百四十八条",
        "summary": "生产不符合食品安全标准的食品或者经营明知不符合标准的食品，消费者可要求价款十倍或者损失三倍的赔偿金，不足一千元为一千元（无害标签瑕疵除外）。",
    },
    "预付式消费司法解释.第十五条": {
        "ref": "预付式消费司法解释.第十五条",
        "law_name": "最高人民法院关于审理预付式消费民事纠纷案件适用法律若干问题的解释",
        "article_no": "第十五条",
        "summary": "预付式消费合同解除、无效或被撤销的，返还预付款本金应为预付款扣减已兑付商品或服务价款后的余额。",
    },
    "预付式消费司法解释.第十八条": {
        "ref": "预付式消费司法解释.第十八条",
        "law_name": "最高人民法院关于审理预付式消费民事纠纷案件适用法律若干问题的解释",
        "article_no": "第十八条",
        "summary": "非因消费者原因返还预付款的，已兑付商品或服务按折扣价计算；赠送消费金额的，按实付金额与实付金额加赠送金额之比的优惠比例折算。",
    },
    "预付式消费司法解释.第十九条": {
        "ref": "预付式消费司法解释.第十九条",
        "law_name": "最高人民法院关于审理预付式消费民事纠纷案件适用法律若干问题的解释",
        "article_no": "第十九条",
        "summary": "因消费者原因返还预付款的，已兑付商品或服务原则上按打折前原价计算（原价明显不合理且经营者不能提供交易记录的，可按市场价计）。",
    },
    "诉讼费用交纳办法.第十三条": {
        "ref": "诉讼费用交纳办法.第十三条",
        "law_name": "诉讼费用交纳办法",
        "article_no": "第十三条",
        "summary": "财产案件按诉讼请求金额分段超额累进交纳案件受理费；劳动争议案件每件交纳10元；非财产案件按定额及超额比例交纳。",
    },
    "诉讼费用交纳办法.第十五条": {
        "ref": "诉讼费用交纳办法.第十五条",
        "law_name": "诉讼费用交纳办法",
        "article_no": "第十五条",
        "summary": "以调解方式结案或者当事人申请撤诉的，减半交纳案件受理费。",
    },
    "诉讼费用交纳办法.第十六条": {
        "ref": "诉讼费用交纳办法.第十六条",
        "law_name": "诉讼费用交纳办法",
        "article_no": "第十六条",
        "summary": "适用简易程序审理的案件（含小额诉讼程序），减半交纳案件受理费。",
    },
    "民事诉讼法.第一百六十五条": {
        "ref": "民事诉讼法.第一百六十五条",
        "law_name": "中华人民共和国民事诉讼法",
        "article_no": "第一百六十五条",
        "summary": "简单金钱给付案件标的额在当地上年度就业人员年平均工资50%以下的适用小额诉讼（一审终审）；超过50%但在200%以下的，双方可约定适用。",
    },
    "民事诉讼法.第一百六十八条": {
        "ref": "民事诉讼法.第一百六十八条",
        "law_name": "中华人民共和国民事诉讼法",
        "article_no": "第一百六十八条",
        "summary": "小额诉讼案件应当在立案之日起两个月内审结；有特殊情况经本院院长批准的，可以延长一个月。",
    },
    "民法典.第一百八十八条": {
        "ref": "民法典.第一百八十八条",
        "law_name": "中华人民共和国民法典",
        "article_no": "第一百八十八条",
        "summary": "向人民法院请求保护民事权利的普通诉讼时效期间为三年，自权利人知道或者应当知道权利受到损害以及义务人之日起计算。",
    },
    "民法典.第五百八十五条": {
        "ref": "民法典.第五百八十五条",
        "law_name": "中华人民共和国民法典",
        "article_no": "第五百八十五条",
        "summary": "约定违约金低于造成损失的，可请求增加；过分高于造成损失的，可请求人民法院或仲裁机构适当减少。",
    },
    "民法典合同编通则解释.第六十五条": {
        "ref": "民法典合同编通则解释.第六十五条",
        "law_name": "最高人民法院关于适用《中华人民共和国民法典》合同编通则若干问题的解释",
        "article_no": "第六十五条",
        "summary": "约定的违约金超过造成损失的百分之三十的，人民法院一般可以认定为过分高于造成的损失。",
    },
}


def _to_dec(value: float | int | Decimal) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _round_yuan(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _legal_basis(refs: list[str]) -> list[dict[str, str]]:
    seen: set[str] = set()
    items: list[dict[str, str]] = []
    for ref in refs:
        if ref in seen:
            continue
        seen.add(ref)
        entry = _STATUTE_CATALOG.get(ref)
        if entry is not None:
            items.append(dict(entry))
    return items


def _clean_optional_jurisdiction(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = clean_text(value, multiline=False)
    return cleaned or None


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class LaborCalculatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_wage: float = Field(gt=0, le=10_000_000)
    work_years: float = Field(default=0.0, ge=0, le=60)
    work_months: float | None = Field(default=None, ge=0, le=720)
    termination_type: Literal["none", "n", "n_plus_1", "2n"] = "n"
    notice_month_wage: float | None = Field(default=None, gt=0, le=10_000_000)
    jurisdiction: str | None = Field(default=None, max_length=60)
    local_avg_monthly_wage: float | None = Field(
        default=None, gt=0, le=1_000_000
    )
    apply_three_times_cap: bool = True
    unwritten_contract_months: float = Field(default=0.0, ge=0, le=11)
    overtime_base_wage: float | None = Field(default=None, gt=0, le=10_000_000)
    weekday_overtime_hours: float = Field(default=0.0, ge=0, le=5000)
    weekend_overtime_hours: float = Field(default=0.0, ge=0, le=5000)
    holiday_overtime_hours: float = Field(default=0.0, ge=0, le=5000)
    unused_annual_leave_days: float = Field(default=0.0, ge=0, le=365)

    @field_validator("jurisdiction")
    @classmethod
    def _validate_jurisdiction(cls, value: str | None) -> str | None:
        return _clean_optional_jurisdiction(value)


class ConsumerCalculatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["consumer_fraud", "food_safety", "prepaid_refund"]
    purchase_amount: float | None = Field(default=None, gt=0, le=100_000_000)
    actual_loss: float = Field(default=0.0, ge=0, le=100_000_000)
    include_refund: bool = True
    # Prepaid card fields
    paid_amount: float | None = Field(default=None, gt=0, le=100_000_000)
    gift_amount: float = Field(default=0.0, ge=0, le=100_000_000)
    total_sessions: float | None = Field(default=None, gt=0, le=100_000)
    used_sessions: float | None = Field(default=None, ge=0, le=100_000)
    original_unit_price: float | None = Field(default=None, gt=0, le=10_000_000)
    used_original_value: float | None = Field(default=None, ge=0, le=100_000_000)
    used_discounted_value: float | None = Field(
        default=None, ge=0, le=100_000_000
    )
    fault_party: Literal["merchant", "consumer", "both"] = "both"

    @model_validator(mode="after")
    def _validate_mode_inputs(self) -> "ConsumerCalculatorRequest":
        if self.mode in {"consumer_fraud", "food_safety"}:
            if self.purchase_amount is None:
                raise ValueError("请填写商品或服务的购买价款 purchase_amount")
        else:
            if self.paid_amount is None:
                raise ValueError("预付卡退费试算请填写实际支付金额 paid_amount")
            has_sessions = (
                self.total_sessions is not None
                and self.used_sessions is not None
            )
            if has_sessions and self.used_sessions > self.total_sessions:  # type: ignore[operator]
                raise ValueError("已消费次数不能超过总次数")
            has_values = (
                self.used_original_value is not None
                or self.used_discounted_value is not None
            )
            if not has_sessions and not has_values:
                raise ValueError(
                    "预付卡退费试算请填写总次数与已用次数，或填写已消费的原价/折后金额"
                )
        return self


class LitigationFeeCalculatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_type: Literal[
        "property",
        "labor",
        "divorce",
        "personality_rights",
        "other_non_property",
    ] = "property"
    claim_amount: float = Field(default=0.0, ge=0, le=1_000_000_000)
    procedure: Literal[
        "ordinary",
        "summary",
        "small_claim",
        "mediation_or_withdrawal",
    ] = "ordinary"
    jurisdiction: str | None = Field(default=None, max_length=60)

    @field_validator("jurisdiction")
    @classmethod
    def _validate_jurisdiction(cls, value: str | None) -> str | None:
        return _clean_optional_jurisdiction(value)


class InterestDeadlineCalculatorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    principal_yuan: float | None = Field(default=None, gt=0, le=1_000_000_000)
    annual_rate_pct: float = Field(default=DEFAULT_LPR_1Y_PCT, ge=0, le=100)
    start_date: date | None = None
    end_date: date | None = None
    overdue_days: int | None = Field(default=None, ge=0, le=36_500)
    agreed_penalty_yuan: float | None = Field(
        default=None, ge=0, le=1_000_000_000
    )
    actual_loss_yuan: float | None = Field(
        default=None, ge=0, le=1_000_000_000
    )
    deadline_type: Literal[
        "none",
        "civil_general_3y",
        "labor_arbitration_1y",
        "online_return_7d",
        "durable_goods_defect_6m",
        "small_claim_trial_2m",
    ] = "none"
    event_date: date | None = None
    as_of_date: date | None = None

    @model_validator(mode="after")
    def _validate_inputs(self) -> "InterestDeadlineCalculatorRequest":
        has_interest = self.principal_yuan is not None
        has_penalty = self.agreed_penalty_yuan is not None
        has_deadline = self.deadline_type != "none"
        if not (has_interest or has_penalty or has_deadline):
            raise ValueError(
                "请至少填写逾期本金、约定违约金或法定时效倒计时中的一项"
            )
        if has_interest:
            if self.overdue_days is None and self.start_date is None:
                raise ValueError("计算逾期利息时请填写 overdue_days 或 start_date")
            if (
                self.start_date is not None
                and self.end_date is not None
                and self.end_date < self.start_date
            ):
                raise ValueError("截止计算日不能早于逾期起算日")
        if has_deadline and self.event_date is None:
            raise ValueError("计算法定时效倒计时请填写起算日期 event_date")
        return self


# ---------------------------------------------------------------------------
# 1. Labor Compensation Calculator
# ---------------------------------------------------------------------------


def _compute_statutory_n_months(total_months: Decimal) -> tuple[Decimal, str]:
    if total_months <= 0:
        return Decimal("0"), "工作年限为 0，折算月数 N = 0"
    full_years = int(total_months // Decimal("12"))
    remainder = total_months - Decimal(full_years) * Decimal("12")
    if remainder == 0:
        n_months = Decimal(full_years)
        rule = f"满 {full_years} 年，按 {n_months} 个月计算"
    elif remainder < Decimal("6"):
        n_months = Decimal(full_years) + Decimal("0.5")
        rule = f"{full_years} 年零 {float(remainder):g} 个月（余数不满6个月按0.5个月算），折算 N = {n_months}"
    else:
        n_months = Decimal(full_years + 1)
        rule = f"{full_years} 年零 {float(remainder):g} 个月（余数满6个月按1年算），折算 N = {n_months}"
    return n_months, rule


def calculate_labor_compensation(
    payload: LaborCalculatorRequest,
    registry: JurisdictionRegistry,
) -> dict[str, Any]:
    monthly_wage = _to_dec(payload.monthly_wage)
    total_months = (
        _to_dec(payload.work_months)
        if payload.work_months is not None
        else (_to_dec(payload.work_years) * Decimal("12")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    )
    raw_n, n_rule_desc = _compute_statutory_n_months(total_months)

    resolved_jurisdiction = (
        registry.resolve(payload.jurisdiction)
        if payload.jurisdiction
        else None
    )
    resolved_meta = (
        registry.get_metadata(resolved_jurisdiction.code)
        if resolved_jurisdiction is not None
        else None
    )
    avg_monthly_wage: Decimal | None = None
    avg_wage_source = ""
    if payload.local_avg_monthly_wage is not None:
        avg_monthly_wage = _to_dec(payload.local_avg_monthly_wage)
        avg_wage_source = "用户手动填写的当地社平月工资"
    elif (
        resolved_meta is not None
        and resolved_meta.average_monthly_wage_yuan is not None
    ):
        avg_monthly_wage = _to_dec(resolved_meta.average_monthly_wage_yuan)
        avg_wage_source = (
            f"{resolved_meta.name}{resolved_meta.as_of or ''}年度参考社平月工资"
            f"（约 {float(avg_monthly_wage):,.2f} 元/月）"
        )

    items: list[dict[str, Any]] = []
    refs: list[str] = []
    notes: list[str] = []
    total_dec = Decimal("0")

    # A. Severance / Damages (N / N+1 / 2N)
    severance_dec = Decimal("0")
    notice_dec = Decimal("0")
    cap_applied = False
    effective_wage = monthly_wage
    effective_n = raw_n
    three_times_wage: Decimal | None = None

    if payload.termination_type != "none":
        refs.append("劳动合同法.第四十七条")
        if avg_monthly_wage is not None:
            three_times_wage = (avg_monthly_wage * Decimal("3")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if (
                payload.apply_three_times_cap
                and monthly_wage > three_times_wage
            ):
                cap_applied = True
                effective_wage = three_times_wage
                effective_n = min(raw_n, Decimal("12"))
                notes.append(
                    f"月工资 {float(monthly_wage):,.2f} 元高于{avg_wage_source}的3倍"
                    f"（{float(three_times_wage):,.2f} 元），已依法按3倍基数封顶且补偿年限最高不超过12年。"
                )

        base_n_amount = (effective_wage * effective_n).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        steps = [
            f"工作月数折算：{n_rule_desc}",
            f"适用计发月工资基数：{float(effective_wage):,.2f} 元"
            + ("（已触发当地社平工资3倍封顶）" if cap_applied else ""),
            f"适用补偿年限系数：{effective_n:g} 个月"
            + ("（已触发高薪12年封顶）" if cap_applied and raw_n > Decimal("12") else ""),
        ]

        if payload.termination_type == "n":
            severance_dec = base_n_amount
            steps.append(
                f"经济补偿金 N = {float(effective_wage):,.2f} × {effective_n:g} = {float(severance_dec):,.2f} 元"
            )
            items.append(
                {
                    "key": "severance_n",
                    "label": "经济补偿金（N）",
                    "amount_yuan": _round_yuan(severance_dec),
                    "formula": "计发月工资基数 × N",
                    "steps": steps,
                    "legal_refs": ["劳动合同法.第四十七条"],
                    "note": "适用于协商一致（用人单位提出）、经济性裁员、被迫离职（欠薪/未缴社保）等法定支付经济补偿情形。",
                }
            )
        elif payload.termination_type == "n_plus_1":
            refs.append("劳动合同法.第四十条")
            notice_base = (
                _to_dec(payload.notice_month_wage)
                if payload.notice_month_wage is not None
                else monthly_wage
            )
            notice_dec = notice_base.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            severance_dec = base_n_amount + notice_dec
            steps.append(
                f"经济补偿金 N = {float(effective_wage):,.2f} × {effective_n:g} = {float(base_n_amount):,.2f} 元"
            )
            steps.append(
                f"代通知金（+1，不受3倍社平封顶限制）= {float(notice_dec):,.2f} 元"
            )
            steps.append(
                f"合计 N+1 = {float(base_n_amount):,.2f} + {float(notice_dec):,.2f} = {float(severance_dec):,.2f} 元"
            )
            items.append(
                {
                    "key": "severance_n_plus_1",
                    "label": "经济补偿金 + 代通知金（N+1）",
                    "amount_yuan": _round_yuan(severance_dec),
                    "formula": "计发月工资基数 × N + 解除前上月工资（代通知金）",
                    "steps": steps,
                    "legal_refs": ["劳动合同法.第四十条", "劳动合同法.第四十七条"],
                    "note": "仅在符合《劳动合同法》第40条三种无过失性辞退情形且未提前30日书面通知时适用“+1”代通知金。",
                }
            )
        else:  # 2n
            refs.append("劳动合同法.第八十七条")
            severance_dec = (base_n_amount * Decimal("2")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            steps.append(
                f"基础经济补偿 N = {float(effective_wage):,.2f} × {effective_n:g} = {float(base_n_amount):,.2f} 元"
            )
            steps.append(
                f"违法解除赔偿金 2N = {float(base_n_amount):,.2f} × 2 = {float(severance_dec):,.2f} 元"
            )
            items.append(
                {
                    "key": "damages_2n",
                    "label": "违法解除/终止赔偿金（2N）",
                    "amount_yuan": _round_yuan(severance_dec),
                    "formula": "2 × (计发月工资基数 × N)",
                    "steps": steps,
                    "legal_refs": ["劳动合同法.第四十七条", "劳动合同法.第八十七条"],
                    "note": "支付2N赔偿金后不再重复支付经济补偿金N；实务中请勿在未获补偿前签署“个人原因自愿离职”文件。",
                }
            )
        total_dec += severance_dec

    # B. Unwritten contract double wage difference (up to 11 months)
    double_wage_dec = Decimal("0")
    if payload.unwritten_contract_months > 0:
        refs.append("劳动合同法.第八十二条")
        months_dec = _to_dec(payload.unwritten_contract_months)
        double_wage_dec = (monthly_wage * months_dec).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        items.append(
            {
                "key": "unwritten_contract_double_wage",
                "label": "未签书面劳动合同二倍工资差额",
                "amount_yuan": _round_yuan(double_wage_dec),
                "formula": "月工资 × 未签合同应计月数（自用工满1个月起算，最高11个月）",
                "steps": [
                    f"未签书面劳动合同计发月数：{float(months_dec):g} 个月（法定上限 11 个月）",
                    f"另付1倍工资差额 = {float(monthly_wage):,.2f} × {float(months_dec):g} = {float(double_wage_dec):,.2f} 元",
                ],
                "legal_refs": ["劳动合同法.第八十二条"],
                "note": "正常出勤工资已发1倍，此处计算的是另行主张的1倍二倍工资差额；注意该项主张受1年劳动仲裁时效限制，部分地区逐月起算时效。",
            }
        )
        total_dec += double_wage_dec

    # C. Overtime pay
    overtime_dec = Decimal("0")
    has_overtime = (
        payload.weekday_overtime_hours > 0
        or payload.weekend_overtime_hours > 0
        or payload.holiday_overtime_hours > 0
    )
    if has_overtime:
        refs.append("劳动法.第四十四条")
        ot_base = (
            _to_dec(payload.overtime_base_wage)
            if payload.overtime_base_wage is not None
            else monthly_wage
        )
        hourly_rate = ot_base / WORKDAYS_PER_MONTH / HOURS_PER_WORKDAY
        wd_hours = _to_dec(payload.weekday_overtime_hours)
        we_hours = _to_dec(payload.weekend_overtime_hours)
        hd_hours = _to_dec(payload.holiday_overtime_hours)

        wd_pay = (hourly_rate * Decimal("1.5") * wd_hours).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        we_pay = (hourly_rate * Decimal("2.0") * we_hours).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        hd_pay = (hourly_rate * Decimal("3.0") * hd_hours).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        overtime_dec = wd_pay + we_pay + hd_pay
        ot_steps = [
            f"小时工资基数 = {float(ot_base):,.2f} ÷ 21.75 ÷ 8 ≈ {float(hourly_rate):,.4f} 元/小时",
        ]
        if wd_hours > 0:
            ot_steps.append(
                f"工作日延时加班（150%）：{float(hourly_rate):,.4f} × 1.5 × {float(wd_hours):g} 小时 = {float(wd_pay):,.2f} 元"
            )
        if we_hours > 0:
            ot_steps.append(
                f"休息日未补休加班（200%）：{float(hourly_rate):,.4f} × 2.0 × {float(we_hours):g} 小时 = {float(we_pay):,.2f} 元"
            )
        if hd_hours > 0:
            ot_steps.append(
                f"法定节假日加班（300%）：{float(hourly_rate):,.4f} × 3.0 × {float(hd_hours):g} 小时 = {float(hd_pay):,.2f} 元"
            )
        ot_steps.append(f"加班费合计 = {float(overtime_dec):,.2f} 元")
        items.append(
            {
                "key": "overtime_pay",
                "label": "加班费合计",
                "amount_yuan": _round_yuan(overtime_dec),
                "formula": "(加班基数 ÷ 21.75 ÷ 8) × (工作日小时×1.5 + 休息日小时×2 + 节假日小时×3)",
                "steps": ot_steps,
                "legal_refs": ["劳动法.第四十四条"],
                "note": "休息日加班若用人单位已依法安排同等时间补休则不再另付200%加班费；法定节假日加班不能以补休替代。",
            }
        )
        total_dec += overtime_dec

    # D. Unused paid annual leave (300% total = extra 200% difference)
    annual_leave_extra_dec = Decimal("0")
    if payload.unused_annual_leave_days > 0:
        refs.append("职工带薪年休假条例.第五条")
        days_dec = _to_dec(payload.unused_annual_leave_days)
        daily_rate = monthly_wage / WORKDAYS_PER_MONTH
        annual_leave_extra_dec = (
            daily_rate * Decimal("2.0") * days_dec
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_300_dec = (daily_rate * Decimal("3.0") * days_dec).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        items.append(
            {
                "key": "unused_annual_leave",
                "label": "未休带薪年休假折算差额（另付200%）",
                "amount_yuan": _round_yuan(annual_leave_extra_dec),
                "formula": "(月工资 ÷ 21.75) × 未休天数 × 200%（正常工资已含100%，合计300%）",
                "steps": [
                    f"日工资基数 = {float(monthly_wage):,.2f} ÷ 21.75 ≈ {float(daily_rate):,.2f} 元/天",
                    f"法定300%总额 = {float(daily_rate):,.2f} × 3 × {float(days_dec):g} 天 = {float(total_300_dec):,.2f} 元",
                    f"扣除正常出勤已发100%后，另行主张200%差额 = {float(annual_leave_extra_dec):,.2f} 元",
                ],
                "legal_refs": ["职工带薪年休假条例.第五条"],
                "note": "如系用人单位安排休假而劳动者本人书面提出不休的，用人单位可只支付正常工作期间工资收入。",
            }
        )
        total_dec += annual_leave_extra_dec

    if payload.jurisdiction and resolved_jurisdiction is None:
        notes.append(
            f"未在31省市配置中匹配到辖区“{payload.jurisdiction}”，未自动套用地方社平工资3倍封顶；如需封顶试算，请手动填写当地社平月工资。"
        )
    elif payload.apply_three_times_cap and avg_monthly_wage is None and payload.termination_type != "none":
        notes.append(
            "未选择地区且未填写当地社平月工资，当前按未封顶口径试算；高薪劳动者请补充所在省市或社平月工资以核对3倍封顶及12年上限。"
        )

    return {
        "calculator": "labor",
        "title": "劳动赔偿与工资报酬试算",
        "summary": {
            "total_yuan": _round_yuan(total_dec),
            "severance_yuan": _round_yuan(severance_dec),
            "notice_pay_yuan": _round_yuan(notice_dec),
            "double_wage_diff_yuan": _round_yuan(double_wage_dec),
            "overtime_yuan": _round_yuan(overtime_dec),
            "annual_leave_extra_yuan": _round_yuan(annual_leave_extra_dec),
            "statutory_n_months": float(raw_n),
            "effective_n_months": float(effective_n),
            "effective_wage_base_yuan": _round_yuan(effective_wage),
            "three_times_cap_applied": cap_applied,
            "three_times_cap_threshold_yuan": (
                _round_yuan(three_times_wage)
                if three_times_wage is not None
                else None
            ),
            "jurisdiction_code": (
                resolved_jurisdiction.code
                if resolved_jurisdiction is not None
                else None
            ),
            "jurisdiction_name": (
                resolved_jurisdiction.name
                if resolved_jurisdiction is not None
                else None
            ),
        },
        "items": items,
        "total_yuan": _round_yuan(total_dec),
        "legal_basis": _legal_basis(refs),
        "notes": notes,
        "disclaimer": LEGAL_DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# 2. Consumer / Food Safety / Prepaid Card Refund Calculator
# ---------------------------------------------------------------------------


def calculate_consumer_compensation(
    payload: ConsumerCalculatorRequest,
) -> dict[str, Any]:
    if payload.mode == "consumer_fraud":
        price = _to_dec(payload.purchase_amount or 0)
        raw_three_x = (price * Decimal("3")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        floor_applied = raw_three_x < Decimal("500")
        punitive = max(raw_three_x, Decimal("500.00"))
        refund = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if payload.include_refund else Decimal("0.00")
        total = refund + punitive

        steps = [
            f"购买价款/服务费用：{float(price):,.2f} 元",
            f"三倍增加赔偿 = {float(price):,.2f} × 3 = {float(raw_three_x):,.2f} 元"
            + ("（不足500元，依法保底按 500.00 元计算）" if floor_applied else ""),
        ]
        if payload.include_refund:
            steps.append(
                f"退一赔三合计 = 退还本金 {float(refund):,.2f} + 惩罚性赔偿 {float(punitive):,.2f} = {float(total):,.2f} 元"
            )
        return {
            "calculator": "consumer",
            "mode": "consumer_fraud",
            "title": "消费欺诈「退一赔三」试算",
            "summary": {
                "refund_yuan": _round_yuan(refund),
                "punitive_yuan": _round_yuan(punitive),
                "minimum_floor_applied": floor_applied,
                "total_yuan": _round_yuan(total),
            },
            "items": [
                {
                    "key": "refund_principal",
                    "label": "退还商品价款/服务费（退一）",
                    "amount_yuan": _round_yuan(refund),
                    "formula": "购买价款" if payload.include_refund else "未勾选退还本金",
                    "steps": [f"退还价款：{float(refund):,.2f} 元"],
                    "legal_refs": ["消费者权益保护法.第五十五条"],
                    "note": "需退货或解除合同后返还价款。",
                },
                {
                    "key": "fraud_punitive",
                    "label": "欺诈增加赔偿（赔三，保底500元）",
                    "amount_yuan": _round_yuan(punitive),
                    "formula": "max(购买价款 × 3, 500)",
                    "steps": steps,
                    "legal_refs": ["消费者权益保护法.第五十五条"],
                    "note": "适用前提是经营者存在故意告知虚假情况或隐瞒真实情况诱使消费的欺诈行为。",
                },
            ],
            "total_yuan": _round_yuan(total),
            "legal_basis": _legal_basis(["消费者权益保护法.第五十五条"]),
            "notes": [
                "普通商品质量瑕疵但经营者无欺诈故意的，一般适用退货、更换、修理及赔偿实际损失，不当然适用三倍赔偿。"
            ],
            "disclaimer": LEGAL_DISCLAIMER,
        }

    if payload.mode == "food_safety":
        price = _to_dec(payload.purchase_amount or 0)
        loss = _to_dec(payload.actual_loss).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        ten_x = (price * Decimal("10")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        three_x_loss = (loss * Decimal("3")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        basis_punitive = max(ten_x, three_x_loss)
        chosen_basis = (
            "loss_3x" if three_x_loss > ten_x else "price_10x"
        )
        floor_applied = basis_punitive < Decimal("1000")
        punitive = max(basis_punitive, Decimal("1000.00"))
        refund = (
            price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if payload.include_refund
            else Decimal("0.00")
        )
        total = refund + loss + punitive

        steps = [
            f"价款十倍 = {float(price):,.2f} × 10 = {float(ten_x):,.2f} 元",
        ]
        if loss > 0:
            steps.append(
                f"损失三倍 = {float(loss):,.2f} × 3 = {float(three_x_loss):,.2f} 元"
            )
            steps.append(
                f"按较高标准取 {'损失三倍' if chosen_basis == 'loss_3x' else '价款十倍'} = {float(basis_punitive):,.2f} 元"
            )
        if floor_applied:
            steps.append("增加赔偿金额不足1,000元，依法保底按 1,000.00 元计算")
        steps.append(
            f"主张总额 = 退还价款 {float(refund):,.2f} + 实际损失 {float(loss):,.2f} + 惩罚性赔偿 {float(punitive):,.2f} = {float(total):,.2f} 元"
        )

        return {
            "calculator": "consumer",
            "mode": "food_safety",
            "title": "食品安全「退一赔十」试算",
            "summary": {
                "refund_yuan": _round_yuan(refund),
                "actual_loss_yuan": _round_yuan(loss),
                "ten_times_price_yuan": _round_yuan(ten_x),
                "three_times_loss_yuan": _round_yuan(three_x_loss),
                "punitive_yuan": _round_yuan(punitive),
                "punitive_basis": chosen_basis,
                "minimum_floor_applied": floor_applied,
                "total_yuan": _round_yuan(total),
            },
            "items": [
                {
                    "key": "food_refund_and_loss",
                    "label": "退还食品价款及实际损失",
                    "amount_yuan": _round_yuan(refund + loss),
                    "formula": "食品价款 + 医疗费等实际损失",
                    "steps": [
                        f"退还食品价款：{float(refund):,.2f} 元",
                        f"实际损失（如医疗费等）：{float(loss):,.2f} 元",
                    ],
                    "legal_refs": ["食品安全法.第一百四十八条"],
                    "note": "如造成食物中毒或人身损害，请务必保存就诊病历、医疗票据、涉案食品及包装原物。",
                },
                {
                    "key": "food_punitive",
                    "label": "食品安全惩罚性赔偿（十倍价款/三倍损失，保底1000元）",
                    "amount_yuan": _round_yuan(punitive),
                    "formula": "max(食品价款 × 10, 实际损失 × 3, 1000)",
                    "steps": steps,
                    "legal_refs": ["食品安全法.第一百四十八条"],
                    "note": "仅标签、说明书存在不影响食品安全且不会对消费者造成误导的瑕疵的，不适用十倍赔偿。",
                },
            ],
            "total_yuan": _round_yuan(total),
            "legal_basis": _legal_basis(["食品安全法.第一百四十八条"]),
            "notes": [
                "向销售者主张十倍赔偿时，依法需满足“明知是不符合食品安全标准的食品”（如过期、变质、无中文标签、未履行进货查验义务等）；生产者适用严格责任。"
            ],
            "disclaimer": LEGAL_DISCLAIMER,
        }

    # Mode 3: Prepaid card refund (2025 SPC Prepaid Consumption Judicial Interpretation)
    paid = _to_dec(payload.paid_amount or 0)
    gift = _to_dec(payload.gift_amount)
    face_value = paid + gift
    discount_ratio = (
        paid / face_value if face_value > 0 else Decimal("1")
    )

    merchant_steps: list[str] = [f"消费者实际支付金额：{float(paid):,.2f} 元"]
    consumer_steps: list[str] = [f"消费者实际支付金额：{float(paid):,.2f} 元"]

    # 1. Merchant fault deduction (Article 18: discounted price / preference ratio)
    if payload.used_discounted_value is not None:
        merchant_deduction = _to_dec(payload.used_discounted_value)
        merchant_steps.append(
            f"按已消费折后价核减：{float(merchant_deduction):,.2f} 元"
        )
    elif payload.total_sessions is not None and payload.used_sessions is not None:
        total_s = _to_dec(payload.total_sessions)
        used_s = _to_dec(payload.used_sessions)
        discounted_unit = paid / total_s
        merchant_deduction = discounted_unit * used_s
        merchant_steps.append(
            f"折后单次价 = {float(paid):,.2f} ÷ {float(total_s):g} ≈ {float(discounted_unit):,.2f} 元/次"
        )
        merchant_steps.append(
            f"已消费核减 = {float(discounted_unit):,.2f} × {float(used_s):g} ≈ {float(merchant_deduction):,.2f} 元"
        )
    else:
        used_orig = _to_dec(payload.used_original_value or 0)
        if gift > 0:
            merchant_deduction = used_orig * discount_ratio
            merchant_steps.append(
                f"充值赠送优惠比例 = {float(paid):,.2f} ÷ ({float(paid):,.2f} + {float(gift):,.2f}) = {float(discount_ratio * Decimal('100')):.2f}%"
            )
            merchant_steps.append(
                f"按优惠比例核减 = {float(used_orig):,.2f} × {float(discount_ratio):.4f} ≈ {float(merchant_deduction):,.2f} 元"
            )
        else:
            merchant_deduction = used_orig
            merchant_steps.append(
                f"按已消费金额核减：{float(merchant_deduction):,.2f} 元"
            )

    merchant_deduction = merchant_deduction.quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    merchant_refund = max(Decimal("0.00"), paid - merchant_deduction)
    merchant_steps.append(
        f"商家原因应退余额 = max(0, {float(paid):,.2f} - {float(merchant_deduction):,.2f}) = {float(merchant_refund):,.2f} 元"
    )

    # 2. Consumer fault deduction (Article 19: original undiscounted price)
    if payload.used_original_value is not None:
        consumer_deduction = _to_dec(payload.used_original_value)
        consumer_steps.append(
            f"按已消费原价核减：{float(consumer_deduction):,.2f} 元"
        )
    elif (
        payload.used_sessions is not None
        and payload.original_unit_price is not None
    ):
        used_s = _to_dec(payload.used_sessions)
        orig_unit = _to_dec(payload.original_unit_price)
        consumer_deduction = used_s * orig_unit
        consumer_steps.append(
            f"按未打折单次原价核减 = {float(orig_unit):,.2f} × {float(used_s):g} = {float(consumer_deduction):,.2f} 元"
        )
    elif payload.used_discounted_value is not None and gift > 0 and discount_ratio > 0:
        used_disc = _to_dec(payload.used_discounted_value)
        consumer_deduction = used_disc / discount_ratio
        consumer_steps.append(
            f"按充值赠送比例还原原价核减 = {float(used_disc):,.2f} ÷ {float(discount_ratio):.4f} ≈ {float(consumer_deduction):,.2f} 元"
        )
    elif payload.total_sessions is not None and payload.used_sessions is not None:
        total_s = _to_dec(payload.total_sessions)
        used_s = _to_dec(payload.used_sessions)
        face_unit = face_value / total_s
        consumer_deduction = face_unit * used_s
        consumer_steps.append(
            f"未填单独原价时按卡面总额单价核减 = ({float(face_value):,.2f} ÷ {float(total_s):g}) × {float(used_s):g} ≈ {float(consumer_deduction):,.2f} 元"
        )
    else:
        consumer_deduction = merchant_deduction
        consumer_steps.append(
            f"未填单独原价时暂按已消费金额核减：{float(consumer_deduction):,.2f} 元"
        )

    consumer_deduction = consumer_deduction.quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    consumer_refund = max(Decimal("0.00"), paid - consumer_deduction)
    consumer_steps.append(
        f"消费者原因应退余额 = max(0, {float(paid):,.2f} - {float(consumer_deduction):,.2f}) = {float(consumer_refund):,.2f} 元"
    )

    selected_total = (
        consumer_refund
        if payload.fault_party == "consumer"
        else merchant_refund
    )
    items = [
        {
            "key": "prepaid_merchant_fault",
            "label": "口径一：商家原因退费（按折后价/优惠比例核减）",
            "amount_yuan": _round_yuan(merchant_refund),
            "formula": "实付金额 - 已消费折后价（或原价 × 实付/(实付+赠送)）",
            "steps": merchant_steps,
            "legal_refs": [
                "预付式消费司法解释.第十五条",
                "预付式消费司法解释.第十八条",
            ],
            "note": "适用于商家停业跑路、迁址造成明显不便、擅自降质缩水、未按约履约等非因消费者原因解除合同的情形。",
        },
        {
            "key": "prepaid_consumer_fault",
            "label": "口径二：消费者原因退费（按打折前原价核减）",
            "amount_yuan": _round_yuan(consumer_refund),
            "formula": "实付金额 - 已消费原价",
            "steps": consumer_steps,
            "legal_refs": [
                "预付式消费司法解释.第十五条",
                "预付式消费司法解释.第十九条",
            ],
            "note": "适用于消费者单方改变主意等自身原因解除合同；若商家虚标原价且不能提供原价交易记录的，可主张按市场价核减。",
        },
    ]

    return {
        "calculator": "consumer",
        "mode": "prepaid_refund",
        "title": "预付卡/储值卡余额退费双口径试算",
        "summary": {
            "paid_amount_yuan": _round_yuan(paid),
            "gift_amount_yuan": _round_yuan(gift),
            "discount_ratio": round(float(discount_ratio), 4),
            "merchant_fault_deduction_yuan": _round_yuan(merchant_deduction),
            "merchant_fault_refund_yuan": _round_yuan(merchant_refund),
            "consumer_fault_deduction_yuan": _round_yuan(consumer_deduction),
            "consumer_fault_refund_yuan": _round_yuan(consumer_refund),
            "selected_fault_party": payload.fault_party,
            "total_yuan": _round_yuan(selected_total),
        },
        "items": items,
        "total_yuan": _round_yuan(selected_total),
        "legal_basis": _legal_basis(
            [
                "预付式消费司法解释.第十五条",
                "预付式消费司法解释.第十八条",
                "预付式消费司法解释.第十九条",
            ]
        ),
        "notes": [
            "根据2025年预付式消费司法解释，经营者支付给销售/顾问的提成不属于可从退款中扣除的合理费用。",
            "合同中约定“概不退款”“过期作废”等不合理排除消费者退款权利的格式条款，依法可主张无效。",
        ],
        "disclaimer": LEGAL_DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# 3. Litigation Fee & 31-Province Small-Claim Threshold Calculator
# ---------------------------------------------------------------------------

_PROPERTY_FEE_BRACKETS: tuple[tuple[Decimal, Decimal | None, Decimal], ...] = (
    (Decimal("10000"), Decimal("100000"), Decimal("0.025")),
    (Decimal("100000"), Decimal("200000"), Decimal("0.020")),
    (Decimal("200000"), Decimal("500000"), Decimal("0.015")),
    (Decimal("500000"), Decimal("1000000"), Decimal("0.010")),
    (Decimal("1000000"), Decimal("2000000"), Decimal("0.009")),
    (Decimal("2000000"), Decimal("5000000"), Decimal("0.008")),
    (Decimal("5000000"), Decimal("10000000"), Decimal("0.007")),
    (Decimal("10000000"), Decimal("20000000"), Decimal("0.006")),
    (Decimal("20000000"), None, Decimal("0.005")),
)


def _compute_property_litigation_fee(
    amount: Decimal,
) -> tuple[Decimal, list[str]]:
    if amount <= Decimal("10000"):
        return (
            Decimal("50.00"),
            [f"标的额 {float(amount):,.2f} 元（不超过1万元）：每件 50.00 元"],
        )
    total = Decimal("50.00")
    steps = ["1万元及以下部分：50.00 元"]
    for lower, upper, rate in _PROPERTY_FEE_BRACKETS:
        if amount <= lower:
            break
        slice_top = amount if upper is None else min(amount, upper)
        slice_amount = slice_top - lower
        slice_fee = (slice_amount * rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        total += slice_fee
        upper_label = f"{int(upper // 10000)}万" if upper is not None else "以上"
        steps.append(
            f"超过{int(lower // 10000)}万至{upper_label}部分：{float(slice_amount):,.2f} × {float(rate * 100):g}% = {float(slice_fee):,.2f} 元"
        )
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), steps


def calculate_litigation_fee(
    payload: LitigationFeeCalculatorRequest,
    registry: JurisdictionRegistry,
) -> dict[str, Any]:
    amount = _to_dec(payload.claim_amount)
    refs = ["诉讼费用交纳办法.第十三条"]
    notes: list[str] = []
    fee_min: Decimal
    fee_max: Decimal
    steps: list[str]
    case_label: str

    if payload.case_type == "property":
        case_label = "财产案件"
        full_fee, steps = _compute_property_litigation_fee(amount)
        fee_min = full_fee
        fee_max = full_fee
    elif payload.case_type == "labor":
        case_label = "劳动争议案件"
        fee_min = Decimal("10.00")
        fee_max = Decimal("10.00")
        steps = ["劳动争议案件每件固定交纳案件受理费 10.00 元（劳动仲裁阶段免费）。"]
    elif payload.case_type == "divorce":
        case_label = "离婚案件"
        extra = Decimal("0.00")
        steps = ["基础受理费：每件 50.00 元至 300.00 元"]
        if amount > Decimal("200000"):
            over = amount - Decimal("200000")
            extra = (over * Decimal("0.005")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            steps.append(
                f"涉及财产分割超过20万元部分：{float(over):,.2f} × 0.5% = {float(extra):,.2f} 元"
            )
        else:
            steps.append("涉及财产总额不超过20万元的，不另行交纳。")
        fee_min = Decimal("50.00") + extra
        fee_max = Decimal("300.00") + extra
    elif payload.case_type == "personality_rights":
        case_label = "侵害人格权案件"
        extra = Decimal("0.00")
        steps = ["基础受理费：每件 100.00 元至 500.00 元"]
        if amount > Decimal("50000"):
            tier1 = min(amount, Decimal("100000")) - Decimal("50000")
            fee1 = (tier1 * Decimal("0.01")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            extra += fee1
            steps.append(
                f"损害赔偿超过5万至10万元部分：{float(tier1):,.2f} × 1% = {float(fee1):,.2f} 元"
            )
        if amount > Decimal("100000"):
            tier2 = amount - Decimal("100000")
            fee2 = (tier2 * Decimal("0.005")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            extra += fee2
            steps.append(
                f"损害赔偿超过10万元部分：{float(tier2):,.2f} × 0.5% = {float(fee2):,.2f} 元"
            )
        fee_min = Decimal("100.00") + extra
        fee_max = Decimal("500.00") + extra
    else:
        case_label = "其他非财产案件"
        fee_min = Decimal("50.00")
        fee_max = Decimal("100.00")
        steps = ["其他非财产案件每件交纳 50.00 元至 100.00 元。"]

    is_half = payload.procedure in {
        "summary",
        "small_claim",
        "mediation_or_withdrawal",
    }
    if payload.procedure == "mediation_or_withdrawal":
        refs.append("诉讼费用交纳办法.第十五条")
        reduction_label = "调解结案/撤诉减半交纳"
    elif payload.procedure in {"summary", "small_claim"}:
        refs.append("诉讼费用交纳办法.第十六条")
        reduction_label = (
            "小额诉讼程序（属简易程序范畴）减半交纳"
            if payload.procedure == "small_claim"
            else "简易程序减半交纳"
        )
    else:
        reduction_label = "普通程序全额交纳"

    half_min = (fee_min / Decimal("2")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    half_max = (fee_max / Decimal("2")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    payable_min = half_min if is_half else fee_min
    payable_max = half_max if is_half else fee_max

    if is_half:
        if payable_min == payable_max:
            steps.append(
                f"{reduction_label}：{float(fee_min):,.2f} ÷ 2 = {float(payable_min):,.2f} 元"
            )
        else:
            steps.append(
                f"{reduction_label}：{float(payable_min):,.2f} 元至 {float(payable_max):,.2f} 元"
            )

    items: list[dict[str, Any]] = [
        {
            "key": "litigation_fee",
            "label": f"{case_label}受理费（{reduction_label}）",
            "amount_yuan": _round_yuan(payable_min),
            "amount_max_yuan": _round_yuan(payable_max),
            "formula": "《诉讼费用交纳办法》第13条标准"
            + (" × 50%" if is_half else ""),
            "steps": steps,
            "legal_refs": list(refs),
            "note": "案件受理费一般由原告预交，最终原则上由败诉方负担，部分胜诉按比例分担。",
        }
    ]

    # Small-claim threshold linkage
    small_claim_info: dict[str, Any] | None = None
    if payload.jurisdiction:
        resolved = registry.resolve(payload.jurisdiction)
        if resolved is None:
            notes.append(
                f"未在31省市配置中匹配到辖区“{payload.jurisdiction}”，无法判断当地小额诉讼门槛。"
            )
        elif resolved.small_claim_threshold_yuan is None:
            notes.append(
                "已选择全国性规则（CN），如需判断小额诉讼金额上限，请选择具体省/自治区/直辖市或主要城市。"
            )
        else:
            refs.append("民事诉讼法.第一百六十五条")
            meta = registry.get_metadata(resolved.code)
            mandatory_max = _to_dec(resolved.small_claim_threshold_yuan)
            agreed_max = _to_dec(
                meta.agreed_small_claim_max_yuan
                if meta is not None and meta.agreed_small_claim_max_yuan is not None
                else resolved.small_claim_threshold_yuan * 4.0
            )
            if payload.case_type != "property":
                eligibility = "case_type_check_required"
                verdict_text = (
                    f"{resolved.name}小额诉讼法定上限约 {float(mandatory_max):,.0f} 元"
                    f"（约定上限约 {float(agreed_max):,.0f} 元），"
                    "但小额诉讼仅适用于简单金钱给付案件，人身关系、确权等法定排除案件不适用。"
                )
            elif amount <= mandatory_max:
                eligibility = "mandatory_eligible"
                verdict_text = (
                    f"标的额 {float(amount):,.2f} 元未超过{resolved.name}小额诉讼法定上限"
                    f"（约 {float(mandatory_max):,.0f} 元，50%标准），"
                    "若属于事实清楚、权利义务明确、争议不大的简单金钱给付案件且无排除情形，适用小额诉讼程序（一审终审，诉讼费减半）。"
                )
            elif amount <= agreed_max:
                eligibility = "agreed_eligible"
                verdict_text = (
                    f"标的额 {float(amount):,.2f} 元超过{resolved.name}50%法定上限"
                    f"（约 {float(mandatory_max):,.0f} 元），但在200%约定适用区间内"
                    f"（约 {float(agreed_max):,.0f} 元以内），"
                    "双方当事人可以书面约定适用小额诉讼程序；未约定的适用简易程序或普通程序。"
                )
            else:
                eligibility = "exceeds_small_claim"
                verdict_text = (
                    f"标的额 {float(amount):,.2f} 元已超过{resolved.name}上年度就业人员年平均工资200%上限"
                    f"（约 {float(agreed_max):,.0f} 元），不适用小额诉讼程序。"
                )

            small_claim_info = {
                "jurisdiction_code": resolved.code,
                "jurisdiction_name": resolved.name,
                "as_of": meta.as_of if meta else None,
                "mandatory_threshold_yuan": _round_yuan(mandatory_max),
                "agreed_threshold_max_yuan": _round_yuan(agreed_max),
                "eligibility": eligibility,
                "message": verdict_text,
                "source_note": meta.source_note if meta else "",
            }
            items.append(
                {
                    "key": "small_claim_threshold",
                    "label": f"{resolved.name}小额诉讼金额门槛判断",
                    "amount_yuan": _round_yuan(mandatory_max),
                    "formula": "法定适用 ≤ 50% 上年度就业人员年平均工资；双方约定适用 50%–200%",
                    "steps": [
                        f"法定适用上限（50%）：约 {float(mandatory_max):,.0f} 元",
                        f"双方约定适用区间（50%–200%）：约 {float(mandatory_max):,.0f} 元 ～ {float(agreed_max):,.0f} 元",
                        f"当前标的额判断：{verdict_text}",
                    ],
                    "legal_refs": ["民事诉讼法.第一百六十五条"],
                    "note": "小额诉讼实行一审终审，通常2个月内审结；涉外、鉴定、反诉、人身关系、确权等案件法定排除适用。",
                }
            )

    return {
        "calculator": "litigation_fee",
        "title": "诉讼费与小额诉讼门槛试算",
        "summary": {
            "case_type": payload.case_type,
            "procedure": payload.procedure,
            "claim_amount_yuan": _round_yuan(amount),
            "full_fee_yuan": _round_yuan(fee_min),
            "full_fee_max_yuan": _round_yuan(fee_max),
            "half_fee_yuan": _round_yuan(half_min),
            "half_fee_max_yuan": _round_yuan(half_max),
            "payable_fee_yuan": _round_yuan(payable_min),
            "payable_fee_max_yuan": _round_yuan(payable_max),
            "is_half_reduction": is_half,
            "small_claim": small_claim_info,
        },
        "items": items,
        "total_yuan": _round_yuan(payable_min),
        "legal_basis": _legal_basis(refs),
        "notes": notes,
        "disclaimer": LEGAL_DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# 4. Overdue Interest / Penalty & Statutory Deadline Countdown Calculator
# ---------------------------------------------------------------------------

_DEADLINE_SPECS: dict[str, dict[str, Any]] = {
    "civil_general_3y": {
        "label": "普通民事诉讼时效（3年）",
        "unit": "years",
        "amount": 3,
        "legal_ref": "民法典.第一百八十八条",
        "note": "自知道或应当知道权利受损及义务人之日起算；主张权利、对方同意履行或起诉可引起时效中断重新计算。",
    },
    "labor_arbitration_1y": {
        "label": "劳动争议仲裁申请时效（1年）",
        "unit": "years",
        "amount": 1,
        "legal_ref": "劳动争议调解仲裁法.第二十七条",
        "note": "劳动关系存续期间因拖欠劳动报酬发生争议的，不受1年限制，但应自劳动关系终止之日起1年内提出。",
    },
    "online_return_7d": {
        "label": "网购七日无理由退货期（7天）",
        "unit": "days",
        "amount": 7,
        "legal_ref": "消费者权益保护法.第二十五条",
        "note": "自签收商品次日起计算7日；定作商品、鲜活易腐、拆封数字化商品及拆封影响完好的特定商品除外。",
    },
    "durable_goods_defect_6m": {
        "label": "耐用商品/装修瑕疵举证责任倒置期（6个月）",
        "unit": "months",
        "amount": 6,
        "legal_ref": "消费者权益保护法.第二十三条",
        "note": "机动车、计算机、家电、装饰装修等自接受之日起6个月内发现瑕疵发生争议的，由经营者承担举证责任。",
    },
    "small_claim_trial_2m": {
        "label": "小额诉讼程序审理期限（2个月）",
        "unit": "months",
        "amount": 2,
        "legal_ref": "民事诉讼法.第一百六十八条",
        "note": "自立案之日起计算通常为2个月；有特殊情况经本院院长批准的，可延长1个月。",
    },
}


def calculate_interest_and_deadline(
    payload: InterestDeadlineCalculatorRequest,
    *,
    today: date | None = None,
) -> dict[str, Any]:
    current_day = payload.as_of_date or today or date.today()
    items: list[dict[str, Any]] = []
    refs: list[str] = []
    notes: list[str] = []
    summary: dict[str, Any] = {}

    interest_yuan: float | None = None
    overdue_days: int | None = None
    if payload.principal_yuan is not None:
        principal = _to_dec(payload.principal_yuan)
        rate_pct = _to_dec(payload.annual_rate_pct)
        if payload.overdue_days is not None:
            overdue_days = payload.overdue_days
            days_note = f"按指定逾期天数 {overdue_days} 天计算"
        else:
            calc_end = payload.end_date or current_day
            assert payload.start_date is not None
            overdue_days = max(0, (calc_end - payload.start_date).days)
            days_note = f"自 {payload.start_date.isoformat()} 至 {calc_end.isoformat()} 共 {overdue_days} 天"

        interest_dec = (
            principal
            * (rate_pct / Decimal("100"))
            * Decimal(overdue_days)
            / Decimal("365")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        interest_yuan = _round_yuan(interest_dec)
        total_with_principal = _round_yuan(principal + interest_dec)
        summary.update(
            {
                "principal_yuan": _round_yuan(principal),
                "annual_rate_pct": float(rate_pct),
                "overdue_days": overdue_days,
                "interest_yuan": interest_yuan,
                "principal_plus_interest_yuan": total_with_principal,
            }
        )
        items.append(
            {
                "key": "overdue_interest",
                "label": "逾期利息试算（LPR/约定年利率）",
                "amount_yuan": interest_yuan,
                "formula": "本金 × 年利率 × 逾期天数 ÷ 365",
                "steps": [
                    f"逾期本金：{float(principal):,.2f} 元",
                    f"适用年利率：{float(rate_pct):g}%（默认参考最新1年期LPR约{DEFAULT_LPR_1Y_PCT:g}%，可按合同或最新公布LPR调整）",
                    days_note,
                    f"逾期利息 = {float(principal):,.2f} × {float(rate_pct):g}% × {overdue_days} ÷ 365 = {interest_yuan:,.2f} 元",
                    f"本息合计 = {total_with_principal:,.2f} 元",
                ],
                "legal_refs": ["民法典.第五百八十五条"],
                "note": "无合同约定时，司法实践通常参考全国银行间同业拆借中心公布的一年期贷款市场报价利率（LPR）或在此基础上浮30%–50%计算逾期付款损失。",
            }
        )
        refs.append("民法典.第五百八十五条")

    if payload.agreed_penalty_yuan is not None:
        refs.extend(["民法典.第五百八十五条", "民法典合同编通则解释.第六十五条"])
        penalty = _to_dec(payload.agreed_penalty_yuan)
        loss_base = (
            _to_dec(payload.actual_loss_yuan)
            if payload.actual_loss_yuan is not None
            else (_to_dec(interest_yuan) if interest_yuan is not None else None)
        )
        penalty_steps = [f"合同约定违约金：{float(penalty):,.2f} 元"]
        excessive_risk = False
        low_notice = False
        threshold_30_yuan: float | None = None
        if loss_base is not None:
            threshold_30 = (loss_base * Decimal("1.30")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            threshold_30_yuan = _round_yuan(threshold_30)
            penalty_steps.append(
                f"对照实际损失基准：{float(loss_base):,.2f} 元（30%上浮参考线 = {float(threshold_30):,.2f} 元）"
            )
            if penalty > threshold_30:
                excessive_risk = True
                penalty_steps.append(
                    f"风险提示：约定违约金超出损失30%参考线 {float(penalty - threshold_30):,.2f} 元，"
                    "违约方依法可请求法院或仲裁机构适当调减。"
                )
                notes.append(
                    "违约金30%红线提示：约定的违约金超过造成损失的30%的，法院一般可以认定为过分高于造成的损失并酌情调减。"
                )
            elif penalty < loss_base:
                low_notice = True
                penalty_steps.append(
                    f"提示：约定违约金低于实际损失 {float(loss_base - penalty):,.2f} 元，守约方可根据《民法典》第585条请求增加。"
                )
            else:
                penalty_steps.append(
                    "当前约定违约金处于实际损失的100%–130%区间内，一般不易被认定为过分高于损失。"
                )
        else:
            penalty_steps.append(
                "未填写实际损失或逾期利息基准，无法测算30%上浮风险线；请补充实际损失金额进行核对。"
            )
        summary.update(
            {
                "agreed_penalty_yuan": _round_yuan(penalty),
                "actual_loss_base_yuan": (
                    _round_yuan(loss_base) if loss_base is not None else None
                ),
                "penalty_30pct_threshold_yuan": threshold_30_yuan,
                "penalty_excessive_risk": excessive_risk,
                "penalty_below_loss": low_notice,
            }
        )
        items.append(
            {
                "key": "liquidated_damages_check",
                "label": "违约金与30%上浮风险核对",
                "amount_yuan": _round_yuan(penalty),
                "formula": "实际损失 × 130%（《民法典合同编通则解释》第65条调减参考红线）",
                "steps": penalty_steps,
                "legal_refs": [
                    "民法典.第五百八十五条",
                    "民法典合同编通则解释.第六十五条",
                ],
                "note": "法院调整违约金时会以实际损失为基础，兼顾合同履行程度、过错及预期利益综合衡量，并非机械按30%一刀切。",
            }
        )

    if payload.deadline_type != "none" and payload.event_date is not None:
        spec = _DEADLINE_SPECS[payload.deadline_type]
        refs.append(spec["legal_ref"])
        start = payload.event_date
        if spec["unit"] == "days":
            deadline = start + relativedelta(days=spec["amount"])
        elif spec["unit"] == "months":
            deadline = start + relativedelta(months=spec["amount"])
        else:
            deadline = start + relativedelta(years=spec["amount"])

        remaining_days = (deadline - current_day).days
        if remaining_days < 0:
            status = "expired"
            status_label = f"已届满（超期 {abs(remaining_days)} 天）"
        elif remaining_days == 0:
            status = "due_today"
            status_label = "今日届满（请立即采取书面留痕/立案/申请措施）"
        elif remaining_days <= 15:
            status = "urgent"
            status_label = f"临近届满（仅剩 {remaining_days} 天）"
        else:
            status = "active"
            status_label = f"在有效期内（剩余 {remaining_days} 天）"

        summary["deadline"] = {
            "deadline_type": payload.deadline_type,
            "label": spec["label"],
            "event_date": start.isoformat(),
            "as_of_date": current_day.isoformat(),
            "deadline_date": deadline.isoformat(),
            "remaining_days": remaining_days,
            "status": status,
            "status_label": status_label,
        }
        items.append(
            {
                "key": "statutory_deadline",
                "label": spec["label"],
                "amount_yuan": None,
                "formula": f"起算日 {start.isoformat()} + {spec['amount']} {spec['unit']}",
                "steps": [
                    f"起算日期：{start.isoformat()}",
                    f"核对基准日：{current_day.isoformat()}",
                    f"参考截止日期：{deadline.isoformat()}",
                    f"当前状态：{status_label}",
                ],
                "legal_refs": [spec["legal_ref"]],
                "note": spec["note"],
            }
        )

    return {
        "calculator": "interest_deadline",
        "title": "逾期利息、违约金风险与法定时效试算",
        "summary": summary,
        "items": items,
        "total_yuan": interest_yuan,
        "legal_basis": _legal_basis(refs),
        "notes": notes,
        "disclaimer": LEGAL_DISCLAIMER,
    }


def list_calculator_jurisdictions(
    registry: JurisdictionRegistry,
) -> dict[str, Any]:
    items = registry.list_provincial_jurisdictions()
    return {
        "version": registry.bundle.version,
        "default_code": registry.bundle.default_code,
        "count": len(items),
        "items": items,
        "notice": (
            "本列表收录中国内地31个省、自治区、直辖市小额诉讼金额参考上限"
            "（按上年度就业人员年平均工资50%测算，50%–200%可双方约定适用）及社平工资参考，"
            "具体标准以受理法院与当地统计/人社部门最新公告为准。"
        ),
    }
