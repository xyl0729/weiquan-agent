# 法规快翻与AI文书起草实施计划

用户要求快速翻页、AI生成文书，并授权继续增加实用功能、优化助手。当前5562条法规库及本地默认Qwen已启用，基线e165751，检查点checkpoint/before-drafting-pagination-20261025保留。用户已经给定目标和继续实施授权，本轮按brainstorming梳理既有约束、writing-plans记录设计、SDD分任务实现和TDD验收，不重复发起方案批准。

## 范围与设计

1. 法规页增加首页/末页、紧凑页码、输入页码跳转、10/20/50条每页；搜索/分类变化重置页码，翻页成功回到结果顶部，边界和空结果正确，不因输入页码立即连发请求。保留当前白底墨蓝设计，补复制单条法条（含官方来源）。
2. 现有文书页只是本地模板；保留该免费入口，增加显式AI生成。沿用当前平台模型或用户当次自有API，用户主动点击才请求；离线fake不得伪装AI。生成后继续使用已有编辑/复制/下载，允许调整语气plain/firm/polite。新增投诉申请模板，与现有退款、催款、情况说明同属个人沟通草稿。
3. AI只根据本次表单起草，缺项留待填写，不自动读历史案件、不保存/发送、不补法律条号、金额日期或胜诉承诺。提示与输出检查双层约束，但不宣称能证明模型所有事实语义。始终保留填写事实供用户核对，出错保留表单，不能静默当模板生成成功。
4. 后端复用平台resolver/custom provider、隐私/CSRF/身份、已有限流/配额预留退款和供应商调用边界；AI调用费用及usage可追溯，普通模板不扣模型额度。接口不创建咨询会话，不改既有案情，不吞供应商异常。
5. 前端实现只能交Google Antigravity；主代理及自己的审查子代理负责后端/代码审查/后台验收。无生产部署、无桌面控制、无DeepSeek真实请求。Qwen真实小量验收仅在必要时使用且不输出密钥，本轮优先mock+本地fake验证，不做稳定性长测。

## 接口合同

POST /api/tools/documents/generate，JSON为原DocumentPreviewRequest字段加tone（plain/firm/polite，默认plain）、provider_id（fake/deepseek/qwen可省略用平台默认）、custom_provider（复用现有CustomProviderRequest，可省略）。provider_id与custom_provider互斥。普通模板POST /api/tools/documents/preview保持原行为。

成功为原预览响应kind/title/body/missing_fields/notice，加generation_mode='ai'、provider_id、model、usage（沿用UsageInfo模型，包含token与可空费用；provider/model为响应顶层字段）、quota（注册用户配额，可省略/为null）。建议body完整个人草稿、标题由服务器按模板固定，不相信模型自封律师/法院身份。新增kind='complaint_letter'。AI失败沿用标准code/message，保留HTTP错误，不返回假成功。非登录生产访客仍不能写，local可用；已确认隐私的账号使用平台模型成功扣一次，失败退款；自有API遵循现有BYOK政策。

GET /api/tools/laws既有offset/limit接口，limit上限从20调整为50；响应不改shape。页码状态和copy均由前端在已有结构内处理。

## Task 1 后端AI文书（独立实现）

- [x] 先红测试本地模板不变、真实AI接口不存在/缺调用，补新provider能力/约束输出模型、结构化起草service、API身份/隐私/额度/失败退款与usage。
- [x] 增加投诉申请类型与plain/firm/polite；不绕过既有限流/费用熔断/总超时，不让fake输出标记AI；用户输入作为不可信数据，不执行上传指令，不编造缺项。
- [x] 目标测试与既有提供商/文书/工具回归，独立审查后提交。

## Task 2 前端（Antigravity）

- [x] 法规快捷分页、每页条数、结果滚动、复制法条；桌面紧凑、手机不溢出，边界与异步状态可访问。
- [x] 按合同接AI生成、当前模型/自有API与语气，保留免费模板、编辑下载、未保存保护、会话/账号切换隔离、失败保留输入；新增投诉申请。
- [x] Node、类型/构建、后台浏览器证据；不调用真实模型、不读取私有凭据、不改后端。

## Task 3 集成与验收（主代理）

- [x] 后端分页上限与实际API分页边界测试；审查前后端差异、测试真实API请求与UI行为，包括快翻页失败不显示错误页码、AI不可用不收费/不清空表单、IME回车不误提交。
- [x] 后端/PostgreSQL、Node、类型构建、后台浏览器完整回归；必要的模型验收按已有授权和额度约束进行，不控制用户桌面。
- [x] 保留法规/咨询基线与原数据；Git凭据扫描、本地提交和干净主目录快进整合，重启本地预览供用户查看；更新Zcode增量部署交接，仍不部署线上。
