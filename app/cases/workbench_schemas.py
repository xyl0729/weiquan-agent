"""Bounded personal case records, separate from legal findings."""
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.tools.schemas import clean_text


class TextRecord(BaseModel):
    model_config = ConfigDict(extra='forbid')

    @field_validator('*', mode='before')
    @classmethod
    def safe_strings(cls, value, info):
        if not isinstance(value, str):
            return value
        value = clean_text(value, multiline=info.field_name in {'purpose', 'notes', 'gaps'})
        if info.field_name in {'title', 'name'} and not value:
            raise ValueError('标题或名称不能为空')
        return value


class EvidenceItem(TextRecord):
    id: UUID
    name: str = Field(min_length=1, max_length=160, strict=True)
    purpose: str = Field(default='', max_length=500, strict=True)
    status: Literal['missing', 'collected'] = 'missing'
    attachment_id: UUID | None = None
    notes: str = Field(default='', max_length=1000, strict=True)


class ReminderItem(TextRecord):
    id: UUID
    title: str = Field(min_length=1, max_length=160, strict=True)
    date: date
    done: bool = Field(default=False, strict=True)

    @field_validator('date', mode='before')
    @classmethod
    def date_only(cls, value):
        if type(value) is date and 1900 <= value.year <= 9998:
            return value
        if isinstance(value, str) and len(value) == 10:
            parsed = date.fromisoformat(value)
            if 1900 <= parsed.year <= 9998:
                return parsed
        raise ValueError('请填写1900至9998年的有效日期')


class DocumentVersionMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid')
    output_format: Literal['document', 'communication'] | None = None
    notice: str = Field(default='', max_length=8000, strict=True)
    missing_fields: list[str] = Field(default_factory=list, max_length=50)

    @field_validator('notice')
    @classmethod
    def safe_notice(cls, value):
        return clean_text(value)

    @field_validator('missing_fields')
    @classmethod
    def safe_missing_fields(cls, values):
        if any(not isinstance(value, str) or not value.strip() or len(value) > 160 for value in values):
            raise ValueError('待补信息须为1至160字')
        return [clean_text(value, multiline=False) for value in values]


class DocumentVersion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    title: str = Field(min_length=1, max_length=80, strict=True)
    body: str = Field(min_length=1, max_length=12000, strict=True)
    metadata: DocumentVersionMetadata | None = None
    source_turn_id: UUID
    created_at: datetime


class TimelineEvent(TextRecord):
    id: UUID
    title: str = Field(min_length=1, max_length=160, strict=True)
    happened_on: date | None = None
    notes: str = Field(default='', max_length=1000, strict=True)
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=50)
    confirmed: bool = Field(default=False, strict=True)

    @field_validator('happened_on', mode='before')
    @classmethod
    def event_date(cls, value):
        return ReminderItem.date_only(value) if value is not None else None


class ClaimLink(TextRecord):
    evidence_id: UUID
    relation: Literal['supports', 'opposes', 'related']
    locator: str = Field(default='', max_length=160, strict=True)


class ClaimItem(TextRecord):
    id: UUID
    title: str = Field(min_length=1, max_length=160, strict=True)
    gaps: str = Field(default='', max_length=1000, strict=True)
    links: list[ClaimLink] = Field(default_factory=list, max_length=50)


class WorkbenchData(BaseModel):
    model_config = ConfigDict(extra='forbid')
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=50)
    reminders: list[ReminderItem] = Field(default_factory=list, max_length=50)
    versions: list[DocumentVersion] = Field(default_factory=list, max_length=20)
    timeline: list[TimelineEvent] = Field(default_factory=list, max_length=100)
    claims: list[ClaimItem] = Field(default_factory=list, max_length=30)

    @model_validator(mode='after')
    def unique_items(self):
        for rows in (self.evidence, self.reminders, self.versions, self.timeline, self.claims):
            if len({row.id for row in rows}) != len(rows):
                raise ValueError('条目编号不能重复')
        evidence_ids = {item.id for item in self.evidence}
        references = [event.evidence_ids for event in self.timeline]
        references += [[link.evidence_id for link in claim.links] for claim in self.claims]
        for ids in references:
            if len(set(ids)) != len(ids):
                raise ValueError('同一条目不能重复关联同一证据')
            if not set(ids) <= evidence_ids:
                raise ValueError('只能关联当前案件证据台账中的记录，请先移除已删除的证据引用')
        return self


class WorkbenchSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_latest_turn_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    evidence: list[EvidenceItem] = Field(max_length=50)
    reminders: list[ReminderItem] = Field(max_length=50)
    # Omission by older clients preserves existing notes; [] explicitly clears.
    timeline: list[TimelineEvent] | None = Field(default=None, max_length=100)
    claims: list[ClaimItem] | None = Field(default=None, max_length=30)

    @model_validator(mode='after')
    def unique_items(self):
        WorkbenchData(evidence=self.evidence, reminders=self.reminders,
                      timeline=self.timeline or [], claims=self.claims or [])
        return self


class VersionSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_latest_turn_id: UUID
    expected_revision: int = Field(ge=0, strict=True)
    title: str = Field(min_length=1, max_length=80, strict=True)
    body: str = Field(min_length=1, max_length=12000, strict=True)
    metadata: DocumentVersionMetadata | None = None

    @field_validator('title', 'body')
    @classmethod
    def safe_text(cls, value, info):
        value = clean_text(value, multiline=info.field_name == 'body')
        if not value:
            raise ValueError('标题和正文不能为空')
        return value
