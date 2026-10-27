"""Read-only text differences with the same owned material boundaries as other tools."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.attachments.service import AttachmentService
from app.auth.dependencies import require_write_principal
from app.auth.principal import Principal
from app.deps import get_attachment_service
from app.tools.document_comparison import ComparisonTooComplex, comparison_text, compare_documents
from app.tools.schemas import clean_text

router = APIRouter(prefix='/api/tools/documents', tags=['document comparison'])


class ComparisonSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120, strict=True)
    text: str | None = Field(default=None, max_length=12000, strict=True)
    attachment_id: UUID | None = None

    @field_validator('name')
    @classmethod
    def safe_name(cls, value):
        value = clean_text(value, multiline=False)
        if not value:
            raise ValueError('请填写版本名称')
        return value

    @field_validator('text')
    @classmethod
    def safe_body(cls, value):
        return comparison_text(value) if value is not None else None

    @model_validator(mode='after')
    def one_source(self):
        if (self.text is None) == (self.attachment_id is None):
            raise ValueError('每版请选择粘贴文字或一份已确认附件')
        return self


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    before: ComparisonSource
    after: ComparisonSource


@router.post('/compare')
def compare(payload: ComparisonRequest, principal: Principal = Depends(require_write_principal),
            attachments: AttachmentService = Depends(get_attachment_service)):
    def resolve(source):
        if source.text is not None:
            return dict(name=source.name, text=source.text, origin='pasted_text', attachment_id=None)
        record = attachments.get(str(source.attachment_id), owner_id=principal.user_id)
        if record.status not in ('confirmed', 'bound'):
            raise HTTPException(409, detail={'code': 'material_confirmation_required', 'message': '请先核对并确认附件文字'})
        return dict(name=source.name, text=record.confirmed_text or '', origin='confirmed_attachment',
            attachment_id=str(source.attachment_id))
    try:
        return compare_documents(resolve(payload.before), resolve(payload.after))
    except ComparisonTooComplex as exc:
        raise HTTPException(413, detail={'code': 'comparison_too_complex', 'message': str(exc)}) from None
    except ValueError:
        raise HTTPException(422, detail={'code': 'comparison_input_invalid',
            'message': '请核对版本名称、正文或已确认附件；每版最多12000字符、500行'}) from None
