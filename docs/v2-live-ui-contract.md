# Vue v2 真实流程接入契约

## 现有基础（主会话已实现）

- frontend/src/api/client.ts：重导出所有账户/隐私/历史/附件API，增加 consultStream(payload, {trial?, signal?, onStage?})。
- frontend/src/api/http.js + http.d.ts：从原 app/web/js/api.js 迁移，保留严格响应校验和安全错误映射；CSRF仅内存，同源Cookie。API错误显示 userMessage，不显示原始body/usage/模型信息。
- frontend/src/api/account-types.ts：账户、政策、验证码配置、附件复核类型。
- frontend/src/composables/useConsultation.ts：createConsultation() 返回 Vue refs 与实际操作方法，不依赖fixtures。identity=guest/trial/account/local；busy为咨询流，working为登录/附件/历史等互斥操作；initialized前不能发送。
- 现有 tests/api.test.mjs 和 tests/session.test.mjs，运行 node --test tests/*.test.mjs。

## 页面接入要求

1. 保留已有预览：?preview=1&screen=home/case&variant=... 才挂载 PreviewApp。默认主入口挂载真实应用。不得把 fixtures 导入真实应用或真实视图。
2. 复用返工后的视觉和组件，不重造风格。HomeView/CaseView目前是预览容器，可保留，并新建 live/ 页面；不要同时写死场景事实和请求真实数据。
3. 初始化先 runtime-config（local_full_test可直用；account不能在API失败时降级成本地权限），再privacy及account探测。访客仅能明确同意政策后领取试用；试用不支持附件/历史。额度由quota显示，不写死次数。local不显示“试用剩余3次”。
4. 登录、注册（8-128密码）、6位邮箱验证码、重发、忘记密码、reset token改密、退出。登录成功刷新CSRF（client.loginAccount内置）。已有app/web/js/auth.js可作为流程参考，不能在界面暴露邮箱验证码/token。
5. 人机验证：getCaptchaConfig。local/test disabled时无需外部脚本。production enabled时不能绕过或假造token；现有captcha.js是已批准的阿里云SDK集成，服务器CSP明确对白名单SDK开口，不得再添加新来源。保留原验证流程或显式在不可用时禁用注册/领取试用并说明原因，不能把缺失能力当已完成。
6. 政策弹窗完整纯文本、版本、未预勾选同意框；注册、试用和注册用户新版政策确认都需要实际提交。使用session.acceptPolicy处理咨询前更新。
7. 左侧历史使用sessions refs及openSession/deleteSession；删除要显式确认；newCase不删除旧记录。退出/换账户清空可见历史、附件及正文。
8. 咨询由session.send执行；真实StageEvent驱动进度（禁止用模拟定时器），pending时禁重复发送及切换冲突操作；网络失败保留draft，不能自动POST重试。成功显示返回turns，new_case显示用户可选择的新咨询入口。
9. AssistantTurn复用真实ConsultResponse；话术、法条正文纯文本。给最新方案右栏传latestPlan，不能用追问覆盖判断。右栏没有可证事实时不显示金额/在职状态等演示值。
10. 附件选择PDF/PNG/JPEG最多3份，upload→review_required→显示每页blocks及警告→用户编辑全文→confirmAttachment→confirmed后才可send。processing轮询getAttachment（有上限，取消卸载定时器），failed显示安全错误，可移除。API要求multipart file字段。绑定历史附件只显示只读confirmed_text，不再重复绑定。
11. 降级“重新生成”按钮需要真实API，当前独立后端任务正在实现 /api/sessions/{session_id}/turns/{turn_id}/regenerate；在端点就绪前不可伪装成功。只对最新可重生成轮次开放，替换同一轮，不追加用户消息。
12. 保留移动端资料/历史抽屉、键盘、关闭按钮和焦点恢复；禁v-html/innerHTML/eval、inline style、localStorage/sessionStorage及外部字体。

## 后端/打包交接

目前app.main.WEB_ROOT仍是app/web旧版；前端默认build到frontend/dist，不覆盖旧文件。主会话负责安全切换服务入口和契约测试，不由视觉/接入agent直接清空app/web。
UI交付时运行typecheck/build/全部frontend tests，并提供新增真实流程浏览器用例。未经用户确认，不部署。

## 最新补充：同轮重新生成已接到state

主会话新增client.regenerateTurn(sessionId,turnId)及session.regenerateLatest()。后者仅local/account可用，要求最新degraded答复，原位替换同一turn、不新增用户消息/时间，不自动重发consult。working表示请求中。结果仍degraded时说明模型仍暂不可用，保留现有方案；不要显示成功。UI直接调用此方法；服务端有次数/冷却限制。

## 用户可见模型参与说明（2026-09-29）

用户要求能判断是否调用大模型。真实答复现以 GenerationDisclosure 展示按轮生成说明，不显示原始 provider/model/request_id、token 数或费用。该说明是既有内部用量展示禁令的有限用户语义补充，不是公开内部统计。

判定：fake 明确本地演示未调用真实模型；当前支持的真实 DeepSeek 有正的有限 total_tokens 时说明“本轮有大模型参与”；degraded 同时说明规则整理与处理未完整完成；缺少记录、零用量或未知provider均不宣称已调用或未调用。不能仅凭配置、request_id、动画或degraded=false认定成功调用。

限制：当前usage是轮次合计，没有按事实理解/正文成文的公开阶段记录，因此不声称“全文由模型生成”，不展示未经证实的阶段归因。若未来需要逐阶段是否发起请求/成功/失败，须新增后端结构化执行凭据，不得前端猜测。模拟模式的UI截图不能证明真实模型调用。

## 2026-10-02 输入长度契约修复

真实Vue调用 `/api/runtime-config?include_limits=true` 获取 `max_message_length` 与 `trial_max_message_length`，限制与后端Settings一致。默认无参数响应保持原identity_mode结构，兼容旧前端精确字段校验。只公开两个整数上限，不泄漏秘密。

新版客户端校验两个上限必须同时存在且在服务端允许范围；状态层与输入框共用动态上限，超长发送在发起请求前拒绝，原草稿保留，不静默截断。旧服务无扩展字段时使用原默认4000/3000兼容值，而非20000。

新增服务端自定义650/350的配置测试、客户端畸形/部分字段拒绝测试、状态层超长拒绝与草稿保留测试。前端76项通过、typecheck/build通过。尚需同步最新本地进程重启以加载新后端配置响应；真实端到端测试使用独立新进程。
