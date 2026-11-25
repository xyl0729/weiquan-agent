"""A plain Markdown snapshot, using an explicit content whitelist only."""
import html
import json
import re
from urllib.parse import urlsplit

from app.cases.metadata import read_metadata
from app.cases.progress import CaseProgressService, active_plan
from app.cases.progress_schemas import CaseExportResponse, SECRET_TEXT
from app.history.service import history_title


def literal(value):
    if not isinstance(value,str):
        value = json.dumps(value,ensure_ascii=False,allow_nan=False)
    value = SECRET_TEXT.sub('[已隐藏访问凭据]',value)
    value = ''.join(c for c in value if ord(c)>=32 or c in '\n\t')
    value = html.escape(value,quote=False)
    return re.sub(r'([\\`*_{}\[\]()#!|])',r'\\\1',value).replace('\n','\n  ')


def source_link(value):
    if not isinstance(value,str) or re.search(r'[\s<>()\\]',value):
        return '来源地址未通过格式核对'
    parsed = urlsplit(value)
    if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password:
        return '来源地址未通过格式核对'
    return f'[原文来源]({value})'


class CaseExportService:
    def __init__(self, history):
        self.progress = CaseProgressService(history)

    def read(self, session_id, *, owner_id):
        session, records = self.progress.snapshot(session_id,owner_id=owner_id)
        return self.render_snapshot(session_id, owner_id=owner_id, session=session, records=records)

    def render_snapshot(self, session_id, *, owner_id, session, records):
        progress = self.progress.render_snapshot(session_id,owner_id,session,records)
        facts = self.progress.review.render_snapshot(session_id,session,records)
        plan_record = active_plan(records)
        latest = records[-1].turn
        generated = self.progress.store._utc(None)
        meta = read_metadata(session.case_metadata)
        title = meta.title or history_title(records[0].turn.user_message)
        lines = ['# 维权案件摘要','',f'咨询标题：{literal(title)}',
            f'记录编号：{session_id}',f'摘要生成时间（UTC）：{generated.isoformat()}',
            f'对应最新咨询轮次：{latest.id}','',
            '本文件用于信息整理和文书辅助，不构成法律意见。用户事实与个人办理记录不代表司法核实；本次导出未调用模型。','',
            '## 当前状态','']
        if progress.unavailable_reason:
            lines.append(literal(progress.unavailable_reason))
        else:
            lines.append('以下方案对应本次摘要所列咨询轮次；后续事实变化需要重新核对。')
        lines += ['', '## 案情记录（不代表司法核实）','']
        for field in facts['fields']:
            value = field['value']
            if value is None:
                shown = '尚未提供'
            elif isinstance(value,bool):
                shown = '是' if value else '否'
            else:
                shown = next((o['label'] for o in field['options'] if o['value']==value),value)
            state = {'confirmed':'用户已确认','unconfirmed':'待核对','missing':'待补充'}[field['review_state']]
            lines.append(f"- {literal(field['label'])}：{literal(shown)}（{state}）")
        if not facts['fields']:
            lines.append('当前没有适用于本主题的结构化案情记录；未复用其他主题的旧事实。')
        if plan_record is not None:
            response = plan_record.turn.response
            plan = response['plan']
            lines += ['', '## 当前方案','',f"方案轮次：{plan_record.turn.id}",
                      f"初步判断：{literal((response.get('verdict') or {}).get('label','尚无确定判断'))}",
                      literal(plan['summary'])]
            usage = response.get('usage') or {}
            if usage.get('provider') == 'fake':
                lines += ['', '原方案来自离线演示，没有调用真实大模型。']
            lines += ['', '## 建议行动与个人办理记录','']
            for action in progress.actions:
                state = {'pending':'待办','in_progress':'办理中','done':'已完成'}[action.status]
                lines += [f'{action.order}. {literal(action.text)}',f'   个人记录进度：{state}']
                if action.notes:
                    lines.append(f'   办理结果：{literal(action.notes)}')
                if action.updated_at:
                    lines.append(f'   记录更新时间：{action.updated_at.isoformat()}')
                if action.completed_at:
                    lines.append(f'   标记完成时间：{action.completed_at.isoformat()}')
            lines += ['', '## 建议保全的证据','']
            lines += [f'- {literal(text)}' for text in plan['evidence_now']]
            lines += ['', '## 可供核对的协商文字','',literal(plan['communication_text'])]
            lines += ['', '## 法律依据与来源','']
            for citation in response.get('citations') or []:
                lines += [f"### {literal(citation['law_name'])} · {literal(citation['article_no'])}",
                          f"生效日期：{literal(citation['effective_date'])}",literal(citation['content']),
                          source_link(citation.get('source_url')),'']
                if citation.get('applicability_notice'):
                    lines.append(literal(citation['applicability_notice']))
            lines += ['## 本方案记录附带的材料目录','']
            for attachment in plan_record.attachments:
                lines.append(f'- {literal(attachment.original_name)}（{attachment.page_count or 0}页）')
            if not plan_record.attachments:
                lines.append('本方案轮次没有附带材料目录。')
            lines += ['', '## 适用限制','']
            lines += [f'- {literal(text)}' for text in dict.fromkeys([*(response.get('limitations') or []),*plan['limitations']])]
        else:
            guidance = latest.response.get('guidance') or {}
            if guidance:
                lines += ['', '## 本轮一般指导（未形成正式方案）', '']
                direct_answer = guidance.get('direct_answer')
                if direct_answer:
                    lines.append(literal(direct_answer))
                for heading, key in [('建议行动','actions'), ('建议保留的材料','evidence_now')]:
                    lines += ['', f'## {heading}','']
                    lines += [f'- {literal(text)}' for text in guidance.get(key, [])]
                guide = guidance.get('communication_guide') or {}
                if guide.get('message'):
                    lines += ['', '## 可供核对的沟通文字','',literal(guide['message'])]
                    lines += [f'- 发送前核对：{literal(text)}' for text in guide.get('required_before_send', [])]
                for citation in latest.response.get('citations') or []:
                    lines += ['', f"### {literal(citation['law_name'])} · {literal(citation['article_no'])}",
                              f"生效日期：{literal(citation['effective_date'])}",literal(citation['content']),
                              source_link(citation.get('source_url'))]
                    if citation.get('applicability_notice'):
                        lines.append(literal(citation['applicability_notice']))
                lines += ['', '## 适用限制','']
                lines += [f'- {literal(text)}' for text in dict.fromkeys([*(latest.response.get('limitations') or []), *guidance.get('limitations', [])])]
            reply = (latest.response.get('reply') or {}).get('text')
            if reply:
                lines += ['', '## 本轮说明','',literal(reply)]
            lines += ['', '未导出旧方案的行动、办理记录和法律结论；需要继续分析时，请回到当前咨询补充问题。']
        lines += ['', '本答复尚未经过法律专业人员复核。签署、和解、认责、放弃权利或诉讼提交前，请由律师结合完整材料审查；用户勾选或复制导出不代表专业审查通过。',
                  '', '材料说明：仅摘要和该方案记录附带的材料目录，不含材料原件、未发送材料或OCR全文。访问凭据、配置、审计与服务日志不在导出范围。','']
        return CaseExportResponse(session_id=session_id,latest_turn_id=latest.id,
            plan_turn_id=progress.plan_turn_id,filename=f'weiquan-case-{session_id}.md',
            content='\n'.join(lines),generated_at=generated)
