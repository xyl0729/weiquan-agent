"""Transactional action notes scoped to a stored owner/session/plan turn."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update

from app.agent.errors import ConsultationConflictError, SessionNotFoundError
from app.cases.progress_schemas import checked_notes
from app.db.tables import case_action_progress, consultation_sessions, consultation_turns

SQLITE_ACTION_SCHEMA = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_turns_owner_session_id ON turns(owner_id, session_id, id);
CREATE TABLE IF NOT EXISTS case_action_progress (
    owner_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    plan_turn_id TEXT NOT NULL,
    action_order INTEGER NOT NULL CHECK(action_order BETWEEN 1 AND 100),
    status TEXT NOT NULL CHECK(status IN ('pending','in_progress','done')),
    notes TEXT NOT NULL DEFAULT '' CHECK(length(notes) <= 1000),
    revision INTEGER NOT NULL CHECK(revision >= 1),
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    PRIMARY KEY(owner_id, session_id, plan_turn_id, action_order),
    FOREIGN KEY(owner_id, session_id) REFERENCES sessions(owner_id, id) ON DELETE CASCADE,
    FOREIGN KEY(owner_id, session_id, plan_turn_id) REFERENCES turns(owner_id, session_id, id) ON DELETE CASCADE,
    CHECK((status = 'done') = (completed_at IS NOT NULL))
);
"""


def _id(value):
    return str(UUID(str(value)))


def _public(row):
    value = dict(row)
    return dict(order=value['action_order'], status=value['status'], notes=value['notes'],
                revision=value['revision'], updated_at=value['updated_at'], completed_at=value['completed_at'])


def _changed(previous, *, expected_revision, status, notes, now):
    current = dict(previous) if previous is not None else {}
    if current.get('revision',0) != expected_revision:
        raise ConsultationConflictError('这条办理记录已在其他页面更新，请刷新核对后再保存')
    state = status if status is not None else current.get('status','pending')
    if state not in {'pending','in_progress','done'}:
        raise ValueError('无效的办理进度')
    text = checked_notes(notes) if notes is not None else current.get('notes','')
    completed = (current.get('completed_at') or now) if state == 'done' else None
    return dict(status=state, notes=text, revision=current.get('revision',0)+1,
                updated_at=now, completed_at=completed)


def _check_latest(actual, expected):
    if actual != _id(expected):
        raise ConsultationConflictError('咨询内容已更新，请刷新当前方案后再保存办理记录')


class SQLiteCaseProgressMixin:
    def list_case_action_progress(self, session_id, *, owner_id, plan_turn_id):
        sid, owner, plan = _id(session_id), _id(owner_id), _id(plan_turn_id)
        with self.transaction() as connection:
            self._require_active(connection,sid,owner,self._utc(None))
            rows = connection.execute('SELECT * FROM case_action_progress WHERE owner_id=? AND session_id=? AND plan_turn_id=? ORDER BY action_order', (owner,sid,plan)).fetchall()
            return [_public(row) for row in rows]

    def save_case_action_progress(self, session_id, *, owner_id, plan_turn_id, order,
                                 expected_latest_turn_id, expected_revision, status=None, notes=None):
        sid, owner, plan = _id(session_id), _id(owner_id), _id(plan_turn_id)
        if type(order) is not int or not 1 <= order <= 100:
            raise ValueError('无效的步骤序号')
        now = self._utc(None)
        with self.transaction(immediate=True) as connection:
            self._require_active(connection,sid,owner,now)
            latest = connection.execute('SELECT id FROM turns WHERE owner_id=? AND session_id=? ORDER BY created_at DESC,id DESC LIMIT 1',(owner,sid)).fetchone()
            _check_latest(latest['id'] if latest else None, expected_latest_turn_id)
            previous = connection.execute('SELECT * FROM case_action_progress WHERE owner_id=? AND session_id=? AND plan_turn_id=? AND action_order=?',(owner,sid,plan,order)).fetchone()
            values = _changed(previous,expected_revision=expected_revision,status=status,notes=notes,now=now)
            values = {key:value.isoformat() if isinstance(value,datetime) else value for key,value in values.items()}
            connection.execute('''INSERT INTO case_action_progress
                (owner_id,session_id,plan_turn_id,action_order,status,notes,revision,updated_at,completed_at)
                VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(owner_id,session_id,plan_turn_id,action_order)
                DO UPDATE SET status=excluded.status,notes=excluded.notes,revision=excluded.revision,
                    updated_at=excluded.updated_at,completed_at=excluded.completed_at''',
                (owner,sid,plan,order,values['status'],values['notes'],values['revision'],values['updated_at'],values['completed_at']))
            return dict(order=order, **values)


class PostgresCaseProgressMixin:
    def _lock_action_case(self, connection, sid, owner, *, lock):
        statement = select(consultation_sessions.c.id).where(
            consultation_sessions.c.id==sid, consultation_sessions.c.owner_id==owner,
            consultation_sessions.c.expires_at>self._utc(None), consultation_sessions.c.deleted_at.is_(None))
        if lock:
            statement = statement.with_for_update()
        if connection.execute(statement).scalar_one_or_none() is None:
            raise SessionNotFoundError()

    def list_case_action_progress(self, session_id, *, owner_id, plan_turn_id):
        sid, owner, plan = _id(session_id), _id(owner_id), _id(plan_turn_id)
        with self.engine.begin() as connection:
            self._lock_action_case(connection,sid,owner,lock=False)
            rows = connection.execute(select(case_action_progress).where(
                case_action_progress.c.owner_id==owner,case_action_progress.c.session_id==sid,
                case_action_progress.c.plan_turn_id==plan).order_by(case_action_progress.c.action_order)).mappings().all()
            return [_public(row) for row in rows]

    def save_case_action_progress(self, session_id, *, owner_id, plan_turn_id, order,
                                 expected_latest_turn_id, expected_revision, status=None, notes=None):
        sid, owner, plan = _id(session_id), _id(owner_id), _id(plan_turn_id)
        if type(order) is not int or not 1 <= order <= 100:
            raise ValueError('无效的步骤序号')
        with self.engine.begin() as connection:
            self._lock_action_case(connection,sid,owner,lock=True)
            latest = connection.execute(select(consultation_turns.c.id).where(
                consultation_turns.c.owner_id==owner,consultation_turns.c.session_id==sid).order_by(
                consultation_turns.c.created_at.desc(),consultation_turns.c.id.desc()).limit(1)).scalar_one_or_none()
            _check_latest(latest,expected_latest_turn_id)
            condition = (case_action_progress.c.owner_id==owner,case_action_progress.c.session_id==sid,
                         case_action_progress.c.plan_turn_id==plan,case_action_progress.c.action_order==order)
            previous = connection.execute(select(case_action_progress).where(*condition)).mappings().one_or_none()
            values = _changed(previous,expected_revision=expected_revision,status=status,notes=notes,now=self._utc(None))
            if previous is None:
                connection.execute(case_action_progress.insert().values(owner_id=owner,session_id=sid,plan_turn_id=plan,action_order=order,**values))
            else:
                connection.execute(update(case_action_progress).where(*condition).values(**values))
            return dict(order=order, **values)
