# 维权助手服务器部署交付说明

更新日期：2026-11-22。适用于已有 Linux 服务器的增量部署，也列出首次部署差异。本轮未连接服务器、推送代码、构建 Docker 镜像或实际部署；这是一份待执行的部署说明，整体上线和法律专业性验收仍未完成。

## 1. 当前版本与本轮修复

仓库在 `D:\agent development\weiquan-agent`。Git HEAD 为 `a013031`，但新前端和本轮后端修复仍在工作区，**不能仅拉取这个提交就当作本轮版本**。

- 保留 Antigravity 白底、简洁侧栏、工具、登录和品牌图标改版。
- 法规查询恢复5562条/61部，核心咨询库121条。两库共同提供咨询依据，不直接用大库替换核心精选依据。
- 咨询在核心依据之外补入当前领域的专门法规，减少无关补引；相同引用只有空白排版差异时不误报正文冲突，实际正文差异继续拒绝。
- 本地 SQLite 的 `get_session`、历史列表/详情、更新、删除及 `_require_active` 不再顺带清理过期记录。已保存历史可继续读取和更新；仅显式 `purge_expired` 或用户删除才清理。附件草稿过期、账号所有权和删除级联保留。
- **服务器 PostgreSQL 保持既有30天保留与独立定时清理。** 本地保留行为不能作为生产无限保存承诺，不要把本地 SQLite 上传到服务器替换业务库。

重点文件：`app/db/session.py`、`app/agent/pipeline.py`、`app/retrieval/consultation.py`、`frontend/`、`tests/test_db.py`、`tests/test_api.py`、`tests/test_consultation_library.py`。

本机本轮结果：数据库/历史/附件50项、历史API4项通过；部署/备份/供应商契约检查29项通过、1项缺Bash跳过，补上现有Git Bash后部署15项全部通过（与29项存在重复，不累计）。上一轮咨询/法库43项与原链路7项通过，另做隔离FakeProvider的检索、引用及保存核对。前端已类型检查与构建成功，存在既有大chunk警告。HTTP ready、静态页面、5562条查询、历史读取正常；修复后真实历史GET不改变用户数据库。程序/FakeProvider通过不计真实模型或律师验收。

已清理的旧历史不会因修复自动恢复。本轮只备份修复前的当前数据库，没有可靠的删除前同库快照来证明能完整恢复，未将其他预览数据库灌回用户库。

## 2. 交付完整源码

推荐先由维护者审查本轮工作区，提交需要发布的代码，再交付明确提交的版本。用户数据库、`.env`、密钥、截图、临时实测案情均不入Git。没有授权时不要自动提交或推送。

若交付尚未提交的当前版本，从本机运行下面的PowerShell，只打包Git索引列明的文件的**当前工作区内容**，再额外加入两份本轮文档。它不使用 `git archive HEAD`，也不复制整个工作目录。打包后核对ZIP内容与摘要；如果有新的必要未跟踪源码，必须先审查再加入清单。

```powershell
Set-Location 'D:\agent development\weiquan-agent'
@'
from pathlib import Path
import subprocess, zipfile, hashlib
root = Path.cwd()
output = root.parent / 'weiquan-release-20261122-1.zip'
assert not output.exists(), '换一个新的发布编号，勿覆盖旧包'
names = subprocess.check_output(['git', 'ls-files', '-z']).decode('utf-8').split('\0')
names += ['docs/2026-11-22-server-deployment-guide.md', 'docs/2026-11-22-law-library-restoration.md']
with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
    for name in sorted(set(names) - {''}):
        path = root / name
        if path.is_file():
            archive.write(path, name)
print(output)
print('SHA256:', hashlib.sha256(output.read_bytes()).hexdigest())
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
```

源码必须包含前端源码与lockfile、`app/`、`migrations/`、`scripts/`、`deploy/`、Dockerfile、requirements、alembic配置、seed及召回基准，以及 `data/legal_library/2026-10-25/` 下的 `machine-statutes.jsonl`、`verification-report.json`、`manifest.json`。镜像内重建两库和前端，不交付本机生成数据库或 `.tmp/law-library-active-20261025.db`。机器法规产物指纹依赖原字节，禁止手工换行转换。

将包通过获准通道送到服务器独立发布目录，例如 `/srv/weiquan/releases/20261122-1`。核对本机/服务器ZIP的SHA256一致，解压前查看清单并确认没有绝对路径、`..` 或秘密。保留旧源码和固定标签镜像供回滚，不覆盖正在运行的发布目录。

## 3. 服务器准备与边界

先核对已有服务，不重装或重建已有 PostgreSQL。需要 Docker Engine及Compose插件、Nginx、curl、systemd、有效HTTPS证书、DirectMail、私有OSS、age加密备份接收者。大陆公网试用按实际域名与备案状态执行。源码默认域名为 `weiquan.072988.xyz`；实际不同则同步修改Nginx域名、证书路径、PUBLIC_BASE_URL和CORS_ORIGINS。

生产Compose：`deploy/compose.production.yml`。应用仅映射 `127.0.0.1:8001`，Nginx代理到该端口；PostgreSQL不发布公网端口。不要占用本机开发端口8000。当前单worker、模型并发2/等待4、OCR并发1，容量目标是累计1000人分批，并非1000并发。现有容器上限app1GiB、数据库512MiB；宿主机还需容纳系统、Nginx与构建，不能凭容器限制宣布小规格服务器容量验收通过。

首次没有运行目录时：

```bash
sudo install -d -o 10001 -g 10001 -m 0700 \
  /srv/weiquan/attachments /srv/weiquan/backup-staging /srv/weiquan/logs
sudo install -d -o root -g root -m 0750 /srv/weiquan/release-state
sudo install -d -o root -g root -m 0700 /etc/weiquan
```

先通过现有证书流程完成签发，再启用正式HTTPS配置。已有Nginx配置先备份，不覆盖证书私钥：

```bash
sudo install -m 0644 deploy/nginx/weiquan.072988.xyz.conf /etc/nginx/sites-available/weiquan.072988.xyz.conf
sudo ln -sfn /etc/nginx/sites-available/weiquan.072988.xyz.conf /etc/nginx/sites-enabled/weiquan.072988.xyz.conf
sudo nginx -t
sudo systemctl reload nginx
```

保留 `proxy_buffering off`、120秒代理等待、11MiB请求体限制及公网 `/internal`、`/internal/` 的404保护。服务器安全组只开放必要HTTPS/HTTP和受限SSH，不开放8001或5432。

## 4. 受保护环境配置

编辑 `/etc/weiquan/weiquan.env`，权限0600；不要用本机 `.env` 或 `.env.example` 整份覆盖服务器。保留已有数据库密码、会话密钥、邮件、OSS、备份及预算。密码放在DATABASE_URL时做URL编码，POSTGRES_PASSWORD/PGPASSWORD保持原始密码；改环境文件不会修改已有数据库角色密码。

以下是配置清单，`CHANGE_ME`必须私密填入真实值后才执行；本文件不含用户密钥。

```dotenv
DEPLOYMENT_MODE=production
KEY_MODE=server
PUBLIC_BASE_URL=https://weiquan.072988.xyz
CORS_ORIGINS=https://weiquan.072988.xyz
COOKIE_SECURE=true
ROLLOUT_STAGE=internal
PUBLIC_LAUNCH_APPROVED=false
NEW_WORK_ENABLED=true
SESSION_RETENTION_DAYS=30
REGISTERED_DAILY_TOKEN_QUOTA=100000
PRIVACY_POLICY_VERSION=CHANGE_ME_PUBLISHED_POLICY_VERSION
SESSION_SECRET=CHANGE_ME_EXISTING_OR_RANDOM_SECRET_AT_LEAST_32_BYTES
IP_HMAC_SECRET=CHANGE_ME_SEPARATE_SECRET_AT_LEAST_32_BYTES

POSTGRES_DB=weiquan
POSTGRES_USER=weiquan
POSTGRES_PASSWORD=CHANGE_ME_DATABASE_PASSWORD
DATABASE_URL=postgresql+psycopg://weiquan:CHANGE_ME_URL_ENCODED_PASSWORD@postgres:5432/weiquan
PGHOST=postgres
PGPORT=5432
PGDATABASE=weiquan
PGUSER=weiquan
PGPASSWORD=CHANGE_ME_DATABASE_PASSWORD

LLM_PROVIDER=qwen
QWEN_API_KEY=CHANGE_ME_APPROVED_PROVIDER_KEY
QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1
QWEN_MODEL=CHANGE_ME_CURRENT_AVAILABLE_MODEL
DEEPSEEK_API_KEY=CHANGE_ME_OFFICIAL_PROVIDER_KEY
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
LLM_TIMEOUT_SECONDS=45
LLM_TOTAL_TIMEOUT_SECONDS=60
LLM_MAX_RETRIES=1

ALIYUN_ACCESS_KEY_ID=CHANGE_ME_ALIYUN_ID
ALIYUN_ACCESS_KEY_SECRET=CHANGE_ME_ALIYUN_SECRET
DIRECTMAIL_ACCOUNT_NAME=CHANGE_ME_VERIFIED_MAIL_ACCOUNT
DIRECTMAIL_REGION=cn-hangzhou
OSS_ENDPOINT=https://CHANGE_ME_OSS_ENDPOINT
OSS_BUCKET=CHANGE_ME_PRIVATE_BUCKET
DELETION_MANIFEST_RECIPIENT=CHANGE_ME_ENCRYPTION_RECIPIENT
AGE_BACKUP_RECIPIENT=CHANGE_ME_AGE_PUBLIC_RECIPIENT
CAPTCHA_ENABLED=false
```

生产Settings要求邮件、OSS、删除清单接收者等完整配置，不能只填模型Key。age解密私钥应离线保留，不放进app环境。模型型号需核对当日额度和价格，菜单available/配置检查通过不代表实际模型可用或免费；免费用尽停止应在供应商侧开启并核对。现有deploy.sh要求DeepSeek与Qwen两条配置，不能为绕过这一门禁放入假Key；如只保留单供应商，需要另行明确发布范围并修改部署契约，本轮没有放宽。

法库/私有目录路径由Compose覆盖注入：

| 用途 | 容器路径 |
| --- | --- |
| 核心咨询依据121条 | `/app/data/statutes.db` |
| 扩展查询与咨询补充5562条 | `/app/data/law-library.db` |
| 附件临时目录 | `/app/.runtime/attachments` |
| 私有日志 | `/srv/weiquan/logs` |
| 加密备份暂存 | `/srv/weiquan/backup-staging` |

扩展库是2026-10-25机器核验快照，不是实时完整全国法库。适用前核对官方现行文本与日期；不将“机器核验”解释成律师专业审查。

## 5. 备份和发布

从独立新源码目录执行；固定版本标签只用一次，不使用latest。已有部署脚本在迁移前备份已有库，但还应事先核对上一份备份、当前镜像和当前数据库版本，确认隔离恢复演练有实际证据。不要把成功上传备份当成恢复成功。

```bash
cd /srv/weiquan/releases/20261122-1
export IMAGE_SOURCE=build
export IMAGE_REF=weiquan-agent:2026.11.22-1
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE /usr/bin/bash deploy/scripts/preflight.sh
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE /usr/bin/bash deploy/scripts/deploy.sh
```

也可交付已经构建和验收的固定摘要镜像，将IMAGE_SOURCE改成pull、IMAGE_REF改成真实镜像引用。镜像构建包含Node类型检查、Vue构建、法条引用/召回门禁及机器法规包安装，不能因构建耗内存就删掉门禁。

脚本依次：预检→构建/拉取→双供应商离线配置检查→法库引用/召回→`--no-recreate`复用PostgreSQL→已有库加密备份→`alembic upgrade head`→仅重建app→只读健康检查及失败回滚。

仅确认全新空数据库时额外设置：

```bash
export ALLOW_INITIAL_DEPLOY=1
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE,ALLOW_INITIAL_DEPLOY /usr/bin/bash deploy/scripts/deploy.sh
unset ALLOW_INITIAL_DEPLOY
```

不执行 `docker compose down -v`，不删除持久卷，不用本地SQLite/旧预览库替换生产数据。环境配置变更通过重建app加载，单纯restart不会重新加载env_file。生产库当前迁移head为 `20261113_0012`；本轮历史修复只涉及SQLite，无新增生产迁移。不要自动alembic downgrade，token迁移明确不支持无损直接降级。

## 6. 不消耗模型额度的验收

```bash
docker compose -f deploy/compose.production.yml ps
sudo /usr/bin/bash deploy/scripts/smoke.sh
docker compose -f deploy/compose.production.yml exec -T app python scripts/check_platform_providers.py --require deepseek --require qwen
docker compose -f deploy/compose.production.yml exec -T app python -m alembic current
curl --fail --silent --show-error http://127.0.0.1:8001/ready
curl --fail --silent --show-error 'http://127.0.0.1:8001/api/tools/laws?limit=1' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["total_statutes"]==5562 and len(d["laws"])==61; print(d["total_statutes"],len(d["laws"]),d["verification_mode"])'
curl --fail --silent --show-error --get http://127.0.0.1:8001/api/tools/laws \
  --data-urlencode 'law=中华人民共和国旅游法' --data-urlencode 'limit=1' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["total"]==112; print(d["total"])'
curl --fail --silent --show-error https://weiquan.072988.xyz/api/runtime-config
curl --silent --output /dev/null --write-out '%{http_code}\n' https://weiquan.072988.xyz/internal/metrics
```

预期ready=200、两法库ok、法规5562/61、旅游112、machine_verified；生产runtime-config的identity_mode为account；公网internal/metrics=404。smoke只验证健康，不证明真实回答内容。核对新版白底前端、手机侧栏、法规分页与官方出处，确认页面没有离线演示标记和测试数据。

用运营者许可的测试账号验证登录、历史、材料确认、保存与导出、账号隔离和10万token配额。需要调用模型时，核对授权免费或已批准费用，再以少量正常网站流程测试培训70%违约金、多轮更正、隐私/旅游专门法条、材料比较和文书。记录原始输入、未经人工改写的公开回答、引用、保存/导出内容、finish_reason、正文/推理token和失败类别；不发送已有真实用户历史作为探针。错引、漏答、诉求变化或错误内容漏审不得算验收通过。

## 7. 定时备份与清理

应用和数据验收后才切换运维稳定路径，保留旧链接目标：

```bash
sudo ln -sfn /srv/weiquan/releases/20261122-1 /srv/weiquan/current
sudo install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer /etc/systemd/system/
sudo install -m 0644 deploy/logrotate/weiquan /etc/logrotate.d/weiquan
sudo systemctl daemon-reload
sudo logrotate --debug /etc/logrotate.d/weiquan
sudo systemctl start weiquan-backup.service
sudo systemctl status weiquan-backup.service
```

首次确认加密备份、上传和隔离恢复成功后，启用既有monitor/backup/cleanup timers；已有生产timer不要重复初始化或擅自关闭：

```bash
sudo systemctl enable --now weiquan-monitor.timer weiquan-backup.timer weiquan-cleanup.timer
sudo systemctl list-timers 'weiquan-*'
```

服务器cleanup每小时有界清理、每批100，遵守30天会话保留。恢复演练必须在独立库执行，按 `docs/runbooks/backup-and-restore.md` 配置RESTORE相关变量和删除清单重放。恢复脚本默认校验 `20261113_0012`。恢复旧备份时，按实际备份版本设置 `EXPECTED_MIGRATION`。生产恢复和解密不是本轮已执行动作。

## 8. 回滚与千人分批开放

健康失败时沿用：

```bash
sudo /usr/bin/bash deploy/scripts/rollback.sh
```

它只回滚应用镜像，不恢复数据库、不自动降级schema。首次没有previous-image时无自动回滚保证。回滚时同步确认 `/srv/weiquan/current` 指向对应旧源码、定时任务和env与旧镜像兼容；若本次改过env，审查并恢复必要旧字段。备份恢复另开维护操作，不覆盖上线后新增数据。

目前保持internal或invited、PUBLIC_LAUNCH_APPROVED=false。累计1000人采用10→50→100→300→1000批次，一个管理员另占名额，邀请上限为11、51、101、301、1001。**生产容量取registration_capacity表与INVITED_USER_LIMIT中的较小值，改环境变量REGISTRATION_CAPACITY_LIMIT不改生产表。** 每批扩量须核对备份后更新数据库容量；完整SQL和账号邀请流程见 `docs/runbooks/public-beta-rollout.md`。邀请会发邮件，必须获得用户对应操作授权后执行；本轮未创建账号、发送邀请或扩量。

每批看实际回答错误、正常内容误拒、诉求遗漏、隔离、配额、响应时间、OOM与恢复结果。出现跨用户访问、错误文书交付、配额超发、数据库/备份异常或持续资源不足，停止新增工作并按事件手册处置，不通过加并发、无限重试或取消审查来掩盖失败。

## 9. 当前仍需改进/补验收

| 项目 | 当前情况与下一步 |
| --- | --- |
| 专业法律正确性 | 未完成。需要当前输入与实际完整答案逐争点对照官方依据，交由具备相应法律实务能力的人独立审查；模型评分和程序通过不替代专业评价 |
| 扩展法规时效 | 2026-10-25快照，未实时查效力变化。后续更新需核对原文/地域/时间并重跑检索，不凭5562条数量证明完整 |
| 真实模型可用性 | 本轮0次真实调用，额度和供应商今日状态未核实；用户原先免费授权不证明今日模型仍免费 |
| 部署结果 | 本机无Docker构建及Linux/服务器实际验收；运行时镜像digest、资源和网络要在发布环境验证 |
| 源码交付 | 工作区尚未提交；使用完整源码快照或经审查提交，不能只交HEAD |
| 历史恢复 | 防止再次读删已修复；此前丢失内容未恢复，不能把其他预览数据库冒充删除前用户数据 |
| 恢复版本 | 本轮备份恢复需明确EXPECTED_MIGRATION，旧默认不能证明新备份已验收 |
| 前端体积 | 构建有既有大chunk警告，尚未做真实手机网速性能验收；不是本轮阻断，不擅自重构 |

本说明只交付可审查的发布流程；部署和开放规模需完成对应实际验收，不能据本机检查宣布“已完全上线、超过法睿或答案不会出错”。
