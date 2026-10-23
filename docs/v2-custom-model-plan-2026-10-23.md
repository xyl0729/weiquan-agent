# 自有API与模型切换实施计划

用户2026-10-23授权：保留默认DeepSeek-V4.1-Flash-1017，并在有必要时加入自有API／模型切换。新增前恢复分支为`checkpoint/v2-before-custom-models-20261023`（`e84629b`），此前完整1454项pytest、152项Node及构建通过。

## 产品行为

- 默认服务保持DeepSeek。登录用户及本地模式可选择“自有API”，填写兼容OpenAI Chat Completions的Base URL、模型ID与API Key；游客试用使用默认服务。
- Base URL支持HTTPS根地址、`/v1`或`/api/v1`。运营者通过`CUSTOM_LLM_ALLOWED_HOSTS`维护精确域名许可，初始为api.deepseek.com、api.openai.com、openrouter.ai和用户指定的ps.air-outer.com；不允许任意内网、重定向、URL内凭据或查询参数。域名许可不是对转发商的背书。
- 密钥只在当前标签页内存和当前HTTPS请求中使用；不保存到数据库、浏览器持久存储、审计、日志或Git；退出／换号清除。保存设置不自动调用模型，“测试连接”仅发送合成JSON检查，不发送案情。
- 用户明确同意把咨询与已确认材料发送到所填服务后才可启用。界面显示实际模型；更换模型不自动发送、不丢草稿、不串案。
- 自有API不消耗平台模型额度；账户身份、隐私同意、CSRF、服务暂停、并发队列、超时、附件所有权及法律依据白名单照常适用。错误不自动回退到其他在线服务。
- 同轮重新生成需要再次提供当前自有API配置，不保存秘密以供后台重试。重新生成仍使用冻结事实和法条，仅改写允许的文本。

## 前后端契约

1. `GET /api/providers/custom/config` → `{enabled:boolean, allowed_hosts:string[], default_model:string, default_base_url:string, protocol:"chat_completions", presets:[]}`，无秘密。presets包含OpenRouter：`{id:"openrouter",display_name:"OpenRouter 免费模型",base_url:"https://openrouter.ai/api/v1",model:"xingchen-agi/xing4.0-29b-a4b:free",reasoning_enabled:true}`。
2. `custom_provider`请求对象：`{base_url:string, model:string, api_key:string, data_processing_accepted:true, reasoning_enabled?:boolean}`。省略或null使用默认服务；reasoning_enabled默认false，只向OpenRouter发送通用reasoning参数。
3. `POST /api/providers/custom/test`直接接收该对象；仅登录／本地、CSRF及隐私同意后可用。成功`{connected:true, provider:"custom", model:string}`；失败统一安全错误，不转发上游原文。
4. `POST /api/consult`及`/api/consult/stream`增加可选`custom_provider`。试用接口不增加此字段；给试用接口传入会422。
5. `POST /api/sessions/{session}/turns/{turn}/regenerate`增加可选JSON体`{custom_provider?:...}`；无体保持旧行为。
6. 降级答复增加可选`provider_error_code`，仅返回固定许可的限流、认证／拒绝、超时、不可用、繁忙、格式、配置或网络错误码，绝不返回上游原文。旧记录缺省null；成功重新生成清空旧错误码。
7. 新增可选`regeneration_available:boolean|null`：仅有冻结成文快照的最新轮可以同轮重新成文；理解失败为false。旧记录缺省null兼容。理解失败未绑定材料时，前端保留本轮未绑定材料与草稿，允许用户在服务恢复后手动提交，不自动重发；已绑定材料不重复发送。turns和历史状态不得保存custom_provider密钥副本。

## 实施与验收

1. 最小扩展现有结构化JSON模型适配器，保持DeepSeek请求不变；通用接口不发送DeepSeek专用参数，按推理模型能力选择输出长度字段；关闭自动重试和重定向。
2. 增加请求级模型注入，复用现有并发执行器；测试隔离两个用户／两个密钥交错使用，不修改全局模型解析器。
3. 先红测URL、凭据泄漏、认证／CSRF／隐私、默认／自有API咨询、材料续问、配额与重新生成，再实现。
4. 前端按用户指定交给Google Antigravity，保持白底墨蓝；主代理独立审查、运行Node／构建／浏览器及最新全量PostgreSQL验收。
5. 用户提供的测试密钥仅以Windows DPAPI加密保存在用户本地应用数据目录，不进入仓库；合成探测Chat与Responses目前均返回401 unauthorized client detected，不能把它称为模型接入成功。用户可补充接口权限／文档，开发继续。

DeepSeek真实测试预算仍独立计账，累计保守上界0.449708元，本轮不再发DeepSeek付费测试。转发接口测试获得单独不限额授权，但仅做必要的合成验证。

用户后续提供OpenRouter免费模型并希望参考Codex／Claude Code／DeepSeek Harness／WorkBuddy等桌面端的布局与配色。新增OpenRouter预设、`/api/v1`合法路径和显式推理开关；最终用户可见回答只使用通过法律／事实校验的结构化content。原始reasoning_details仅可在合成协议探测中检查是否存在，不作为案情事实或法条、不得写入用户记录。独立API调用每轮由后端显式构造有界案情上下文，不进行工具调用续写，不能把思考文本混作聊天正文。

实际测试：OpenRouter合成JSON连接探测曾成功，真实材料咨询首轮收到429并立即停止；未通过10轮材料验收，不能据此认定该免费服务稳定。`scripts/smoke_openrouter.py`默认不联网，显式启用后先核对指定模型价格为零，只允许该模型和最多24次请求，不自动重试或切到付费模型。

用户随后授权试用其他免费模型，新增Flint与Nemotron Super VL聊天预设。它们启用推理的合成JSON连接均HTTP200、usage.cost=0；Flint复杂材料首轮触发结构化输出校验失败，不能凭连接测试认定完整兼容。嵌入模型Nemotron-3.5-Embed-8B单独验证，不加入聊天预设，不替换既有本地法条检索；最新实测范围以最终验收记录为准。
