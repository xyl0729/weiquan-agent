from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.auth.errors import AuthError


class TrialIdentityLimitError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "trial_identity_limit_exceeded",
            "当前网络环境的试用领取次数已达上限",
            status_code=429,
        )


class TrialIdentityRequiredError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "trial_identity_required",
            "请先开始试用",
            status_code=401,
        )


class TrialUnavailableError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "trial_unavailable",
            "当前仅限受邀或已注册账户登录使用，暂未开放匿名试用",
            status_code=403,
        )


class TrialModelSelectionForbiddenError(AuthError):
    def __init__(self) -> None:
        super().__init__(
            "trial_model_selection_forbidden",
            "匿名试用仅支持平台预设模型，不支持自定义或切换模型",
            status_code=403,
        )


class TrialIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=36, max_length=36)
    token_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    ip_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_version: str = Field(min_length=1, max_length=100)
    created_at: datetime
    expires_at: datetime


class TrialStartResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    identity: TrialIdentity
    cookie_value: str | None = None
    created: bool
