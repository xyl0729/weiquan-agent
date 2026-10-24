"""CAS storage for owner/session/plan-scoped editable letters."""
from sqlalchemy import select,update
from app.agent.errors import ConsultationConflictError
from app.cases.letter_schemas import letter_text
from app.db.case_progress import _id
from app.db.tables import case_letter_drafts,consultation_turns

SQLITE_LETTER_SCHEMA="""
CREATE TABLE IF NOT EXISTS case_letter_drafts (
 owner_id TEXT NOT NULL, session_id TEXT NOT NULL, plan_turn_id TEXT NOT NULL,
 title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 80),
 body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 12000),
 revision INTEGER NOT NULL CHECK(revision>=1), updated_at TEXT NOT NULL,
 PRIMARY KEY(owner_id,session_id,plan_turn_id),
 FOREIGN KEY(owner_id,session_id) REFERENCES sessions(owner_id,id) ON DELETE CASCADE,
 FOREIGN KEY(owner_id,session_id,plan_turn_id) REFERENCES turns(owner_id,session_id,id) ON DELETE CASCADE
);
"""


def _public(row):
    return {key:row[key] for key in ('plan_turn_id','title','body','revision','updated_at')}


def _check(latest,expected,row,revision):
    if latest!=_id(expected) or (row['revision'] if row else 0)!=revision:
        raise ConsultationConflictError('文书或案情已更新，请刷新核对后再保存草稿')


class SQLiteLetterDraftMixin:
    def list_letter_drafts(self,session_id,*,owner_id):
        sid,owner=_id(session_id),_id(owner_id)
        with self.transaction() as c:
            self._require_active(c,sid,owner,self._utc(None))
            rows=c.execute('SELECT plan_turn_id,title,revision,updated_at FROM case_letter_drafts WHERE owner_id=? AND session_id=? ORDER BY updated_at DESC,plan_turn_id DESC LIMIT 100',(owner,sid)).fetchall()
            return [dict(row) for row in rows]

    def get_letter_draft(self,session_id,*,owner_id,plan_turn_id):
        sid,owner,plan=map(_id,(session_id,owner_id,plan_turn_id))
        with self.transaction() as c:
            self._require_active(c,sid,owner,self._utc(None))
            row=c.execute('SELECT * FROM case_letter_drafts WHERE owner_id=? AND session_id=? AND plan_turn_id=?',(owner,sid,plan)).fetchone()
            return _public(row) if row else None

    def save_letter_draft(self,session_id,*,owner_id,plan_turn_id,expected_latest_turn_id,expected_revision,title,body):
        sid,owner,plan=map(_id,(session_id,owner_id,plan_turn_id))
        title,body=letter_text(title,title=True),letter_text(body)
        with self.transaction(immediate=True) as c:
            self._require_active(c,sid,owner,self._utc(None))
            latest=c.execute('SELECT id FROM turns WHERE owner_id=? AND session_id=? ORDER BY created_at DESC,id DESC LIMIT 1',(owner,sid)).fetchone()
            row=c.execute('SELECT * FROM case_letter_drafts WHERE owner_id=? AND session_id=? AND plan_turn_id=?',(owner,sid,plan)).fetchone()
            _check(latest['id'] if latest else None,expected_latest_turn_id,row,expected_revision)
            revision=expected_revision+1;now=self._utc(None).isoformat()
            c.execute('''INSERT INTO case_letter_drafts (owner_id,session_id,plan_turn_id,title,body,revision,updated_at)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(owner_id,session_id,plan_turn_id)
                DO UPDATE SET title=excluded.title,body=excluded.body,revision=excluded.revision,updated_at=excluded.updated_at''',
                (owner,sid,plan,title,body,revision,now))
            return dict(plan_turn_id=plan,title=title,body=body,revision=revision,updated_at=now)


class PostgresLetterDraftMixin:
    def list_letter_drafts(self,session_id,*,owner_id):
        sid,owner=_id(session_id),_id(owner_id)
        table=case_letter_drafts
        with self.engine.begin() as c:
            self._lock_action_case(c,sid,owner,lock=False)
            rows=c.execute(select(table.c.plan_turn_id,table.c.title,table.c.revision,table.c.updated_at).where(
                table.c.owner_id==owner,table.c.session_id==sid).order_by(table.c.updated_at.desc(),table.c.plan_turn_id.desc()).limit(100)).mappings().all()
            return [dict(row) for row in rows]

    def get_letter_draft(self,session_id,*,owner_id,plan_turn_id):
        sid,owner,plan=map(_id,(session_id,owner_id,plan_turn_id));table=case_letter_drafts
        with self.engine.begin() as c:
            self._lock_action_case(c,sid,owner,lock=False)
            row=c.execute(select(table).where(table.c.owner_id==owner,table.c.session_id==sid,table.c.plan_turn_id==plan)).mappings().one_or_none()
            return _public(row) if row else None

    def save_letter_draft(self,session_id,*,owner_id,plan_turn_id,expected_latest_turn_id,expected_revision,title,body):
        sid,owner,plan=map(_id,(session_id,owner_id,plan_turn_id));table=case_letter_drafts
        title,body=letter_text(title,title=True),letter_text(body)
        with self.engine.begin() as c:
            self._lock_action_case(c,sid,owner,lock=True)
            latest=c.execute(select(consultation_turns.c.id).where(consultation_turns.c.owner_id==owner,
                consultation_turns.c.session_id==sid).order_by(consultation_turns.c.created_at.desc(),consultation_turns.c.id.desc()).limit(1)).scalar_one_or_none()
            where=(table.c.owner_id==owner,table.c.session_id==sid,table.c.plan_turn_id==plan)
            row=c.execute(select(table).where(*where)).mappings().one_or_none()
            _check(latest,expected_latest_turn_id,row,expected_revision)
            values=dict(title=title,body=body,revision=expected_revision+1,updated_at=self._utc(None))
            if row:c.execute(update(table).where(*where).values(**values))
            else:c.execute(table.insert().values(owner_id=owner,session_id=sid,plan_turn_id=plan,**values))
            return dict(plan_turn_id=plan,**values)
