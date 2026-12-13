from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config import KADO_FREE_TRIAL_PROVIDER, SILICONFLOW_FREE_TRIAL_PROVIDER


POLICY_PATH = Path(__file__).with_name("policy.zh-CN.txt")


@dataclass(frozen=True, slots=True)
class PrivacyPolicy:
    version: str
    text: str

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("隐私政策版本不能为空")
        if not self.text.strip():
            raise ValueError("隐私政策正文不能为空")


def load_privacy_policy(*, version: str, trial_provider: str | None = None) -> PrivacyPolicy:
    supplier = {
        SILICONFLOW_FREE_TRIAL_PROVIDER: '硅基流动提供的 Xing4.1-Preview 限时免费模型',
        KADO_FREE_TRIAL_PROVIDER: 'Kado 转发的 Managed Free 免费模型',
        'deepseek': 'DeepSeek 官方 Flash 模型（由站点承担调用费用）',
    }.get(trial_provider, 'OpenRouter 转发的 NVIDIA 免费模型')
    return PrivacyPolicy(
        version=version.strip(),
        text=POLICY_PATH.read_text(encoding="utf-8").strip().replace('{trial_supplier}', supplier),
    )

