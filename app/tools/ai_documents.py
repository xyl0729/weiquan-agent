"""AI draft assembly without case/session access or draft persistence."""
from typing import Literal

from pydantic import model_validator

from app.api.schemas import CustomProviderRequest
from app.providers.document_drafting import DocumentComposition, DocumentDraftPacket, validate_composition
from app.tools.documents import LABELS, TITLES
from app.tools.schemas import DocumentPreviewRequest


class DocumentGenerationRequest(DocumentPreviewRequest):
    tone: Literal['plain', 'firm', 'polite'] = 'plain'
    provider_id: Literal['fake', 'deepseek', 'qwen'] | None = None
    custom_provider: CustomProviderRequest | None = None

    @model_validator(mode='after')
    def exclusive_model_source(self):
        if self.provider_id is not None and self.custom_provider is not None:
            raise ValueError('平台模型和自有API不能同时选择')
        return self

    def packet(self) -> DocumentDraftPacket:
        return DocumentDraftPacket.model_validate(self.model_dump(include=set(DocumentDraftPacket.model_fields)))


def assemble_document(payload: DocumentGenerationRequest, composition: DocumentComposition) -> dict:
    # Validate again at the trust boundary, including third-party provider implementations.
    validate_composition(composition.model_dump_json(include={'facts', 'request'}), payload.packet())
    original = DocumentPreviewRequest.model_validate(payload.model_dump(include=set(DocumentPreviewRequest.model_fields)))
    required = ['recipient', 'sender', 'date']
    effective_request = composition.request.strip() or original.request.strip()
    if original.kind != 'factual_statement':
        required.insert(1, 'request')
    missing = [LABELS[key] for key in required if not (effective_request if key == 'request' else getattr(original, key))]

    def value(key: str) -> str:
        return getattr(original, key) or f'【待填写：{LABELS[key]}】'

    title = TITLES[original.kind]
    sections = [title, f"致：{value('recipient')}"]
    if original.subject:
        sections.append(f'事项：{original.subject}')
    sections.append(f'事实经过：\n{composition.facts}')
    if effective_request or original.kind != 'factual_statement':
        sections.append(f"具体请求：\n{effective_request or value('request')}")
    # An amount in the narrative may be a payment, not the amount being claimed.
    # Never infer a refund balance or turn absent optional details into required blanks.
    if original.amount:
        sections.append(f'涉及金额（请核对其含义）：{original.amount}')
    if original.deadline:
        sections.append(f'期望处理时间：{original.deadline}')
    sections.append(f"提交人：{value('sender')}\n日期：{value('date')}")
    return dict(
        kind=original.kind, title=title, body='\n\n'.join(sections), missing_fields=missing,
        notice='AI草稿，请对照原始填写内容核对事实与请求，补齐必要信息后使用。模型可能遗漏或错误改写事实；本工具不会自动发送，请及时下载保存。',
    )
