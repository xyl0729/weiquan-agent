"""AI draft assembly without case/session access or draft persistence."""
from typing import Literal

from pydantic import model_validator

from app.api.schemas import CustomProviderRequest
from app.providers.document_drafting import DocumentComposition, DocumentDraftPacket, validate_composition
from app.tools.documents import preview_document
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
    generated = original.model_copy(update={'facts': composition.facts, 'request': composition.request})
    result = preview_document(generated)
    result['missing_fields'] = preview_document(original)['missing_fields']
    result['body'] += '\n\n原始填写事实（请逐项核对）：\n' + original.facts
    result['notice'] = 'AI草稿，请核对后使用。模型可能遗漏或错误改写事实，输出检查不能保证全部语义准确。' + result['notice']
    return result
