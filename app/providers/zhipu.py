"""BigModel's free GLM endpoint, sharing the existing grounded-answer checks."""
from app.providers.custom import OpenAICompatibleProvider


class ZhipuProvider(OpenAICompatibleProvider):
    name = 'zhipu'

    def __init__(self, **kwargs):
        super().__init__(model='glm-4.7-flash',
                         base_url='https://open.bigmodel.cn/api/paas/v4',
                         reasoning_enabled=False, **kwargs)

    def _prepare_request_payload(self, payload):
        body = super()._prepare_request_payload(payload)
        body['thinking'] = {'type': 'disabled'}
        if 'temperature' in payload:
            body['temperature'] = payload['temperature']
        return body
