"""Keep personal drafts and historical copies separate from the active plan."""
from app.agent.errors import ConsultationConflictError,SessionNotFoundError
from app.cases.progress import active_plan
from app.cases.review import CaseReviewService
from app.cases.letter_schemas import LetterResponse,LetterDraft,SavedLetter


def _current_letter_record(records):
    latest = records[-1]
    if (latest.turn.response.get('turn_kind') == 'unverified_guidance'
            and ((latest.turn.response.get('guidance') or {}).get('communication_guide') or {}).get('message')):
        return latest
    return active_plan(records)


class LetterDraftService:
    def __init__(self,history):
        self.history=history;self.store=history.store;self.review=CaseReviewService(history)

    def read(self,session_id,*,owner_id,plan_turn_id=None):
        session,records=self.review._snapshot(session_id,owner_id)
        return self.render(session_id,owner_id,session,records,plan_turn_id)

    def render(self,sid,owner,session,records,selected=None):
        active=_current_letter_record(records);active_id=active.turn.id if active else None
        plan_id=str(selected) if selected else active_id
        saved=self.store.get_letter_draft(sid,owner_id=owner,plan_turn_id=plan_id) if plan_id else None
        historical=bool(plan_id and plan_id!=active_id)
        record=next((r for r in records if r.turn.id==plan_id),None)
        if selected and (record is None or (historical and saved is None)):
            raise SessionNotFoundError()
        source=(record.turn.response.get('plan') or record.turn.response.get('guidance') or {}) if record else {}
        text=source.get('communication_text') or (source.get('communication_guide') or {}).get('message') or None
        draft={k:saved[k] for k in ('title','body','revision','updated_at')} if saved else (
            dict(title='沟通文字' if record and not record.turn.response.get('plan') else '协商沟通函',body=text,revision=0,updated_at=None) if active_id and text else None)
        reason=('历史草稿，尚未按新案情核对；仅供查看，不可保存为当前方案。' if historical else
                '当前尚无适用的协商文书，请先补充或重新分析案情。' if draft is None else None)
        summaries=[dict(**row,is_current=row['plan_turn_id']==active_id) for row in self.store.list_letter_drafts(sid,owner_id=owner)]
        return LetterResponse(session_id=sid,latest_turn_id=records[-1].turn.id,
            active_plan_turn_id=active_id,plan_turn_id=plan_id,is_current=bool(plan_id and plan_id==active_id),
            unavailable_reason=reason,source_text=text,
            required_before_send=(source.get('communication_guide') or {}).get('required_before_send') or [],
            draft=draft,saved_drafts=summaries)

    def save(self,session_id,*,owner_id,payload):
        session,records=self.review._snapshot(session_id,owner_id)
        active=_current_letter_record(records)
        if active is None or active.turn.id!=str(payload.plan_turn_id) or records[-1].turn.id!=str(payload.expected_latest_turn_id):
            raise ConsultationConflictError('文书对应的方案或案情已更新，请刷新核对后再保存')
        response=self.render(session_id,owner_id,session,records)
        saved=self.store.save_letter_draft(session_id,owner_id=owner_id,
            plan_turn_id=str(payload.plan_turn_id),expected_latest_turn_id=str(payload.expected_latest_turn_id),
            expected_revision=payload.expected_revision,title=payload.title,body=payload.body)
        # A committed save is acknowledged directly. A subsequent GET failure must
        # never turn a successful write into an apparent failed save.
        response.draft=LetterDraft.model_validate(saved)
        response.saved_drafts=[SavedLetter.model_validate(dict(saved,is_current=True)),
            *(r for r in response.saved_drafts if r.plan_turn_id!=str(payload.plan_turn_id))][:100]
        return response
