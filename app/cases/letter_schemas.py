"""A user's negotiation text, never a replacement for the original advice."""
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel,ConfigDict,Field,field_validator
from app.cases.progress_schemas import SECRET_TEXT


def letter_text(value,*,title=False):
    maximum=80 if title else 12000
    if not isinstance(value,str) or not value.strip() or len(value)>maximum:
        raise ValueError('文书标题或正文为空、类型错误或超过长度限制')
    if any(ord(c)<32 and (title or c not in '\r\n\t') for c in value) or SECRET_TEXT.search(value):
        raise ValueError('文书包含控制字符或疑似访问凭据，请移除后保存')
    return value.strip() if title else value.replace('\r\n','\n').replace('\r','\n')


class LetterSaveRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_latest_turn_id:UUID
    plan_turn_id:UUID
    expected_revision:int=Field(ge=0,strict=True)
    title:str=Field(min_length=1,max_length=80,strict=True)
    body:str=Field(min_length=1,max_length=12000,strict=True)

    @field_validator('title')
    @classmethod
    def valid_title(cls,value):return letter_text(value,title=True)

    @field_validator('body')
    @classmethod
    def valid_body(cls,value):return letter_text(value)


class LetterDraft(BaseModel):
    title:str
    body:str
    revision:int=Field(ge=0)
    updated_at:datetime|None=None


class SavedLetter(BaseModel):
    plan_turn_id:str
    title:str
    revision:int=Field(ge=1)
    updated_at:datetime
    is_current:bool


class LetterResponse(BaseModel):
    session_id:str
    latest_turn_id:str
    active_plan_turn_id:str|None
    plan_turn_id:str|None
    is_current:bool
    unavailable_reason:str|None
    source_text:str|None
    required_before_send:list[str]=Field(default_factory=list)
    draft:LetterDraft|None
    saved_drafts:list[SavedLetter]=Field(default_factory=list)
