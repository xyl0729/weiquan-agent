"""Personal template drafts generated only from explicitly entered elements."""
from app.tools.schemas import DocumentPreviewRequest

TITLES = {'complaint_letter': '投诉申请', 'refund_request': '退款申请', 'payment_notice': '催款通知', 'factual_statement': '情况说明'}
LABELS = {'sender': '提交人', 'recipient': '接收人', 'subject': '事项', 'facts': '事实经过',
          'request': '具体请求', 'amount': '金额', 'deadline': '期望处理时间', 'date': '落款日期'}


def preview_document(payload: DocumentPreviewRequest) -> dict:
    fields = ('recipient', 'sender', 'subject', 'facts', 'request', 'amount', 'deadline', 'date')
    missing = [LABELS[key] for key in fields if not getattr(payload, key)]
    def value(key):
        return getattr(payload, key) or f'【待填写：{LABELS[key]}】'
    title = TITLES[payload.kind]
    body = '\n\n'.join([title, f"致：{value('recipient')}", f"事项：{value('subject')}",
                          f"事实经过：\n{value('facts')}", f"具体请求：\n{value('request')}",
                          f"涉及金额（请核对）：{value('amount')}", f"期望处理时间：{value('deadline')}",
                          f"提交人：{value('sender')}\n日期：{value('date')}"])
    return dict(kind=payload.kind, title=title, body=body, missing_fields=missing,
                notice='这是按你填写的要素整理的个人文字草稿，不是律师函或司法文书；请核对原件并补齐空项。本工具不保存草稿，请下载保存；不会自动发送。')
