"""AI draft assembly without case/session access or draft persistence."""
from typing import Literal
from uuid import UUID
import re

from pydantic import Field, field_validator, model_validator

from app.api.schemas import CustomProviderRequest
from app.providers.document_drafting import DocumentComposition, DocumentDraftPacket, DocumentUse, narrative_has_request, validate_composition
from app.tools.documents import LABELS, TITLES
from app.tools.schemas import DocumentPreviewRequest, clean_text


class DocumentGenerationRequest(DocumentPreviewRequest):
    session_id: UUID | None = None
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)
    tone: Literal['plain', 'firm', 'polite'] = 'plain'
    provider_id: Literal['fake', 'deepseek', 'qwen', 'qwen_flash', 'qwen_glm', 'qwen_kimi', 'zhipu'] | None = None
    custom_provider: CustomProviderRequest | None = None
    document_use: DocumentUse | None = None
    counterparty: str = Field(default='', max_length=120, strict=True)

    @field_validator('counterparty')
    @classmethod
    def safe_counterparty(cls, value):
        return clean_text(value, multiline=False)

    @model_validator(mode='after')
    def exclusive_model_source(self):
        if self.provider_id is not None and self.custom_provider is not None:
            raise ValueError('平台模型和自有API不能同时选择')
        return self

    @model_validator(mode='after')
    def validate_snapshot_attachments(self):
        if self.attachment_ids and self.session_id is None:
            raise ValueError('关联文书材料时请选择案件')
        if len(self.attachment_ids) != len(set(self.attachment_ids)):
            raise ValueError('材料不能重复')
        return self

    def needs_user_request(self) -> bool:
        from app.agent.grounding import requests_communication_draft
        return self.document_use in {'negotiation', 'complaint'} and not (self.request or narrative_has_request(self.facts)
            or requests_communication_draft(self.facts))

    def packet(self) -> DocumentDraftPacket:
        from app.agent.grounding import requests_communication_draft
        data = self.model_dump(include=set(DocumentDraftPacket.model_fields))
        data['output_format'] = 'communication' if requests_communication_draft(self.request or self.facts) else 'document'
        return DocumentDraftPacket.model_validate(data)


def assemble_document(payload: DocumentGenerationRequest, composition: DocumentComposition) -> dict:
    # Validate again at the trust boundary, including third-party provider implementations.
    packet = payload.packet()
    validate_composition(composition.model_dump_json(include={'facts', 'request'}), packet)
    pending = [part.strip() for part in re.findall(r'[^。；;\n]+[。；;\n]*', payload.facts + '\n' + payload.request)
        if re.search(r'待核实|待核对|未核实|尚未核实|(?:还没|还未|尚未|未|没有)确认|待确认|无法确认', part)]
    conditions = ('\n使用前须核对的原始陈述（逐句摘录，未验证真实性）：\n' + '\n'.join(dict.fromkeys(pending))) if pending else ''
    if packet.output_format == 'communication':
        return dict(kind=payload.kind, title='沟通消息', body=composition.request,
            output_format='communication', missing_fields=[],
            notice='沟通草稿，尚未经过法律专业人员复核；请对照原始信息核对事实、金额和本人意愿。本工具不会自动发送。' + conditions)
    original = DocumentPreviewRequest.model_validate(payload.model_dump(include=set(DocumentPreviewRequest.model_fields)))
    use = payload.document_use
    required = ['sender', 'date'] if use == 'statement' else ['recipient', 'sender', 'date']
    effective_request = composition.request.strip()
    if (use is not None and use != 'statement') or (use is None and original.kind != 'factual_statement'):
        required.insert(1, 'request')
    labels = LABELS | ({'recipient': '接收单位', 'sender': '投诉人'} if use == 'complaint' else {})
    missing = [labels[key] for key in required if not (effective_request if key == 'request' else getattr(original, key))]
    if use == 'complaint' and not payload.counterparty:
        missing.append('被投诉对象')

    def value(key: str) -> str:
        return getattr(original, key) or f'【待填写：{labels[key]}】'

    request_text = effective_request or f"【待填写：{labels['request']}】"
    title = TITLES[original.kind]
    if use == 'negotiation':
        title = {'refund_request': '退款协商函', 'payment_notice': '催款函',
                 'factual_statement': '事项核对函', 'complaint_letter': '争议沟通函'}[original.kind]
    elif use == 'complaint':
        title = '投诉申请书'
    elif use == 'statement':
        title = '情况说明'
    sections = [title]
    if use == 'complaint':
        sections.extend([f"接收单位：{value('recipient')}",
                         f"被投诉对象：{payload.counterparty or '【待填写：被投诉对象】'}"])
    elif use != 'statement' or original.recipient:
        sections.append(f"致：{value('recipient')}")
    if original.subject:
        sections.append(f'事项：{original.subject}')
    if use == 'complaint':
        sections.extend([f"投诉请求：\n{request_text}",
                         f'事实与争议经过：\n{composition.facts}'])
    else:
        sections.append(composition.facts)
        if use == 'negotiation':
            sections.append(f"为处理上述事项，提出以下请求：\n{request_text}")
        elif effective_request or (use is None and original.kind != 'factual_statement'):
            sections.append(request_text)
    # An amount in the narrative may be a payment, not the amount being claimed.
    # Never infer a refund balance or turn absent optional details into required blanks.
    if original.amount:
        sections.append(f'涉及金额（请核对其含义）：{original.amount}')
    if original.deadline:
        sections.append(f'期望处理时间：{original.deadline}')
    sender_label = '投诉人' if use == 'complaint' else '说明人' if use == 'statement' else '提交人'
    sections.append(f"{sender_label}：{value('sender')}\n日期：{value('date')}")
    return dict(
        kind=original.kind, title=title, body='\n\n'.join(sections), missing_fields=missing, output_format='document',
        notice='AI草稿，尚未经过法律专业人员复核；请对照原始填写内容核对事实与请求，补齐必要信息后使用。模型可能遗漏或错误改写事实；本工具不会自动发送，请及时下载保存。' + conditions,
    )
