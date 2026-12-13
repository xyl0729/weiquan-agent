# 给 zcode：维权助手增量部署交接（2026-10-30）

> 历史交接记录。当前部署请使用 [2026-11-03 部署交接文档](2026-11-03-zcode-deployment-handoff.md)，以其中核对过的配置、型号说明与验收步骤为准。

## 任务与交付范围

将本机 `D:\agent development\weiquan-agent` 当前已验证的工作区发布到现有网站 `https://weiquan.072988.xyz`。保留线上账号、咨询记录、附件、配额、数据库卷及邮件/OSS配置。普通用户应能选择 DeepSeek 和千问；千问本轮本地实际测试型号为 `qwen3.8-max`。保持线上原默认模型，除非用户另行指定。

本文是部署交接，本轮没有连接生产服务器、执行生产迁移或发布镜像。不能将本文视为上线成功报告。

**代码交付特别注意：当前工作区有大量未提交修改和未跟踪的新增文件。只执行 `git pull`、只打包 HEAD 或只同步已跟踪文件都会漏掉功能。** 先取得本次完整发布源码快照，确认包含下列文件，再构建。不要在用户工作区 reset、clean、stash 或覆盖现有改动；也不要未经授权提交、推送。

- `app/providers/prose_guards.py`、本次修改后的 providers / agent / API / tools 文件。
- `frontend/src/composables/useToolWorkbenchSave.ts` 及完整 `frontend/src`。
- `app/providers/material_numbers.py` 中明确费用省略“元”的兼容处理。
- `data/legal_library/2026-10-25/` 下 manifest、机器核验报告和 JSONL 正文，保持字节不变。
- `Dockerfile`、`requirements.txt`、`frontend/package-lock.json`、`migrations/`、`scripts/`、`deploy/`。

不要同步 `.env*`、`.venv`、`node_modules`、`.tmp`、本地 SQLite、上传测试材料、DPAPI凭据或日志。生产前端由 Dockerfile 从源码重新构建，不依赖本地 `frontend/dist`，也不要上传 `.tmp` 里的本地预览构建。

## 本次用户可见变化

- AI文书按实际用途成稿：向对方交涉、向平台/部门投诉、陈述情况或留档。投诉对象与收件方分开；行动文书缺少明确诉求时先提示补充，不伪造诉求。免费模板保持原用途。
- 材料、交叉核对、沟通、文书结果可按当前咨询保存到工作台；编辑内容、来源及保存目标需要一致，切换案件不应串存。
- 协商沟通允许一项消息核对多份材料的最多12个原文引用；其他技能引用上限保持原规则。
- 修复已复现的费用单位误判：付款备注“代烧费180”允许整理为“代烧费180元”，仍禁止新增金额、未引用金额、异币改人民币及代替用户作出承诺。
- 修复“不以补拍方式重建过去的证据”被误识别为补造证据建议；双重否定和后续独立的补造建议仍拦截。

本次没有新增数据库迁移文件；发布仍运行现有 `alembic upgrade head`，以免服务器落后。已用同组三份材料实际复现完整503并定位到否定表达误判；原图请求没有保留原始响应，不能断言与本轮复现完全同因，更不能写成“所有模型结构问题已根治”。

## 生产配置：合并，不覆盖整个 env

服务器继续使用受保护的 `/etc/weiquan/weiquan.env`（权限0600）。真实密钥只通过现有私密渠道注入后端；本文不含密钥。不要打印 env、执行 `set -x` 或输出完整 `docker inspect`/Compose展开结果。

本次需重点核对的配置片段，尖括号为待填写说明，不能原样使用：

```dotenv
DEPLOYMENT_MODE=production
KEY_MODE=server
PUBLIC_BASE_URL=https://weiquan.072988.xyz
CORS_ORIGINS=https://weiquan.072988.xyz
COOKIE_SECURE=true
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=<保留有效服务端密钥>
DEEPSEEK_MODEL=<保留线上已验证型号>
DEEPSEEK_BASE_URL=<保留线上已验证HTTPS端点>
QWEN_API_KEY=<安全注入具有max权限且有余额的千问密钥>
QWEN_MODEL=qwen3.8-max
QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1
LLM_TIMEOUT_SECONDS=45
LLM_TOTAL_TIMEOUT_SECONDS=60
LLM_MAX_RETRIES=1
CAPTCHA_ENABLED=false
```

`LLM_PROVIDER=deepseek` 是保留DeepSeek默认的示例；若线上原默认是千问，保留 `qwen`。两组密钥都要配置，不能用“只配置默认项”代替双模型可用。不要沿用旧文档的 `qwen3.8-27b`：用户此前该型号额度已用尽；本轮本地max成功不代表生产密钥权限和余额也通过。

现有 `.env.example` 是本地示例，不是完整生产env，其中旧的30秒超时不应直接覆盖现有配置。以上45/60秒是当前代码默认，不保证供应商永不超时。Nginx现有读超时120秒、关闭响应缓冲，保留SSE设置，不要靠关闭内容校验解决失败。

其余完整生产配置遵循 `app/config.py` 和现有服务器设置：PostgreSQL的 `DATABASE_URL`（`postgresql+psycopg://...`）、`POSTGRES_*` / `PG*`、至少32字节的 `SESSION_SECRET` / `IP_HMAC_SECRET`、阿里云凭据、DirectMail发件账号、私有OSS、隐私政策版本、删除清单接收者、加密备份接收者等。保留已有配额/预算和发布阶段；禁止为通过预检改成 local/fake 或伪造上线批准。

法条库路径由生产Compose固定注入：

```text
STATUTES_DB_PATH=/app/data/statutes.db
LAW_LIBRARY_DB_PATH=/app/data/law-library.db
```

两库不能混用。Dockerfile根据原seed及受控产物在镜像内生成只读SQLite。扩展库是2026-10-25机器核验快照，5562条/61部，不是实时完整法库。

## 构建前验证

以下在交付源码目录执行，不能对线上用户数据运行测试。Windows使用 `.venv/Scripts/python.exe`，Linux使用独立测试虚拟环境的 `python`。保留既有测试基础设施；PostgreSQL集成测试按仓库测试配置运行。

```bash
python -m pytest tests/test_negotiation_fee_units.py tests/test_negotiation_references.py tests/test_negotiation_skill.py tests/test_material_freeform.py tests/test_practical_skills.py tests/test_practical_skills_api.py tests/test_material_prose_boundaries.py tests/test_whole_assistant_audit_regressions.py -q
python -m pytest tests/test_ai_document_purpose.py tests/test_ai_documents.py tests/test_provider_deployment_readiness.py tests/test_deployment_contract.py -q
```

前端在 `frontend` 目录执行：

```bash
npm ci
node --test tests/*.test.mjs
npm run typecheck
npm run build
```

构建镜像还会重新运行法条引用/召回门禁。不要因绿色单元测试就跳过下面的生产真实模型和保存验收。

## 在现有服务器发布

适用现有单机 Docker Compose + 宿主机Nginx；若实际架构不同，先对照现有配置适配，不执行猜测命令。完整首次安装见 [部署与回滚手册](runbooks/deployment-and-rollback.md)。以下示例为已有业务数据的**增量发布**。

1. 确认当前源码快照及目标固定镜像版本，记录旧镜像ID、迁移版本和当前健康状态；保留上一应用镜像。将现有env备份到受控位置，不输出内容。确认加密数据库备份可用，应用发布不能重建数据库容器。
2. 在服务器本次发布源码根目录执行（不是Windows本地预览目录）：

```bash
export IMAGE_SOURCE=build
export IMAGE_REF=weiquan-agent:2026.10.30-purpose-negotiation-1
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE /usr/bin/bash deploy/scripts/preflight.sh
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE /usr/bin/bash deploy/scripts/deploy.sh
```

示例标签只用于本次首次构建；若该标签已使用，换一个新固定版本，不能覆盖或用latest。若由镜像仓库交付，改为 `IMAGE_SOURCE=pull` 和已核实的固定标签/摘要。预检只校验条件，真正构建在deploy脚本中。

`deploy.sh` 依次检查双模型配置和法条门禁，以 `--no-recreate` 复用PostgreSQL，完成加密备份、迁移，再仅以 `--no-deps --force-recreate app` 更新应用，健康冒烟后才记录新版本。改env后单纯restart不会注入新配置。

禁止 `docker compose down -v`、删除数据库卷或用本地app.db替换线上数据库。已有业务数据库不设置 `ALLOW_INITIAL_DEPLOY=1` 绕过检查；仅确实首次空库且已确认首次部署时，按原手册处理。不要停止用户本地8000端口；生产只发布回环8001，由Nginx转发HTTPS。

3. 发布后从相同源码目录验证：

```bash
docker compose -f deploy/compose.production.yml ps
sudo /usr/bin/bash deploy/scripts/smoke.sh
sudo /usr/bin/bash deploy/monitoring/check-services.sh
docker compose -f deploy/compose.production.yml exec -T app python scripts/check_platform_providers.py --require deepseek --require qwen
curl --fail --silent --show-error https://weiquan.072988.xyz/ready
curl --fail --silent --show-error https://weiquan.072988.xyz/api/providers
curl --fail --silent --show-error 'https://weiquan.072988.xyz/api/tools/laws?limit=1'
```

两项模型应均 `available=true`，恰好一项默认；法规库总数应与manifest一致。离线模型检查 `network_checked=false` **不验证余额、权限或真实生成**。公网 `/internal/` 应404；指标只经回环读取。保留现有证书、SSE及Nginx边界；必要时 `nginx -t` 后reload。

## 必须做的生产验收（合成材料、专用测试账号）

真实调用会消耗额度，按用户已授权预算进行，不能无限重试；DeepSeek沿用既有人民币1元测试上限。没有获准额度就把该项写为“未验证”，不能拿fake结果代替。

| 流程 | 操作与通过条件 |
|---|---|
| 双模型 | 普通用户菜单分别选DeepSeek、千问，各发一条合成咨询；响应 `usage.provider` 与选择一致，失败不静默换模型，次数/额度没有重复扣减 |
| 追问 | 首轮“我把相机送去修，没修好，他还说旧零件扔了”；随后补“协议写了丢之前得问我，我没同意，现在只想先拿回相机”；新答复围绕新增事实和当前诉求，不再整段复述、不虚构已同意赔偿 |
| 协商沟通 | 用附录文档的三份代烧材料、空关注点与“先拿回碎片，核对300押金，不签没争议”各测一次；有可编辑消息和真实引用，无结构错误；费用180不能变成1800，1600个人估值不能变成已认可赔偿 |
| 材料审阅 | 上传三份合成材料并确认文字；审阅/交叉核对/时间线/争议焦点/证据缺口逐项生成；无不明超时、丢第三份来源或旧结果混入。更换材料后旧分析失效 |
| 保存与归属 | 在咨询A生成并修改报告，保存到本咨询；刷新后从A工作台打开，正文和修改一致；切换B不得自动保存到B或显示为B的结果。没有咨询目标时应提示选择/新建 |
| AI文书 | 同一经过分别选交涉、投诉、陈述；交涉有具体请求，投诉区分收件方/被投诉方，陈述可以无请求；不能仅把免费模板润色后当AI成稿。缺事实用待填写，不能捏造人名/日期/赔偿数额 |
| 文书持久化 | 修改AI正文后保存到对应咨询，刷新再打开；复制和下载应包含修改后的完整内容，不是旧版模板或过期结果 |
| 失败恢复 | 用隔离测试配置模拟供应商超时/拒绝，页面保留输入、显示真实失败；按钮恢复可重试，没有伪装AI成功或把旧报告当新报告。不可关闭生产全站供应商来制造故障 |
| 账号和原数据 | 登录/退出/密码显示、已有咨询/附件仍可访问；测试用户不能访问其他用户会话；邮件/OSS业务用专用测试数据验证 |

测试材料定位：`.tmp/build_manual_test_pack_20261029.py` 为本机测试包构造器，不部署；代烧材料的完整合成文本见同目录交付的 [协商校验记录](2026-10-30-negotiation-fee-validation.md)。真实用户材料不写入公开验收日志。

## 失败与回滚

健康检查失败、双模型缺配置、备份失败、迁移失败、数据越权、原记录丢失或持续模型错误时，停止继续放量。不要为了完成发布删除门禁、放宽金额/引用/承诺校验，也不要把available写死为true。

```bash
sudo /usr/bin/bash deploy/scripts/rollback.sh
sudo /usr/bin/bash deploy/scripts/smoke.sh
```

回滚只恢复上一应用镜像，不自动降级数据库或恢复用户数据。若问题来自env，镜像回滚不会自动还原env，应恢复受控备份并按原流程仅重建app。数据库恢复另按 [备份恢复手册](runbooks/backup-and-restore.md) 在隔离环境验证后处理。首次发布没有previous-image时，不假定可自动回滚。

## zcode需回交给用户的结果

提交发布源码标识/快照清单、固定镜像版本与ID、备份时间和恢复验证、迁移版本、双模型目录结果、分别真实调用的供应商/型号/请求ID/用量、上表逐项通过/失败/未测、回滚点及未解决问题。不要回传密钥、完整env、令牌、用户正文或附件内容。配置门禁通过、页面能打开、真实生成成功、保存成功四项分别记录。

本地验证证据和限制见 [按用途成稿验收](2026-10-30-purposeful-document-acceptance.md) 及 [协商校验记录](2026-10-30-negotiation-fee-validation.md)。旧交接里的历史线上状态、旧型号和测试统计不代表本次服务器现状。
