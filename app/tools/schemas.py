"""Bounded inputs for stateless tools; never accept credentials as material."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.cases.progress_schemas import SECRET_TEXT


def clean_text(value: str, *, multiline: bool = True) -> str:
    if any(ord(c) < 32 and (not multiline or c not in '\r\n\t') for c in value) or '\x7f' in value:
        raise ValueError('请移除控制字符')
    if SECRET_TEXT.search(value):
        raise ValueError('请移除疑似访问凭据')
    return value.replace('\r\n', '\n').replace('\r', '\n').strip()


class MaterialReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: str | None = Field(default=None, max_length=12000, strict=True)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)

    @field_validator('text')
    @classmethod
    def safe_text(cls, value):
        return clean_text(value) if value is not None else None

    @model_validator(mode='after')
    def one_source(self):
        if bool(self.text) == bool(self.attachment_ids):
            raise ValueError('请选择粘贴文字或已确认材料中的一种来源')
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError('材料不能重复')
        return self


DocumentKind = Literal['refund_request', 'payment_notice', 'factual_statement', 'complaint_letter']


class DocumentPreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: DocumentKind
    sender: str = Field(default='', max_length=120, strict=True)
    recipient: str = Field(default='', max_length=120, strict=True)
    subject: str = Field(default='', max_length=200, strict=True)
    facts: str = Field(min_length=1, max_length=4000, strict=True)
    request: str = Field(default='', max_length=2000, strict=True)
    amount: str = Field(default='', max_length=80, strict=True)
    deadline: str = Field(default='', max_length=100, strict=True)
    date: str = Field(default='', max_length=40, strict=True)

    @field_validator('facts', 'request')
    @classmethod
    def safe_long_text(cls, value):
        return clean_text(value)

    @field_validator('sender', 'recipient', 'subject', 'amount', 'deadline', 'date')
    @classmethod
    def safe_short_text(cls, value):
        return clean_text(value, multiline=False)

    @model_validator(mode='after')
    def actual_facts(self):
        if not self.facts:
            raise ValueError('请填写已知事实')
        return self
