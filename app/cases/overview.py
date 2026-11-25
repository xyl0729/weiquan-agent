"""Read-only, owner-scoped overview of explicitly saved personal work."""
from datetime import date, datetime
import sqlite3

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from app.agent.errors import DataIntegrityError, StorageUnavailableError
from app.cases.workbench_schemas import WorkbenchData


NOTICE = '仅汇总已保存的用户办理提醒和待补证据；提醒不是法定期限，不提供后台通知。归档案件默认不计入。'


class CaseOverviewService:
    def __init__(self, history):
        self.history = history

    def read(self, owner, *, today: date, scope='active', filter='all', q='', offset=0, limit=20):
        day = today.isoformat()
        cases = {item.session_id: item for item in self.history.list_sessions(owner_id=owner, archived=scope)
                 if q.strip().casefold() in item.title.casefold()}
        items = []
        try:
            for row in self.history.store.list_workbench_overview(owner_id=owner):
                case = cases.get(str(row['session_id']))
                if case is None:
                    continue
                state = WorkbenchData.model_validate({'evidence': row['evidence'], 'reminders': row['reminders']})
                reminders = sorted((r.model_dump(mode='json') for r in state.reminders if not r.done),
                                   key=lambda r: (r['date'], r['id']))
                missing = [dict(id=str(e.id), name=e.name) for e in state.evidence if e.status == 'missing']
                if reminders or missing:
                    items.append(dict(session_id=case.session_id, title=case.title, archived=case.archived,
                                      updated_at=case.updated_at.isoformat(), reminders=reminders, missing_evidence=missing))
        except (ValidationError, ValueError, TypeError) as exc:
            raise DataIntegrityError('case_overview_integrity', '案件待办记录未通过完整性检查，请稍后重试') from exc
        except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
            raise StorageUnavailableError() from exc
        items.sort(key=lambda x: (x['reminders'][0]['date'] if x['reminders'] else '9999-12-31',
                                  -datetime.fromisoformat(x['updated_at']).timestamp(), x['session_id']))
        summary = dict(cases=len(items), overdue=0, today=0, upcoming=0,
                       missing_evidence=sum(len(x['missing_evidence']) for x in items))
        for item in items:
            for reminder in item['reminders']:
                key = 'overdue' if reminder['date'] < day else 'today' if reminder['date'] == day else 'upcoming'
                summary[key] += 1
        def matches(item):
            if filter == 'all':
                return True
            if filter == 'missing_evidence':
                return bool(item['missing_evidence'])
            return any(('overdue' if r['date'] < day else 'today' if r['date'] == day else 'upcoming') == filter
                       for r in item['reminders'])
        selected = [item for item in items if matches(item)]
        return dict(today=day, notice=NOTICE, total=len(selected), offset=offset, limit=limit,
                    summary=summary, items=selected[offset:offset + limit])
