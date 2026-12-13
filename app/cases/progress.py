"""Keep a person's work log distinct from model output and legal conclusions."""
from app.agent.errors import ConsultationConflictError, RequestInputError
from app.cases.progress_schemas import CaseActionsResponse
from app.cases.review import CaseReviewService


def active_plan(records):
    """Any topic/fact boundary invalidates the old plan until a new one exists."""
    current = None
    for record in records:
        response = record.turn.response
        kind = response.get('turn_kind')
        mode = (response.get('coverage') or {}).get('mode')
        if kind in {'fact_collection','new_case','emergency_guidance','unverified_guidance'} or mode in {'emergency_guidance','unverified_guidance'}:
            current = None
        elif response.get('plan'):
            current = record
    return current


def unavailable_reason(latest):
    if (latest.response.get('usage') or {}).get('model') == 'case-review-v1':
        return '案情已更新，尚未按新事实重新分析。请先在对话中发送需要继续解决的问题。'
    if latest.response.get('turn_kind') == 'emergency_guidance':
        return '当前请先按紧急避险建议保障安全，暂不使用旧方案的办理清单。'
    return '当前尚无适用的正式方案，请先在对话中说明问题或补充事实，再记录办理进度。'


class CaseProgressService:
    def __init__(self, history):
        self.history = history
        self.store = history.store
        self.review = CaseReviewService(history)

    def snapshot(self, session_id, *, owner_id):
        return self.review._snapshot(session_id,owner_id)

    def render_snapshot(self, session_id, owner_id, session, records):
        plan = active_plan(records)
        rows = []
        if plan is not None:
            saved = {row['order']:row for row in self.store.list_case_action_progress(
                session_id,owner_id=owner_id,plan_turn_id=plan.turn.id)}
            for order,text in enumerate(plan.turn.response['plan']['actions'],start=1):
                rows.append({'order':order,'text':text,**{k:v for k,v in saved.get(order,{}).items() if k!='order'}})
        return CaseActionsResponse(session_id=session_id,latest_turn_id=records[-1].turn.id,
            scenario_id=session.scenario_id if plan is not None else None,
            plan_turn_id=plan.turn.id if plan is not None else None,
            unavailable_reason=None if plan is not None else unavailable_reason(records[-1].turn),actions=rows)

    def read(self, session_id, *, owner_id):
        session, records = self.snapshot(session_id,owner_id=owner_id)
        return self.render_snapshot(session_id,owner_id,session,records)

    def apply(self, session_id, *, owner_id, payload):
        session, records = self.snapshot(session_id,owner_id=owner_id)
        plan = active_plan(records)
        if records[-1].turn.id != str(payload.expected_latest_turn_id) or plan is None or plan.turn.id != str(payload.plan_turn_id):
            raise ConsultationConflictError('当前方案或案情已经变化，请刷新核对后再保存办理记录')
        if payload.order > len(plan.turn.response['plan']['actions']):
            raise RequestInputError('该步骤不属于当前方案，不能保存办理记录')
        self.store.save_case_action_progress(session_id,owner_id=owner_id,plan_turn_id=plan.turn.id,
            order=payload.order,expected_latest_turn_id=str(payload.expected_latest_turn_id),
            expected_revision=payload.expected_revision,status=payload.status,notes=payload.notes)
        return self.read(session_id,owner_id=owner_id)
