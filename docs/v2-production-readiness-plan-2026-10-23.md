# v2 上线准备加固计划（2026-10-23）

沿用FastAPI／Vue与现有工作分支，法律结论和引用继续由本地规则与已核验法条控制。前端设计和实现按用户要求通过codeg-mcp交给Google Antigravity；主代理负责后端、数据库及独立验收。用户明确要求先Git，本地恢复点已建立；未推送或部署服务器。

## 已完成的本地加固

- [x] 保存本轮前代码及新增模型切换前代码，恢复分支见[Git检查点](v2-git-checkpoints-2026-10-23.md)。
- [x] 升级pypdf、Pillow、aiohttp、certifi和Vite安全版本；Python／Node审计快照零已知漏洞，pip check及真实合成OCR通过。
- [x] Node22.23.4、Python3.11.17、PostgreSQL16.15镜像固定官方manifest digest；只校验标识，未运行镜像。
- [x] API统一no-store，SSE保留no-transform；生产模型／OSS强制HTTPS并拒绝URL凭据，OSS还拒绝query／fragment。
- [x] 默认模型统一到官方API名称deepseek-flash，版本为DeepSeek-V4.1-Flash-1017，不改写凭据文件。
- [x] 修复材料事实被丢弃、历史材料缺失、金额更正优先级、新材料误判无进展、已去重追问仍发送及通用押金模板虚构损坏细节。
- [x] 真实DeepSeek十轮合成材料／追问检查通过，费用累计保守上界0.449708元，预算1元；后续通用模板修复仅离线回归，本轮不再追加付费调用。
- [x] 加入可选自有API请求级注入、精确HTTPS域名许可、显式数据处理同意、无秘密持久化和自有API不扣平台额度。
- [x] 自有API失败不自动切换在线服务；重生成冻结事实与法条，必须重新提供凭据；安全错误码不含上游原文。
- [x] OpenRouter指定免费模型JSON连接探测曾通过；真实材料请求429后停止，未通过完整场景验收。转发接口401同样保留为未解决的外部服务限制。

## 本轮最终本地验收

- [x] 主代理复核Antigravity最新模型设置及桌面布局改动，执行Node全测、类型检查和构建。
- [x] 最新后端使用独立PostgreSQL全量验证；最新浏览器检查真实HTTP/SSE、材料、模型设置、身份切换与1440／390／324视口。
- [x] 更新[验收记录](v2-acceptance-2026-10-23.md)、部署交接与源码／构建SHA256归档，复查新提交秘密扫描。

新增模型切换前的完整测试为1454项pytest与152项Node通过，不能替代本节的新功能最终验收。

## 目标环境仍需验证

本机无Docker／Podman或可用WSL，不执行服务器操作。Linux镜像构建／扫描、非root与挂载权限、生产SMTP／CAPTCHA／OSS、加密备份恢复及删除清单重放、域名TLS／代理SSE、真实手机软键盘需要部署阶段实测。公开注册与公网开放仍需用户明确安排。生产政策版本须更新以触发旧账户重新同意自有API相关条款。

## 官方依据

- [DeepSeek模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、[思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)
- [OpenRouter推理参数](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)
- [Pillow13](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html)、[aiohttp变更](https://docs.aiohttp.org/en/stable/changes.html)、[pypdf6.21.1](https://pypi.org/project/pypdf/6.21.1/)、[certifi2026.10.19](https://pypi.org/project/certifi/2026.10.19/)
- [Vite发布记录](https://github.com/vitejs/vite/releases)、[Node安全发布](https://nodejs.org/en/blog/vulnerability/october-2026-security-releases)、[PostgreSQL16.15](https://www.postgresql.org/docs/16/release-16-15.html)

最终追加：用户取消整版桌面改造，原视觉五文件精确恢复至e90c54d。千问Qwen材料十项通过（最后一项为同一会话恢复），旧无效预设及测试凭据已清理；最终精确检查与目标环境缺口见当前报告。

最新平台模型菜单最终快照：后端1468、浏览器去重覆盖71、Node177通过，类型／构建通过；以[当前验收记录](v2-acceptance-2026-10-23.md)及其最终XML／日志为准。保留的旧计数属于此前快照。平台Qwen真实首轮3个独立检查为1成功／2格式拒绝后安全降级，不宣称模型稳定；目标环境未部署。
