"""Server-configured Qwen, sharing strict fact and grounded-answer validation."""
from app.providers.custom import OpenAICompatibleProvider


class QwenProvider(OpenAICompatibleProvider):
    name = "qwen"

    def __init__(self, **kwargs):
        # The validated fast, non-thinking route is the platform option.
        super().__init__(reasoning_enabled=False, **kwargs)
