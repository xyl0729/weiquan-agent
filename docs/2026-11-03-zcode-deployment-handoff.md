# 维权助手部署交接文档（2026-11-03）

适用源码：`D:\agent development\weiquan-agent` 当前完整工作区。

交接对象：zcode 或服务器部署人员。本文依据当前 Dockerfile、Compose、部署脚本和 `app/config.py` 核对编写。本轮没有连接生产服务器，旧部署记录中的域名状态、镜像、余额和发布结果均需在服务器重新确认。

## 1. 先看这几项

1. **源码有大量未提交修改和新增文件。必须交付当前完整源码快照。** 只执行 `git pull` 或 `git archive HEAD` 会遗漏修复。不要对本机工作区执行 reset、clean、stash 或覆盖操作。
2. **生产部署使用 PostgreSQL；本机的 SQLite 文件不是生产数据库。** 本文不会把本机测试记录自动迁入线上，不能用 `data/app.db` 覆盖已有业务数据。
3. **当前发布脚本强制官方 DeepSeek 和千问两条通道均已配置。** 千问平台里的 DeepSeek 型号仍属于 `qwen` 通道，不能拿千问密钥填到官方 `DEEPSEEK_API_KEY`。如果只有千问凭据，当前发布脚本会停止；需要先提供另一条通道的有效配置，或另行审查并修改发布要求，不能伪造密钥绕过。
4. **不要使用额度已耗尽的 `qwen3.8-flash` 作为默认模型。** 文中千问默认型号示例为此前本地调用过的 `deepseek-v4.1-flash`，上线前仍需核对账号权限与余额。配置检查不会验证模型实际可用。
5. **应用只开放到服务器回环 `127.0.0.1:8001`。** Nginx 对外提供 HTTPS；数据库不发布公网端口。本机 `127.0.0.1:8000` 是开发预览，与生产流程分开。
6. **所有真实密钥只进入服务器私密环境文件。** 不写入这份文档、发布压缩包、前端代码、镜像或日志。

## 2. 项目结构与运行方式

| 部分 | 当前实现 | 部署位置 |
|---|---|---|
| 前端 | Vue 3、TypeScript、Vite | Docker 构建后放入 `app/web-v2`，由后端同域提供 |
| 后端 | Python 3.11、FastAPI、Uvicorn | 入口 `app.vue_main:app`，生产端口 8001，1 个 worker |
| 业务数据 | PostgreSQL、SQLAlchemy/SQLModel、Alembic | Compose 的 `postgres` 服务和持久卷 |
| 本地开发数据 | SQLite | 本机 `data/app.db`，不随应用发布到生产 |
| 法规数据 | 两个只读 SQLite 法库 | 镜像中的 `data/statutes.db` 和 `data/law-library.db` |
| 模型调用 | 后端 Provider 适配与输出校验 | 服务端环境变量；浏览器不直接持有平台密钥 |
| 附件与备份 | 私有临时目录、OSS、age 加密备份 | 宿主机私有挂载目录与私有 OSS |
| 对外入口 | 宿主机 Nginx | HTTPS 443，HTTP 80 跳转及证书续签 |

Dockerfile 已固定 Node/Python 基础镜像版本与摘要，Compose 也固定 PostgreSQL 镜像。优先沿用仓库配置，不自行改成 `latest`。

运行时 Compose 给应用设置 1 GiB 内存上限、数据库 512 MiB 上限；这不包含宿主机、Nginx、镜像构建和文件系统开销。部署前检查实际内存与磁盘余量，不把这两个上限相加当作整机最低配置。

## 3. 交付哪些文件

至少包含：

```text
app/                         # 完整后端，包括新增的 provider、校验和咨询逻辑
frontend/                    # package.json、package-lock.json、src、配置与源文件
migrations/
scripts/
deploy/
data/seed_statutes.yaml
data/retrieval_benchmark.yaml
data/legal_library/2026-10-25/
    machine-statutes.jsonl
    manifest.json
    verification-report.json
Dockerfile
.dockerignore
requirements.txt
alembic.ini
```

可附带 `tests/`、`requirements-dev.txt` 和 `docs/` 供交接检查；它们不需要进入生产镜像。法规快照必须保持完整，不能只传 manifest。

不要打包 `.env`、`.env.*`、`.git`、`.venv`、`node_modules`、`.tmp`、浏览器测试输出、日志、业务数据库、用户附件和本机缓存。`frontend/dist` 和 `app/web-v2` 由镜像构建生成，不依赖本机旧产物。不要将“整个磁盘目录原样压缩”作为源码交付。

为本次源码快照记录归档文件 SHA-256 和发布编号，例如 `20261103-1`。由于当前工作区未提交，不能仅用 Git HEAD 代表本次发布内容。

## 4. 服务器前置准备

以下命令均在 **Linux 服务器** 执行，宿主机布局按 Debian/Ubuntu 与 systemd 编写；其他发行版需适配 Nginx 配置目录。已有网站优先保留现有环境，不重复初始化数据库或重新安装宿主机配置。

需要具备：Docker Engine、Docker Compose 插件、Nginx、curl、systemd；域名 DNS 与有效 HTTPS 证书；可用的 DirectMail、私有 OSS、模型凭据及 age 备份接收者。

仓库现有域名示例为 `weiquan.072988.xyz`。如果实际域名不同，必须同步修改环境配置、Nginx `server_name`、证书路径和验证 URL，不能只改网页地址。

首次创建运行目录：

```bash
sudo install -d -o 10001 -g 10001 -m 0700 \
  /srv/weiquan/attachments \
  /srv/weiquan/backup-staging \
  /srv/weiquan/logs
sudo install -d -o root -g root -m 0750 /srv/weiquan/release-state
sudo install -d -o root -g root -m 0700 /etc/weiquan
```

将本次源码解压到独立目录，例如 `/srv/weiquan/releases/20261103-1`。之后的发布命令从该目录执行。不要覆盖正在运行的旧源码目录；保留旧目录和旧镜像供回滚。

### Nginx 与证书

首次部署先完成证书签发，再启用正式 HTTPS 配置。仓库配置直接引用正式证书，证书不存在时 `nginx -t` 会失败。

沿用仓库域名时，证书就绪后执行：

```bash
sudo install -m 0644 deploy/nginx/weiquan.072988.xyz.conf \
  /etc/nginx/sites-available/weiquan.072988.xyz.conf
sudo ln -sfn /etc/nginx/sites-available/weiquan.072988.xyz.conf \
  /etc/nginx/sites-enabled/weiquan.072988.xyz.conf
sudo nginx -t
sudo systemctl reload nginx
```

已有配置先备份再更新，不覆盖证书私钥。保留 `proxy_buffering off` 和 120 秒读超时，以支持咨询进度流；公网 `/internal` 与 `/internal/` 必须返回 404。上传请求体限制当前为 11 MiB，与附件单文件默认 10 MiB 配合使用。

## 5. 配置服务器环境文件

位置固定为 `/etc/weiquan/weiquan.env`，由管理员通过私密方式编辑，权限设为 `0600`。**下面是字段清单和示例，不可原样上线；所有 `REPLACE_...` 都必须替换。已有部署以保留现有有效配置为主。**

```dotenv
DEPLOYMENT_MODE=production
KEY_MODE=server
PUBLIC_BASE_URL=https://weiquan.072988.xyz
CORS_ORIGINS=https://weiquan.072988.xyz
COOKIE_SECURE=true

# 保留已有发布阶段；internal/invited 阶段不开放普通公开注册。
ROLLOUT_STAGE=internal
PUBLIC_LAUNCH_APPROVED=false
NEW_WORK_ENABLED=true
PRIVACY_POLICY_VERSION=REPLACE_WITH_PUBLISHED_POLICY_VERSION
SESSION_SECRET=REPLACE_WITH_EXISTING_OR_NEW_RANDOM_SECRET_AT_LEAST_32_BYTES
IP_HMAC_SECRET=REPLACE_WITH_EXISTING_OR_NEW_INDEPENDENT_SECRET_AT_LEAST_32_BYTES

POSTGRES_DB=weiquan
POSTGRES_USER=weiquan
POSTGRES_PASSWORD=REPLACE_WITH_DATABASE_PASSWORD
DATABASE_URL=postgresql+psycopg://weiquan:REPLACE_WITH_URL_ENCODED_PASSWORD@postgres:5432/weiquan
PGHOST=postgres
PGPORT=5432
PGDATABASE=weiquan
PGUSER=weiquan
PGPASSWORD=REPLACE_WITH_SAME_DATABASE_PASSWORD

LLM_PROVIDER=qwen
QWEN_API_KEY=REPLACE_WITH_CURRENT_QIANWEN_PLATFORM_KEY
QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1
QWEN_MODEL=deepseek-v4.1-flash

# 当前发布脚本还要求这一条官方通道配置完整。
DEEPSEEK_API_KEY=REPLACE_WITH_OFFICIAL_DEEPSEEK_KEY
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash

LLM_TIMEOUT_SECONDS=45
LLM_TOTAL_TIMEOUT_SECONDS=60
LLM_MAX_RETRIES=1

ALIYUN_ACCESS_KEY_ID=REPLACE_WITH_ALIYUN_ACCESS_KEY_ID
ALIYUN_ACCESS_KEY_SECRET=REPLACE_WITH_ALIYUN_ACCESS_KEY_SECRET
DIRECTMAIL_ACCOUNT_NAME=REPLACE_WITH_VERIFIED_SENDER_ACCOUNT
DIRECTMAIL_REGION=cn-hangzhou
OSS_ENDPOINT=https://REPLACE_WITH_OSS_ENDPOINT
OSS_BUCKET=REPLACE_WITH_PRIVATE_BUCKET
DELETION_MANIFEST_RECIPIENT=REPLACE_WITH_DELETION_MANIFEST_ENCRYPTION_RECIPIENT
AGE_BACKUP_RECIPIENT=REPLACE_WITH_AGE_PUBLIC_RECIPIENT
CAPTCHA_ENABLED=false
```

配置注意：

- 已有生产库的账号密码、会话密钥、OSS 和邮件配置应保持一致；修改 `SESSION_SECRET` 可能影响登录会话。
- `DATABASE_URL` 中特殊字符密码要做 URL 编码；`POSTGRES_PASSWORD` 和 `PGPASSWORD` 使用相同原始密码。修改 env 不会自动修改已有 PostgreSQL 用户密码。
- 生产配置实际要求 PostgreSQL、邮件、私有 OSS、删除清单接收者及隐私版本；不能只填模型 key 就期待生产模式启动。
- 两个加密接收者字段是公钥/接收者标识；备份解密私钥离线保存，不放进应用环境文件。
- 开放公开注册需按 [公测手册](runbooks/public-beta-rollout.md) 确认发布阶段及批准状态；不要为让预检通过而擅自把 `PUBLIC_LAUNCH_APPROVED` 改成 true。内部演示使用已有或按既有邀请流程建立的专用测试账号。
- 应用路径、附件目录和两套法库路径由 Compose 注入，不要换成本机 Windows 路径。
- `.env.example` 是本地开发示例，其中 fake、旧型号和本地超时值不能整份覆盖生产环境。
- 保留现有配额和费用预算。不要为通过验收关闭配额、提高并发或无限重试；限流可能来自供应商，并非增加超时就能解决。

当前模型菜单与配置的对应关系：

| Provider ID | 模型来源 | 配置方式 |
|---|---|---|
| `qwen` | 千问平台，型号可配置 | `QWEN_MODEL` + `QWEN_API_KEY` |
| `qwen_flash` | 千问平台 `qwen3.8-flash` | 同一 `QWEN_API_KEY`，固定映射；已耗尽额度时不选它测试 |
| `qwen_glm` | 千问平台 `glm-5.3` | 同一 `QWEN_API_KEY`，固定映射 |
| `qwen_kimi` | 千问平台 `kimi-k3` | 同一 `QWEN_API_KEY`，固定映射 |
| `deepseek` | 官方 DeepSeek | `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL` |
| `zhipu` | 智谱官方通道 | 可选 `ZHIPU_API_KEY`；不是千问里的 GLM 通道 |

`LLM_PROVIDER` 选择默认 Provider；`QWEN_MODEL` 只改变 `qwen` 这一项，不会改变三个固定映射的型号。菜单里的 available 表示已配置，不等于账号仍有额度或模型实际生成成功。

## 6. 发布命令

### 6.1 已有网站的增量发布

确认本次源码目录、完整备份、旧镜像和生产 env 后，在本次源码目录执行：

```bash
cd /srv/weiquan/releases/20261103-1
export IMAGE_SOURCE=build
export IMAGE_REF=weiquan-agent:2026.11.03-1

sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/preflight.sh
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/deploy.sh
```

上述版本号为本次发布示例；如果已用过，换新固定标签，不覆盖旧标签。若发布固定仓库镜像，改为 `IMAGE_SOURCE=pull` 和实际固定镜像引用。

脚本会构建前端和后端镜像、检查双通道配置与法库、复用 PostgreSQL、给已有业务库做加密备份、执行 `alembic upgrade head`、仅重建 app，最后做健康检查。镜像构建已包含前端 typecheck/build，不必在生产主机另外安装 Node 或重复运行庞大的前端测试。

**禁止 `docker compose down -v`、删除持久卷、用本地数据库替换生产库。** 不要移除 PostgreSQL 的 `--no-recreate` 保护。改 env 后需要按发布流程重建 app，单纯 restart 不会重新加载 Compose 的 env_file。

### 6.2 首次空库部署的差异

仅当确认是全新空库时，部署命令额外传入：

```bash
export ALLOW_INITIAL_DEPLOY=1
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE,ALLOW_INITIAL_DEPLOY \
  /usr/bin/bash deploy/scripts/deploy.sh
unset ALLOW_INITIAL_DEPLOY
```

已有业务数据的服务器不使用这一开关。首次发布没有 previous-image 时，不假定可以自动镜像回滚。

### 6.3 切换运维稳定路径

应用验收通过后，从本次源码目录更新稳定链接；保留旧链接目标记录：

```bash
sudo ln -sfn /srv/weiquan/releases/20261103-1 /srv/weiquan/current
sudo install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer \
  /etc/systemd/system/
sudo install -m 0644 deploy/logrotate/weiquan /etc/logrotate.d/weiquan
sudo systemctl daemon-reload
sudo logrotate --debug /etc/logrotate.d/weiquan
```

首次安装定时任务前，先手动确认加密备份成功，再启用：

```bash
sudo systemctl start weiquan-backup.service
sudo systemctl status weiquan-backup.service
sudo systemctl enable --now \
  weiquan-monitor.timer weiquan-backup.timer weiquan-cleanup.timer
```

已有定时任务保持其运行策略，不能因发布应用而关闭备份。

## 7. 发布后先做不耗模型额度的检查

以下仍从本次发布源码目录执行：

```bash
export IMAGE_REF=weiquan-agent:2026.11.03-1
sudo --preserve-env=IMAGE_REF /usr/bin/docker compose -f deploy/compose.production.yml ps
sudo /usr/bin/bash deploy/scripts/smoke.sh
sudo /usr/bin/bash deploy/monitoring/check-services.sh
sudo --preserve-env=IMAGE_REF /usr/bin/docker compose -f deploy/compose.production.yml exec -T app \
  python scripts/check_platform_providers.py --require deepseek --require qwen
sudo --preserve-env=IMAGE_REF /usr/bin/docker compose -f deploy/compose.production.yml exec -T app \
  python -m alembic current

curl --fail --silent --show-error https://weiquan.072988.xyz/live
curl --fail --silent --show-error https://weiquan.072988.xyz/ready
curl --fail --silent --show-error https://weiquan.072988.xyz/api/providers
curl --fail --silent --show-error 'https://weiquan.072988.xyz/api/tools/laws?limit=1'
curl --silent --output /dev/null --write-out '%{http_code}\n' \
  https://weiquan.072988.xyz/internal/metrics
```

通过标准：app 和 postgres 健康；`/live`、`/ready`、首页与法库接口成功；模型目录的默认项及配置符合 env；公网 internal 指标返回 404。法库数量以本次随包 manifest 和构建结果为准。

`check_platform_providers.py` 的 `network_checked=false` 是正常含义：它仅检查配置，不验证余额、模型权限或实际生成。`smoke.sh` 也不会调用模型。监控首次可能因尚无成功备份标记报错，应核对备份状态，不能伪造成功文件。

## 8. 一轮功能验收，控制额度

使用合成材料、专用测试账号和**一条主测试案件**，生成成功的内容尽量复用，不批量扫所有型号。先验证不耗额度的项目，再使用已获授权且有余额的模型完成一轮；失败时记录错误类别，不连点重试。

主案件首轮文本：

> 我把相机送去维修，没修好，店里说旧零件扔了。协议写着丢弃之前要问我，我没有同意。现在只想先拿回相机，费用之后核对。

| 检查项 | 操作与通过标准 |
|---|---|
| 登录与历史 | 登录测试账号，读取原咨询、附件与工作台；其他账号不能读取本账号的案件 |
| 首轮咨询 | 使用上面的主案件；回答区分现有事实与待核实事项，不捏造已经同意付款、赔偿或放弃权利 |
| 追问更新 | 补充“旧零件找到了，不用再找。现在店家要求我签没有争议才给相机”；新答复围绕取回条件，不能继续主张旧零件已丢失 |
| 改稿与诉求 | 输入“我希望先拿回相机，帮我把那段话改短，语气客气一点”；案件诉求保留取回相机，写作要求不出现在案件诉求里 |
| 同案补充 | 输入“同一件事，另外一个问题：费用需要怎么核对？”；继续本案，不误提示另开案件 |
| 明确分案 | 输入“再问一件事，朋友借钱不还”；应区分新事件，不把相机、费用或材料带入新案件 |
| 材料审阅 | 上传标注“虚拟测试材料”的 PDF/图片，核对并确认识别文字；有可追溯的来源，无虚构条款、金额或页码 |
| 材料工具 | 用已确认的两份材料，按演示需要检查交叉核对、时间线、争议焦点、证据缺口；缺项明确待核实，更换材料后旧结果失效 |
| 沟通 | 基于本案生成交涉文字，包含当前请求；不凭空承认尾款、和解、撤诉或已提交投诉 |
| AI 文书 | 按实际用途生成交涉或投诉成稿；与免费模板比较，应有本案事实、接收对象与具体请求，未知身份和日期留待补充 |
| 保存与恢复 | 编辑报告/文书后保存到当前咨询，刷新、重新打开，正文一致；复制和下载也应包含编辑结果 |
| 案件隔离 | 切到另一个咨询，不能把前一个案件的材料和分析静默写入当前案件；切换账号也不能串结果 |
| 失败恢复 | 若本轮出现限流/超时，确认输入保留、错误可见且能继续操作；不能把本地参考内容标成模型成功生成 |

上表所有 AI 工具都调用时会产生多次模型请求，不是“一次对话免费覆盖全部工具”。部署人员需要记录实际调用次数与用量；如额度不足，将剩余项标为未验证，不重复运行整轮，也不改用已耗尽的 `qwen3.8-flash`。

要检查“我其实没有投诉”更正链路时，可在同一测试案中先明确说“我已经投诉了”，再更正为“刚才说错了，我其实没有投诉”，最后要求改短回复。案件事实和后续回复不能恢复旧的已投诉状态。不要使用真实当事人的经历作为测试数据。

## 9. 常见故障定位

| 现象或错误类别 | 优先核对 |
|---|---|
| `platform_providers_unconfigured` | 当前脚本要求 `deepseek` 和 `qwen` 两项；检查 env_file 是否注入，并区分官方通道与千问平台型号 |
| `invalid_settings` / 生产配置无效 | 按错误给出的字段名核对第 5 节；不要打印完整 env 或 Settings |
| 首页无前端文件 / 404 | 使用 `app.vue_main:app`；镜像是否包含本次构建的 `app/web-v2`；不要沿用旧静态文件 |
| 前端有模型名称但发送失败 | available 只代表配置；检查实际账号权限、模型 ID、额度及请求错误类别 |
| `provider_rate_limited` | 供应商限流或额度问题；减少并发，稍后单次重试或选择已验证且有额度的通道，不无限重发 |
| `provider_invalid_output` | 保留无正文的请求 ID、型号、功能、错误类别；检查版本是否包含最新兼容修复，不关闭事实、金额与引用校验 |
| 流式答复卡住 / Nginx 504 | 检查反向代理是否关闭响应缓冲、120 秒超时是否保留，以及后端实际超时与队列状态 |
| 保存 409 | 案情/工作台版本冲突；保留编辑正文，重新读取最新工作台后再保存，不能静默覆盖 |
| 保存内容超限 | 工作台单份正文上限 12,000 字，每案最多 20 个版本；使用下载保留完整报告，不截断后冒充完整保存 |
| 改了 env 仍使用旧模型 | app 容器需要重建；单纯 restart 不更新 env_file |
| `backup_failed` / `migration_failed` | 停止本次发布，核对备份、OSS、数据库状态；不要跳过保护直接重建业务库 |
| `/ready` 503 | 看返回的检查项；磁盘余量、数据库和私有目录都可能影响就绪状态；`/live` 200 不代表业务可用 |

日志只保留必要的时间、版本、请求 ID 和错误类别。不使用 `set -x`、完整 `docker inspect` 或展开后的 Compose 配置向聊天窗口回传秘密。

## 10. 回滚与备份

从仍保留的发布源码目录执行：

```bash
sudo /usr/bin/bash deploy/scripts/rollback.sh
sudo /usr/bin/bash deploy/scripts/smoke.sh
```

回滚脚本恢复 previous-image 中的应用镜像，**不自动降级数据库，不自动恢复用户数据，也不还原 env**。若失败来自新 env，需要按受控备份恢复配置后重建 app；若稳定链接已切换，按记录恢复旧链接并核对定时任务。

首次发布没有旧版本时，应保留现场并排查，不能假定上述命令一定成功。数据库恢复按 [备份恢复手册](runbooks/backup-and-restore.md) 在隔离环境验证后处理，不能直接把测试备份灌回生产。

## 11. 部署人员回交结果

部署完成后提交以下记录，勿包含密钥或用户正文：

```text
发布编号 / 源码快照 SHA-256：
固定镜像引用 / 镜像 ID：
服务器实际域名 / 发布时间：
数据库 Alembic 版本：
最近成功加密备份时间 / 恢复验证情况：
/live、/ready、首页、法库、internal 边界检查结果：
实际默认 Provider / 型号：
真实调用的功能、型号、用量、结果：
第 8 节逐项通过 / 失败 / 未验证：
可用回滚镜像 / 旧源码目录：
尚未解决的问题：
```

“容器启动”“页面打开”“模型生成”“保存后刷新可恢复”分别验收，不互相替代。

## 附录：本次本地验证与日常启动

截至本次文档编写，相关后端回归 **744 项通过**，前端咨询相关检查 **9 项通过**；覆盖多话题、事实更正、改稿与诉求区分、材料/沟通/文书的相关逻辑。该结果是本地测试，不等同于本次生产镜像构建、生产 PostgreSQL 迁移或真实供应商全功能验收。

仅在自己的 Windows 电脑演示时，已有依赖及 `frontend/dist` 的情况下：

```powershell
cd "D:\agent development\weiquan-agent"
.\.venv\Scripts\python.exe -m uvicorn app.vue_main:app --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000`，停止时在该终端按 Ctrl+C。前端修改过或首次启动缺少构建产物时，先在 `frontend` 目录执行 `npm ci`、`npm run build`；宿主机 Node 版本须符合 `frontend/package.json` 的 engines。本地预览流程不代替生产部署。
