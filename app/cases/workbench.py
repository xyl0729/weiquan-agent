"""Case prefill and exports use only explicit, owned records."""
import re
from datetime import date, timedelta

from fastapi import HTTPException
from app.cases.export import CaseExportService, literal
from app.cases.review import CaseReviewService, OPTION_LABELS

PRIVATE_PATTERNS = {
    'national_id_matches': re.compile(r'(?<!\d)\d{17}[0-9Xx](?!\d)'),
    'phone_matches': re.compile(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)'),
    'email_matches': re.compile(r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~\\-]+@[A-Za-z0-9.\\-]+\.[A-Za-z]{2,}'),
}


def redact_text(text):
    for key, replacement in (('national_id_matches', '[身份证号已隐藏]'), ('phone_matches', '[手机号已隐藏]'), ('email_matches', '[邮箱已隐藏]')):
        text = PRIVATE_PATTERNS[key].sub(replacement, text)
    return text


def _ical(value):
    return value.replace('\\', '\\\\').replace('\n', '\\n').replace(';', '\\;').replace(',', '\\,')


def _fold_ical(line):
    # RFC5545 octet limit, never split a UTF-8 code point.
    parts, current = [], ''
    for char in line:
        if len((current + char).encode('utf-8')) > 75:
            parts.append(current)
            current = ' '
        current += char
    return '\r\n'.join([*parts, current])


class WorkbenchService:
    def __init__(self, history, attachments=None):
        self.history = history
        self.review = CaseReviewService(history)
        self.store = history.store
        self.attachments = attachments

    def read(self, sid, owner):
        _, records = self.review._snapshot(sid, owner)
        state = self.store.get_case_workbench(sid, owner_id=owner)
        return dict(state, session_id=sid, latest_turn_id=records[-1].turn.id)

    def save(self, sid, owner, payload, *, version=False):
        self.review._snapshot(sid, owner)
        if not version:
            for item in payload.evidence:
                if item.attachment_id:
                    record = self.attachments.get(str(item.attachment_id), owner_id=owner)
                    if record.status != 'bound' or record.session_id != sid:
                        raise HTTPException(422, detail={'code': 'evidence_attachment_scope', 'message': '只能关联当前案件已发送并绑定的材料'})
        state = self.store.save_case_workbench(sid, owner_id=owner, payload=payload, version=version)
        return dict(state, session_id=sid, latest_turn_id=str(payload.expected_latest_turn_id))

    def seed(self, sid, owner):
        facts = self.review.read(sid, owner_id=owner)
        lines = []
        for field in facts['fields']:
            if field['review_state'] != 'confirmed' or field['value'] is None:
                continue
            value = field['value']
            shown = ('是' if value else '否') if type(value) is bool else OPTION_LABELS.get(value, value) if isinstance(value, str) else value
            lines.append(f"{field['label']}：{shown}")
        return dict(session_id=sid, latest_turn_id=facts['latest_turn_id'], facts='\n'.join(lines),
            notice='仅带入当前主题由你逐项确认的事实。请核对后补充，未确认的金额、身份和诉求不会自动填写。')

    def table_archive(self, sid, owner, *, expected_latest_turn_id, expected_revision, redact=True):
        from app.agent.errors import ConsultationConflictError
        from app.cases.table_export import build_table_archive
        state = self.read(sid, owner)
        if state['latest_turn_id'] != str(expected_latest_turn_id) or state['revision'] != expected_revision:
            raise ConsultationConflictError('案件或工作台已更新，请刷新核对后再导出；本次未生成表格')
        return build_table_archive(state, session_id=sid, redacted=redact,
                                   text_filter=redact_text if redact else str)

    def handoff(self, sid, owner, *, redact=True):
        session, records = self.review._snapshot(sid, owner)
        exported = CaseExportService(self.history).render_snapshot(
            sid,
            owner_id=owner,
            session=session,
            records=records,
        )
        state = dict(
            self.store.get_case_workbench(sid, owner_id=owner),
            session_id=sid,
            latest_turn_id=records[-1].turn.id,
        )
        if state['latest_turn_id'] != exported.latest_turn_id:
            from app.agent.errors import ConsultationConflictError
            raise ConsultationConflictError('案件刚刚更新，请重新生成交接材料')
        lines = [exported.content, '## 个人证据台账（证明目的为用户填写，未作真实性认定）', '']
        for index, item in enumerate(state['evidence'], 1):
            lines += [f"{index}. {literal(item['name'])}（{'已备' if item['status']=='collected' else '待补'}）",
                f"   证明目的：{literal(item['purpose'])}", f"   备注：{literal(item['notes'])}"]
        lines += ['', '## 用户自定办理提醒（不是法定期限）', '']
        for item in state['reminders']:
            lines.append(f"- {item['date']} · {literal(item['title'])}（{'已完成' if item['done'] else '待办'}）")
        evidence_names = {item['id']: item['name'] for item in state['evidence']}
        lines += ['', '## 用户记录的事件时间线（本人核对不代表司法认定；不是法定期限）', '']
        for item in sorted(state['timeline'], key=lambda x: (x['happened_on'] is None, x['happened_on'] or '', x['id'])):
            lines += [f"- {item['happened_on'] or '日期待补'} · {literal(item['title'])}（{'本人已核对' if item['confirmed'] else '待核对'}）",
                      f"  经过备注：{literal(item['notes'])}"]
            for evidence_id in item['evidence_ids']:
                evidence_name = evidence_names.get(evidence_id, '（关联证据已移除）')
                lines.append(f"  关联证据：{literal(evidence_name)}")
        lines += ['', '## 用户整理的主张与证据（关联关系不代表证据效力或胜诉判断）', '']
        relation_labels = {'supports': '支持', 'opposes': '反驳', 'related': '仅相关'}
        for item in state['claims']:
            lines += [f"### {literal(item['title'])}", f"待补缺口：{literal(item['gaps'])}"]
            for link in item['links']:
                relation = relation_labels.get(link.get('relation'), '仅相关')
                evidence_name = evidence_names.get(link.get('evidence_id'), '（关联证据已移除）')
                lines.append(f"- {relation}：{literal(evidence_name)} · 位置：{literal(link.get('locator', ''))}")
        lines += ['', '## 用户保存的文书版本（原始保存稿，须核对其是否符合当前案情）', '']
        for item in state['versions']:
            lines += [f"### {literal(item['title'])}", f"来源轮次：{item['source_turn_id']} · 保存时间：{item['created_at']}", literal(item['body']), '']
            metadata = item.get('metadata') or {}
            if metadata:
                lines.append('保存稿提示（仅为来源与使用条件，不是已确认事实或专业审查结论）：')
                if metadata.get('notice'):
                    lines.append(literal(metadata['notice']))
                if metadata.get('missing_fields'):
                    lines.append('待补信息：' + literal('；'.join(metadata['missing_fields'])))
                lines.append('')
        notice = '本包不含材料原件或未发送材料。自动脱敏仅识别部分手机号、身份证号和邮箱，请另外检查姓名、地址、账号及其他敏感内容。'
        content = '\n'.join(lines)
        counts = {key: len(pattern.findall(content)) for key, pattern in PRIVATE_PATTERNS.items()}
        notice = f"导出隐私检查：识别到手机号{counts['phone_matches']}处、身份证号{counts['national_id_matches']}处、邮箱{counts['email_matches']}处；" + ('已按识别模式隐藏。' if redact else '当前选择保留原文，请确认接收人和用途。') + notice
        if redact:
            content = redact_text(content)
        return dict(filename=f'weiquan-handoff-{sid}.md', media_type='text/markdown', content=content, notice=notice,
            privacy_check=dict(counts, redacted=redact))

    def calendar(self, sid, owner):
        state = self.read(sid, owner)
        stamp = self.store._utc(None).strftime('%Y%m%dT%H%M%SZ')
        lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Weiquan//Case reminders//ZH', 'CALSCALE:GREGORIAN']
        for item in state['reminders']:
            if item['done']:
                continue
            start = date.fromisoformat(item['date'])
            lines += ['BEGIN:VEVENT', f"UID:{item['id']}@weiquan.local", f'DTSTAMP:{stamp}',
                f'DTSTART;VALUE=DATE:{start:%Y%m%d}', f'DTEND;VALUE=DATE:{start+timedelta(days=1):%Y%m%d}',
                'SUMMARY:' + _ical(item['title']), 'DESCRIPTION:用户自定办理事项，不是系统认定的法定期限。', 'END:VEVENT']
        lines += ['END:VCALENDAR', '']
        return dict(filename=f'weiquan-reminders-{sid}.ics', media_type='text/calendar',
            content='\r\n'.join(_fold_ical(line) for line in lines))
