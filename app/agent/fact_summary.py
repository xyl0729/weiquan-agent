"""Curated, bounded case summary, not proof that user statements are verified."""
from decimal import Decimal
import math

from app.playbooks.schema import normalize_slot_value

LABELS = {
    'deposit_amount': '押金总额', 'withheld_amount': '扣款金额',
    'contract_has_deduction_term': '约定可扣', 'landlord_reason': '扣款理由',
    'repair_cost': '维修费用', 'lease_end_date': '租期结束日期',
    'charge_amount': '扣费金额', 'charge_date': '扣费日期',
    'purchase_amount': '购买金额', 'purchase_date': '购买日期',
    'received_date': '收货日期', 'claimed_amount': '主张金额',
    'dispute_date': '争议日期', 'remaining_amount': '剩余金额',
    'contract_amount': '合同金额', 'claim_amount': '诉请金额', 'filing_date': '起诉日期',
}
REASONS = {'no_reason':'未说明理由','normal_wear':'正常使用损耗','nail_holes':'钉孔','minor_scuff':'轻微划痕','real_damage':'实际损坏','unpaid_bill':'未付账单','early_exit':'提前退租','other':'其他理由'}

def summarize_case_facts(registry, scenario_id, facts):
    if not scenario_id:
        labels = {'counterparty': '相关方', 'harm': '争议情况', 'request': '当前诉求',
                  'amount': '涉及数额（按陈述）', 'evidence_status': '材料情况',
                  'event_time': '事件时间', 'location': '地点'}
        rows = []
        for key, label in labels.items():
            value = facts.get(key)
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                continue
            if isinstance(value, float) and not math.isfinite(value):
                continue
            text = str(value).strip()
            if text:
                rows.append({'key': key, 'label': label, 'value': text[:300]})
        return tuple(rows)
    try:
        playbook=registry.get(scenario_id)
    except (KeyError, LookupError):
        return ()
    rows=[]
    for slot in playbook.slots.all:
        if slot.name not in LABELS or slot.name not in facts or facts[slot.name] is None:
            continue
        try:
            value=normalize_slot_value(slot, facts[slot.name])
        except (TypeError, ValueError, OverflowError):
            continue
        if slot.type == 'number':
            amount = format(Decimal(str(value)), 'f')
            if '.' in amount:
                amount = amount.rstrip('0').rstrip('.')
            if len(amount) > 280:
                amount = str(Decimal(str(value)))
            text=f'{amount} 元'
        elif slot.type == 'date':
            text=value.isoformat() if hasattr(value,'isoformat') else str(value)
        elif slot.name == 'contract_has_deduction_term':
            text='是' if value else '否'
        elif slot.name == 'landlord_reason':
            text=REASONS.get(value)
            if text is None:
                continue
        else:
            continue
        rows.append({'key':slot.name,'label':LABELS[slot.name],'value':text})
    return tuple(rows[:20])
