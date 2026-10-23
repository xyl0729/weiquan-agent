# v2 上线准备加固计划（2026-10-23）

沿用用户已批准的 FastAPI／Vue 单机架构、规则独占法律结论、账户／试用隔离和原工作分支。用户指定 Google Antigravity 负责前端设计，主代理负责后端与独立验收。用户尚未选择首发方式时，按小规模邀请试运行准备；公开注册门禁单列，不自动打开公网注册或生产服务。

## 已取得的证据

- 2026-10-13的1387项是历史本地验收，本轮必须重新验证修改后的代码。
- 当前 pip-audit 命中4个包52条公告：aiohttp 3.14.3（8）、certifi 2026.7.22（1）、Pillow 12.3.0（35）、pypdf 6.19.0（8）。公告命中不等于每条均能从本应用触发；原始JSON在`.tmp/v2-prod-pip-audit-20261023.json`。
- 当前 npm audit 将Vite 8.3.1列为高危，建议8.3.5；它是构建／开发依赖，生产入口仍是构建后的静态资源。原始JSON在`.tmp/v2-prod-npm-audit-20261023.json`。
- 实际隔离TestClient请求`/api/sessions`（200）、`/api/auth/me`（401）、`/api/auth/csrf`（401）和附件不存在（404），Cache-Control均缺失。共享安全响应中间件只为首页／静态文件设置缓存策略；SSE仅声明no-cache、no-transform。
- 本机没有可用Docker／Podman，WSL未能列出可用发行版。不能据此声称目标Linux镜像、外部生产服务或备份恢复已验收。

## 设计与取舍

本轮采用现有架构上的精修加固：保持API字段和确定性规则不变，依赖只升至解决本轮公告的受控版本范围；API响应统一no-store，SSE同时保留no-transform。这延续既有隐私与部署要求，不增加支付、任意代理工具、模型自主法律结论或重写框架。

另一条路径是同步重做服务架构与扩容。它会改变当前单进程队列、配额、试用上下文和资源预算，缺少必要的容量目标，暂不纳入本轮。页面的新视觉方案由Antigravity给出具体提案，主代理审查后在用户授权的前端完善范围内集成；不让代理自行修改后端契约。

## 执行步骤

### 1. 依赖安全

- [ ] 核对官方修复记录、Python版本和现有OCR／PDF调用兼容性。
- [ ] 更新现有`tests/test_dependency_security.py`的漏洞版本排除与安全版本可解析断言，先验证失败。
- [ ] 在`requirements.txt`设置pypdf>=6.21.1,<7、Pillow>=13.0.0,<14、aiohttp>=3.14.4,<4、certifi>=2026.10.19；保留其他既有约束。
- [ ] 只定向更新本地虚拟环境中的这四个包；pip check、PDF／图片／OCR提取测试通过，重新pip-audit。
- [ ] Antigravity负责Vite及对应lockfile的补丁更新、Node测试和前端类型检查／构建；主代理独立复验。

### 2. HTTP隐私保护

- [ ] 在`tests/test_web_security.py`增加实际会话列表、账户成功／失败、附件错误响应与SSE响应缓存回归，先验证缺失no-store而失败。
- [ ] 在`app/main.py`共享安全响应中间件对`/api/`统一设置no-store；已有SSE的no-transform保留。首页和静态资源保持原策略。
- [ ] 定向验证账户／会话／上传／SSE，不改变所有权、CSRF、额度和引用校验。
- [ ] 补齐原部署文档已要求的生产HTTPS配置门禁：模型与OSS不接受明文HTTP或URL内凭据，OSS不接受带签名参数／fragment的错误端点；本地模拟HTTP保持可用，错误不回显秘密。

### 3. 前端设计与验收

- [ ] Antigravity完成真实组件／页面审查、设计提案和可验收改进清单，保存`docs/v2-production-ui-design-2026-10-23.md`。
- [ ] 集成其方案内不破坏既有产品语义和后端契约的改进；完整交付错误、加载、降级、移动端、键盘与可访问性状态。
- [ ] 主代理审查源代码、独立Node全测／类型检查／构建，并在真实HTTP/SSE入口运行桌面、390和324窄屏浏览器回归及截图检查。

### 4. 发布候选与实际门禁

- [ ] 最新代码运行独立PostgreSQL全量测试；不得使用生产数据库。
- [ ] 法条引用、召回门禁、Python依赖完整性、前后端安全审计及补丁空白检查。
- [ ] 更新本轮验收记录、首发阻断清单和部署交接，明确代码已验证与目标环境尚未验证的差别。
- [ ] 生成新的受控源码与构建归档、SHA256清单，覆盖未提交成果，排除.env／环境模板／数据库／附件／凭据／依赖目录。

不reset/stash/commit/push、不擅自连接服务器、不读取或输出凭据。部署配置、真实邮件／CAPTCHA／OSS、Linux权限、镜像构建／扫描、备份恢复和域名HTTPS需要接手部署阶段的实际环境证据。不能把尚缺环境的项目勾选为通过。

## 官方修复依据

- [Pillow 13.0.0发布记录](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html)
- [aiohttp变更记录](https://docs.aiohttp.org/en/stable/changes.html)
- [pypdf 6.21.1](https://pypi.org/project/pypdf/6.21.1/)
- [certifi 2026.10.19](https://pypi.org/project/certifi/2026.10.19/)
- [Vite官方发布记录](https://github.com/vitejs/vite/releases)
