# v2 本地交付验收（2026-10-23）

本轮最终本地验收：pytest合计1539通过（后端1468、浏览器71），Node177通过，类型检查与构建通过。未推送、未部署服务器；不代表生产环境验收通过。

## 当前界面与恢复点

用户最终取消桌面风格改版，要求恢复此前界面。已停止Antigravity后续设计任务，App.vue、live.css、tokens.css、PlanDocument.vue、ResponseDocument.vue此前五个视觉文件逐字节恢复为e90c54d白底墨蓝版本；后续仅按用户新要求增加小型平台模型菜单和实际模型说明。原恢复证据.tmp/v2-visual-restoration-20261023.json。试验设计及补丁只留.tmp，不进入候选发布物。千问接入、材料修复、无效端点清理和自有API安全机制保留。平台Qwen后端提交098bdee、最终前端db50cc0，菜单前恢复点checkpoint/v2-before-platform-model-menu-20261023指向89d477e。

原始基线7f0e35f；模型切换前e84629b；本轮视觉恢复基线e90c54d及checkpoint/v2-before-desktop-redesign-20261023；千问后端683865a；恢复界面后的前端集成提交89d477e。完整恢复说明见[Git检查点](v2-git-checkpoints-2026-10-23.md)。原有环境模板修改和本地临时脚本未纳入提交。

## 已修复与已接入

- 默认DeepSeek API模型名deepseek-flash，对应DeepSeek-V4.1-Flash-1017；旧Flash别名迁移，保留其他明确模型选择。
- 材料随纯追问的事实保留、同案有界历史材料、本轮明确更正优先、已确认新材料提供进展、去重后的真实追问及通用押金回复不虚构损坏细节；假设和疑问不直接写入事实，跨案不串材料。
- 发送时比较材料ID与后端已绑定ID，未绑定材料和草稿保留供手动重发；不自动重试或转发至其他在线服务。理解失败regeneration_available=false，冻结成文失败才提供同轮重试。重试失败保持原答复。
- 登录／本地用户可选自有API，连接测试需明确操作与同意；保存设置不请求模型。密钥仅标签页内存／当前请求，刷新／退出／换号／显式停用清除，不进入历史、数据库、审计或浏览器持久存储。
- 自有API不扣平台咨询额度；认证、CSRF、隐私、附件所有权、服务容量、并发／超时和法条边界仍适用；错误只返回固定安全码。
- 按用户要求移除失败OpenRouter预设、旧转发接口默认许可及两份本机加密测试凭据。当前可选预设为DeepSeek和千问Qwen3.8-27B；默认许可域名api.deepseek.com、api.openai.com、maas.qianwenaiapi.com。千问只额外放行/compatible-mode/v1路径，不放宽其他域名路径、HTTPS、重定向及内网约束。
- API no-store，SSE no-transform；生产模型／OSS强制HTTPS和禁URL凭据，OSS还禁query／fragment。
- pypdf6.21.1、Pillow13、aiohttp3.14.5、certifi2026.10.19、Vite8.3.5已安装／验证，pip check通过；pip／npm审计快照零已知漏洞，不是未来安全保证。真实RapidOCR识别合成图DEPOSIT／2000通过。
- Docker基镜像固定Node22.23.4、Python3.11.17和PostgreSQL16.15官方manifest digest，核对标识但未构建／运行镜像。本地Python3.11.9／Windows PostgreSQL16.15，不冒充目标Linux环境。

## 当前实际检查

| 检查 | 结果 | 证据（仓库根目录） |
|---|---|---|
| 后端全量，含105项跨主题判断及真实隔离PostgreSQL | 1468通过，0失败／错误／跳过，2项弃用警告 | .tmp/v2-platform-menu-backend-final-20261023.xml及log |
| 浏览器全量71项，真实HTTP/SSE配合隔离合成模型 | 首轮67通过／4失败；修复后菜单5项补跑通过，1项重叠，去重71；1440／390／324；材料、限流恢复、自有API、平台Qwen菜单、目录失败重试、键盘选择、身份清理 | .tmp/v2-platform-menu-browser-merged-20261023.xml及log |
| 前端单元／类型／构建 | Node177通过，0失败／跳过；vue-tsc和Vite构建通过 | .tmp/v2-platform-menu-node-final-20261023.log、v2-platform-menu-build-final-20261023.log |
| 保留数据的预览 | 首页、静态资源、live／ready／运行模式／模型配置HTTP200，API no-store；三尺寸无溢出／页面脚本错误，实际截图已检查 | .tmp/v2-platform-menu-preview-20261023.json、v2-production-ui-verified/final-platform-menu-*.png |
| 依赖与秘密扫描 | pip／npm零已知漏洞快照；新增提交秘密扫描以交付validation.json记录为准 | .tmp/v2-prod-pip-audit-after-20261023.json、v2-production-final-npm-audit-20261023.json、v2-production-final-gitleaks-20261023.json |

浏览器中的合成模型不冒充真实上游。最新71项为分段去重覆盖，不冒充最终源码的一次完整全绿运行。首轮原有66项及新菜单1项通过；修复目录重试焦点后，重建并补跑菜单全部5项通过。最终只改菜单重试焦点、鼠标悬停与键盘焦点边界和机械CSS换行，相关组件补跑覆盖其影响；3项首页内嵌材料误作弹窗的测试及点击目标被菜单覆盖的测试也已修正。原失败记录及合并范围.tmp/v2-platform-menu-browser-scope-20261023.json保留。最终键盘目录重试用例另外独立重复2次均通过，记录v2-platform-menu-keyboard-repeat-1/2-20261023.xml。后端全量首轮1466通过／2项旧禁止平台选择断言失败，按新需求修正后完整重跑1468通过，原失败记录保留。Antigravity交付中的转义及TypeScript边界问题已在最终Node／类型／构建／浏览器检查前修正；取消的整体桌面改版不进入发布候选。

## 平台Qwen与菜单

平台Qwen通过服务端QWEN_API_KEY配置，LLM_PROVIDER=qwen可设为默认；不必启用自有API或在浏览器输入密钥。DeepSeek保留。登录／试用平台额度正常执行，不可用项禁用，生产不提供fake。咨询／SSE／试用／重生成可传provider_id，与custom_provider非空互斥，不修改全局默认；切换不发送请求，历史事实／草稿／已核对材料保留。密钥不会出现在公开模型目录、请求体、历史或浏览器持久存储。

真实平台Qwen另做3个独立有界首轮材料检查：6次HTTP，1次提取及成文完整通过、2次成文格式被拒后保留本地方案，非稳定性通过声明。第二次安全诊断定位为顶层非对象JSON；第三次返回正确8字段对象。未为通过而接受错误格式或放宽事实／法条校验，也不自动重试。保守token预留合计155518，接口账单未核验。证据.tmp/v2-platform-qwen-acceptance-20261023.json及其引用的3份记录。后续真实测试只用Qwen，官方DeepSeek预算冻结。此前Qwen自有API十案例成功记录不掩盖这2次平台成文失败。

## 真实模型与费用边界

官方DeepSeek：真实十轮合成材料／追问检查通过，包括2000→500→300元更正、假设发票、另案隔离、退货维修和租房报告边界。该记录早于最终通用押金模板及BYOK收尾，最新代码由离线回归覆盖；没有声称最新全部补丁都再次付费实测。

持久账本38次HTTP加导入的先前6次，累计44次，按高峰保守计价上界0.449708元，待结算0，低于用户1元上限；本轮未继续调用官方DeepSeek。证据.tmp/v2-live-budget.sqlite3、v2-material-live-latest.json。金额是保守上界，不是供应商账单。

千问：官方兼容地址https://maas.qianwenaiapi.com/compatible-mode/v1。目录鉴权200，列出178模型。用户截图有未到期1M额度的四个聊天模型做了少量合成探测，不修改计费／额度开关、不启用视频或内置付费工具。

| 模型 | JSON连接 | 实际材料检查 |
|---|---|---|
| qwen3.8-27b | 200 | 首轮提取及成文通过；随后连续9轮通过，第10轮在发HTTP前被本地保守额度阈值拦截，在同一隔离会话只补测该轮并通过。共10项通过，不是一次不中断的十轮运行 |
| glm-5.3 | 200 | 材料提取正确，成文超出整轮60秒，未列入预设 |
| kimi-k3 | 200 | 提取结果未通过校验，未列入预设 |
| deepseek-v4-pro-0813 | 200 | 提取超时，未列入预设 |
| qwen3.7-flash、qwen3.7-flash-2026-07-15 | 目录列出 | 截图额度已过期，未发生成请求，未把过期额度当免费额度 |

Qwen十项检查19次请求，保守token预留475869，另有首轮比较和连接探测，均小于截图1M额度；接口未返回账单金额，因此不声称已核对实际扣费为0。脚本默认dry-run；显式--live还需确认未过期免费额度，固定模型、请求次数和保守token上限，缺用量不释放预留，无自动重试。证据.tmp/v2-qianwen-probes-20261023.json、v2-qianwen-first-materials-20261023.json、v2-qianwen-acceptance-20261023.json、v2-qianwen-last-material-resumed-20261023.json。

历史OpenRouter探测：部分连接200，但材料链路有429、结构校验失败或超时，没有完整验收通过；旧转发Chat／Responses均401。相关配置已移除，历史证据仅留.tmp。嵌入模型两条合成检索命中，不接入既有法律检索，不当作生产检索评估。模型内部推理原文不作为案情事实、用户回答或审计内容。

## 本地交付与未覆盖范围

预览http://127.0.0.1:8000/，默认local+fake；平台菜单可选已安全注入服务端凭据的Qwen，无需前端填Key；仅手动提交才请求。自有API仍须另行同意目的地。演示库／附件保留，一致性备份.tmp/v2-ui-demo/app-before-custom-models-20261023-213719.db。重启电脑后不保证服务自动运行。

候选源码／构建位于.tmp/v2-delivery-20261023/；source-manifest.json、build-manifest.json逐文件SHA256，delivery-manifest.json记录归档SHA256，validation.json记录实际验证。源码包不含环境文件／模板、秘密、数据库／附件、依赖目录。保留当前工作分支和恢复分支，不推送或部署。

本机无Docker／Podman或可用WSL。Linux镜像构建／系统库扫描、非root及挂载权限、生产SMTP／CAPTCHA／OSS、加密备份恢复及删除清单重放、域名TLS／代理SSE、真实手机软键盘仍需目标环境实测。生产隐私版本须更新，例如2026-10-23，要求旧账户重新同意；当前本地通过不能称为完全上线就绪。见[部署交接](v2-deployment-handoff.md)。

官方依据：[DeepSeek模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、[千问首次调用](https://platform.qianwenai.com/docs/developer-guides/getting-started/first-api-call)、[千问免费额度](https://platform.qianwenai.com/docs/resources/free-quota)、[千问结构化输出](https://platform.qianwenai.com/docs/developer-guides/text-generation/structured-output)。
