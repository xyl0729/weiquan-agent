"""Atomic owner/session scoped workbench storage for both databases."""
import json
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import cast, select, update
from sqlalchemy.dialects.postgresql import JSONB

from app.agent.errors import ConsultationConflictError
from app.cases.workbench_schemas import VersionSave, WorkbenchData, WorkbenchSave
from app.db.case_progress import _id
from app.db.tables import case_workbench, consultation_turns, consultation_sessions

SQLITE_WORKBENCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS case_workbench (
 owner_id TEXT NOT NULL, session_id TEXT NOT NULL,
 data_json TEXT NOT NULL CHECK(length(data_json) <= 400000),
 revision INTEGER NOT NULL CHECK(revision>=1), updated_at TEXT NOT NULL,
 PRIMARY KEY(owner_id,session_id),
 FOREIGN KEY(owner_id,session_id) REFERENCES sessions(owner_id,id) ON DELETE CASCADE
);
"""

DATA_FIELDS = ('evidence', 'reminders', 'versions', 'timeline', 'claims')


def _public(row):
    return dict(WorkbenchData.model_validate_json(row['data_json']).model_dump(mode='json'),
                revision=row['revision'], updated_at=row['updated_at']) if row else dict(
                    evidence=[], reminders=[], versions=[], timeline=[], claims=[], revision=0, updated_at=None)


def _changed(row, latest, payload, now, *, version):
    if latest != str(payload.expected_latest_turn_id) or (row['revision'] if row else 0) != payload.expected_revision:
        raise ConsultationConflictError('案件或工作台已更新，请刷新核对后再保存；你的修改尚未写入')
    current = _public(row)
    if version:
        payload = VersionSave.model_validate(payload.model_dump())
        if len(current['versions']) >= 20:
            raise HTTPException(422, detail={'code': 'version_limit', 'message': '当前案件已保存20份版本，请另行下载保管'})
        current['versions'].append(dict(id=str(uuid4()), title=payload.title, body=payload.body,
            metadata=payload.metadata.model_dump(mode='json') if payload.metadata else None,
            source_turn_id=latest, created_at=now.isoformat()))
    else:
        payload = WorkbenchSave.model_validate(payload.model_dump())
        current.update(evidence=[x.model_dump(mode='json') for x in payload.evidence],
                       reminders=[x.model_dump(mode='json') for x in payload.reminders])
        for name in ('timeline', 'claims'):
            if getattr(payload, name) is not None:
                current[name] = [x.model_dump(mode='json') for x in getattr(payload, name)]
    try:
        data = WorkbenchData.model_validate({key: current[key] for key in DATA_FIELDS})
    except ValueError:
        # Legacy clients may remove evidence while omitting its newer references.
        # Validate the merged state inside the transaction before any write.
        raise HTTPException(422, detail={'code': 'workbench_reference_invalid',
            'message': '事件或主张仍关联了已移除的证据，请刷新并核对引用后保存；原记录未改变'}) from None
    return dict(data.model_dump(mode='json'), revision=payload.expected_revision+1, updated_at=now)


def _values(result):
    encoded = json.dumps({key: result[key] for key in DATA_FIELDS}, ensure_ascii=False)
    if len(encoded) > 400000:
        raise HTTPException(422, detail={'code': 'workbench_size_limit', 'message': '案件工作台文字总量已达到上限，请先下载保管已有版本并缩短本次内容；原记录未改变'})
    return dict(data_json=encoded,
                revision=result['revision'], updated_at=result['updated_at'])


class SQLiteWorkbenchMixin:
    def list_workbench_overview(self, *, owner_id):
        # Do not load the much larger document versions into an overview.
        with self.transaction() as c:
            rows = c.execute('''SELECT w.session_id,
                json_extract(w.data_json, '$.reminders') AS reminders_json,
                json_extract(w.data_json, '$.evidence') AS evidence_json
                FROM case_workbench w JOIN sessions s
                  ON s.owner_id=w.owner_id AND s.id=w.session_id
                WHERE w.owner_id=? AND (? OR s.expires_at>?)''',
                (_id(owner_id), self.retain_expired, self._utc(None).isoformat())).fetchall()
            return [dict(session_id=r['session_id'], reminders=json.loads(r['reminders_json']),
                         evidence=json.loads(r['evidence_json'])) for r in rows]

    def get_case_workbench(self, session_id, *, owner_id):
        sid, owner = _id(session_id), _id(owner_id)
        with self.transaction() as c:
            self._require_active(c, sid, owner, self._utc(None))
            return _public(c.execute('SELECT * FROM case_workbench WHERE owner_id=? AND session_id=?', (owner, sid)).fetchone())

    def save_case_workbench(self, session_id, *, owner_id, payload, version=False):
        sid, owner = _id(session_id), _id(owner_id)
        with self.transaction(immediate=True) as c:
            self._require_active(c, sid, owner, self._utc(None))
            latest = c.execute('SELECT id FROM turns WHERE owner_id=? AND session_id=? ORDER BY created_at DESC,id DESC LIMIT 1', (owner, sid)).fetchone()
            row = c.execute('SELECT * FROM case_workbench WHERE owner_id=? AND session_id=?', (owner, sid)).fetchone()
            result = _changed(row, latest['id'] if latest else None, payload, self._utc(None), version=version)
            values = _values(result)
            c.execute('''INSERT INTO case_workbench(owner_id,session_id,data_json,revision,updated_at) VALUES (?,?,?,?,?)
                ON CONFLICT(owner_id,session_id) DO UPDATE SET data_json=excluded.data_json,revision=excluded.revision,updated_at=excluded.updated_at''',
                (owner, sid, values['data_json'], values['revision'], values['updated_at'].isoformat()))
            return result


class PostgresWorkbenchMixin:
    def list_workbench_overview(self, *, owner_id):
        data = cast(case_workbench.c.data_json, JSONB)
        statement = select(case_workbench.c.session_id,
            data['reminders'].label('reminders'), data['evidence'].label('evidence')).select_from(
                case_workbench.join(consultation_sessions,
                    (case_workbench.c.owner_id == consultation_sessions.c.owner_id) &
                    (case_workbench.c.session_id == consultation_sessions.c.id))).where(
                        case_workbench.c.owner_id == _id(owner_id),
                        consultation_sessions.c.expires_at > self._utc(None),
                        consultation_sessions.c.deleted_at.is_(None))
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(statement).mappings()]

    def get_case_workbench(self, session_id, *, owner_id):
        sid, owner = _id(session_id), _id(owner_id)
        with self.engine.connect() as c:
            self._lock_action_case(c, sid, owner, lock=False)
            return _public(c.execute(select(case_workbench).where(case_workbench.c.owner_id==owner,
                case_workbench.c.session_id==sid)).mappings().one_or_none())

    def save_case_workbench(self, session_id, *, owner_id, payload, version=False):
        sid, owner = _id(session_id), _id(owner_id)
        with self.engine.begin() as c:
            self._lock_action_case(c, sid, owner, lock=True)
            latest = c.execute(select(consultation_turns.c.id).where(consultation_turns.c.owner_id==owner,
                consultation_turns.c.session_id==sid).order_by(consultation_turns.c.created_at.desc(),consultation_turns.c.id.desc()).limit(1)).scalar_one_or_none()
            condition = (case_workbench.c.owner_id==owner, case_workbench.c.session_id==sid)
            row = c.execute(select(case_workbench).where(*condition)).mappings().one_or_none()
            result = _changed(row, str(latest) if latest else None, payload, self._utc(None), version=version)
            values = _values(result)
            if row is None:
                c.execute(case_workbench.insert().values(owner_id=owner,session_id=sid,**values))
            else:
                c.execute(update(case_workbench).where(*condition).values(**values))
            return result
