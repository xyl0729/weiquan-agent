# 自有API与模型切换契约（2026-10-23）

平台支持DeepSeek-V4.1-Flash-1017（deepseek-flash）和Qwen3.8-27B（qwen3.8-27b）。部署默认由LLM_PROVIDER指定，local+fake演示保留。登录／本地可使用自己的兼容API，平台不保存凭据或自动切换在线供应商。用户要求删除无效接口后，当前预设仅DeepSeek和千问Qwen3.8-27B；旧转发／OpenRouter默认许可和本机测试凭据已移除。

1. GET /api/providers/custom/config返回enabled、allowed_hosts、default_model、default_base_url、protocol及presets，无秘密。默认许可api.deepseek.com、api.openai.com、maas.qianwenaiapi.com；千问地址为https://maas.qianwenaiapi.com/compatible-mode/v1，其他域名不额外放行该路径。
2. custom_provider为base_url、model、api_key、data_processing_accepted:true及可选reasoning_enabled。默认服务不传对象；仅当前请求注入模型，不修改全局实例。千问Qwen以enable_thinking控制可选推理，Kimi等强制推理模型按供应商能力；内部思考不作案情事实或用户答复。
3. POST /api/providers/custom/test必须明确同意，需登录／本地、CSRF和当前隐私政策；只发合成JSON，不发案情。保存配置不联网。密钥仅当前标签页内存，刷新／退出／换号／显式停用清除，不进入turns、数据库、审计或浏览器持久存储。
4. 咨询和SSE可选该对象，试用接口不接受；自有API不扣平台额度，身份、隐私、所有权、并发／超时、法律引用边界照常执行。不跟随重定向、不允许URL秘密或内网地址。
5. 同轮重生成可选当前配置，历史自有API记录没有当前凭据不能后台重试。冻结事实与法条，不改变本轮记录身份；失败保持原答复。
6. provider_error_code只允许固定安全码，不转发上游原文。regeneration_available=false表示不能只重成文；未绑定材料及原草稿保留，服务恢复后由用户手动重发，不自动请求。

前端由Antigravity实施并由主代理独立验收；用户最终要求恢复原白底墨蓝界面，后端与上述功能保留。smoke_qianwen.py默认dry-run，显式live还需确认未过期免费额度，限制模型、请求数与保守token上界。官方DeepSeek持久预算上界0.449708元，本轮不再追加调用。当前实际模型、费用及验证边界见[验收记录](v2-acceptance-2026-10-23.md)。

## 平台模型快捷菜单

GET /api/providers返回providers数组，每项包含id、display_name、model、available、unavailable_reason、offline和is_default，且有且仅有一个默认项。生产只列deepseek与qwen，本地可列fake；未配置对应服务端密钥的项禁用，不回退到其他在线供应商。

咨询、SSE、试用咨询及同轮重生成可传provider_id（deepseek、qwen；fake仅非生产）。不传时用服务端默认；与非空custom_provider互斥。平台请求只传模型ID，不向浏览器分发服务端密钥；注册和试用平台额度仍正常扣减。切换仅影响下一次手动提交，不发送模型请求、不修改历史事实、草稿或已核对材料。自有API模式切回平台时停用自有配置。

平台Qwen配置：QWEN_API_KEY、QWEN_MODEL=qwen3.8-27b、QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1。生产LLM_PROVIDER=qwen时必须配置Qwen密钥，不强制配置DeepSeek密钥；生产仍要求HTTPS、身份、配额、隐私及严格的输出校验。测试真实模型以后使用Qwen，官方DeepSeek预算冻结。

菜单仅借鉴紧凑列表交互，保留原白底墨蓝页面，不增加没有真实后端能力的推理档位、权限或Fast开关。真实Qwen出现过非对象JSON成文返回，仍拒绝并安全降级；一次成功调用不证明其稳定性。
