"""Typed user work records; these never change the generated legal advice."""
from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ActionStatus = Literal['pending', 'in_progress', 'done']
# Chinese prose can directly precede a credential; Unicode \b treats both as
# word characters, so use an explicit ASCII token boundary instead.
SECRET_TEXT = re.compile(r'(?i)(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_.-]{12,}|bearer\s+[A-Za-z0-9._-]{12,})')


def checked_notes(value: str) -> str:
    if not isinstance(value, str) or len(value) > 1000:
        raise ValueError('办理结果必须是1000字以内的文字')
    if any(ord(c) < 32 and c not in '\n\r\t' for c in value) or SECRET_TEXT.search(value):
        raise ValueError('办理结果包含控制字符或疑似访问凭据，请移除后保存')
    return value.replace('\r\n', '\n').replace('\r', '\n')


class CaseActionPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_latest_turn_id: UUID
    plan_turn_id: UUID
    order: int = Field(ge=1, le=100, strict=True)
    expected_revision: int = Field(ge=0, strict=True)
    status: ActionStatus | None = None
    notes: str | None = Field(default=None, max_length=1000, strict=True)

    @field_validator('notes')
    @classmethod
    def notes_are_safe(cls, value):
        return checked_notes(value) if value is not None else None

    @model_validator(mode='after')
    def explicit_change(self):
        changed = self.model_fields_set & {'status','notes'}
        if not changed or any(getattr(self,key) is None for key in changed):
            raise ValueError('请选择要保存的进度或办理结果，不能提交null')
        return self


class CaseActionView(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order: int = Field(ge=1, le=100)
    text: str
    status: ActionStatus = 'pending'
    notes: str = ''
    revision: int = Field(default=0, ge=0)
    updated_at: datetime | None = None
    completed_at: datetime | None = None


class CaseActionsResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_id: str
    latest_turn_id: str
    scenario_id: str | None
    plan_turn_id: str | None
    unavailable_reason: str | None = None
    actions: list[CaseActionView] = Field(default_factory=list)


class CaseExportResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    session_id: str
    latest_turn_id: str
    plan_turn_id: str | None
    filename: str
    media_type: Literal['text/markdown'] = 'text/markdown'
    content: str = Field(max_length=250000)
    generated_at: datetime
