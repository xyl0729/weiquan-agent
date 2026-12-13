from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator


class CaseMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revision: int = Field(default=0, ge=0, strict=True)
    title: str | None = Field(default=None, min_length=1, max_length=80)
    pinned: StrictBool = False
    archived: StrictBool = False


class CaseMetadataPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, strict=True)
    title: str | None = Field(default=None, min_length=1, max_length=80)
    pinned: StrictBool | None = None
    archived: StrictBool | None = None

    @field_validator("title", mode="before")
    @classmethod
    def clean_title(cls, value):
        if isinstance(value, str):
            if any(ord(char) < 32 and not char.isspace() for char in value):
                raise ValueError("标题包含不可显示的字符")
            value = re.sub(r"\s+", " ", value).strip()
            value = re.sub(r"(?i)\bsk-[A-Za-z0-9_.-]{12,}", "[已隐藏密钥]", value)
        return value

    @model_validator(mode="after")
    def explicit_changes(self):
        if not self.model_fields_set - {"expected_revision"}:
            raise ValueError("请选择需要更新的属性")
        if any(getattr(self, key) is None for key in self.model_fields_set & {"pinned", "archived"}):
            raise ValueError("状态不能为null")
        return self


class FactReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_latest_turn_id: UUID
    expected_scenario_id: str = Field(min_length=1, max_length=100)
    updates: dict[str, Any] = Field(min_length=1, max_length=20)

    @field_validator("updates")
    @classmethod
    def bounded_scalars(cls, values):
        for key, value in values.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", key):
                raise ValueError("事实名称无效")
            if value is not None and type(value) not in (str, int, float, bool):
                raise ValueError("事实必须是单一值")
            if isinstance(value, str) and (len(value) > 1000 or re.search(r"(?i)\bsk-[A-Za-z0-9_.-]{12,}", value)):
                raise ValueError("事实文本未通过检查")
        return values
