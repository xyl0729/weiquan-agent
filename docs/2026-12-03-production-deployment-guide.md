# 维权助手生产部署手册

本手册以 `feat/v2-vue-frontend` 的 `bcf7c4f` 为依据。上线时固定实际批准的源码提交与镜像，目标数据库版本为 `20261202_0014`，镜像内含核心法库 121 条和 2026-10-25 快照扩展法库 5,563 条。示例站点为 `https://weiquan.072988.xyz`。首次部署和已有数据库升级分别执行第 4 节和第 5 节，随后统一验收。

## 1. 发布前准备

- 服务器需要 Linux、Bash、Docker Engine 和 Compose 插件、Nginx、systemd、flock、logrotate、curl，以及 Python 3 或 jq。确认 DNS、80/443、正式 TLS 证书和续期可用，应用仅绑定宿主机 `127.0.0.1:8001`，PostgreSQL 只在 Compose 网络内提供服务。构建模式还需要访问 Docker 基础镜像、npm、PGDG、Debian 软件源及 Dockerfile 配置的 PyPI 镜像。
- 发布前登记当前 Git 提交、`weiquan-app` 的镜像引用与 ID、实际 PostgreSQL 迁移版本、部署配置版本和最近可恢复备份的对象键。保留上一镜像及其源码目录，提前在隔离库验证旧镜像能否读取升级后的 schema。确认支付启用时已有订单和回调的处置安排。
- 在离线受控环境清点旧发布包、备份和副本。对曾以明文出现的私钥或凭据先做泄露处置，在凭据签发方轮换或吊销，并核对切换后的访问。对 `age` 历史备份保留必要的离线旧解密身份，确认保留期内仍可恢复后再清理。清理旧发布包之前先确认它已退出回滚窗口。
- 服务器通过 Git 获取源码。上传前离线审查本次提交和待同步的 Git 历史，发布内容应包括 Dockerfile、`deploy/`、迁移、前端 lockfile 和 `data/legal_library/2026-10-25/` 的三份跟踪文件。真实 `.env`、私钥、生产备份、本地数据库和用户材料均留在受控位置。凭据通过服务器的私密配置渠道注入，操作时关闭 shell xtrace，Compose 配置检查使用 `config --quiet`。

本地发布人核对已获批提交后，将它推到单独的发布分支。下面的 `origin` 和分支名用于示例，实际分支须由发布人确认。

```powershell
git status --short --branch
git rev-parse HEAD
git ls-files -- data/legal_library/2026-10-25
git push origin HEAD:refs/heads/release/weiquan-2026-12-03
```

## 2. 服务器目录与 Nginx

以下服务器命令在受控的 root Bash 会话中执行。先创建目录。已有站点保留原文件和现有生产配置，核对目录权限后再继续。

```bash
install -d -o root -g root -m 0755 /srv/weiquan /srv/weiquan/releases /var/www/letsencrypt
install -d -o root -g root -m 0750 /srv/weiquan/release-state
install -d -o root -g root -m 0700 /etc/weiquan
install -d -o 10001 -g 10001 -m 0700 /srv/weiquan/attachments /srv/weiquan/backup-staging /srv/weiquan/logs
umask 077
for name in postgres app backup; do
    touch "/etc/weiquan/$name.env"
    chown root:root "/etc/weiquan/$name.env"
    chmod 0600 "/etc/weiquan/$name.env"
done
if [ ! -e /etc/weiquan/weiquan.env ]; then
    install -o root -g root -m 0600 /dev/null /etc/weiquan/weiquan.env
fi
```

`preflight.sh` 仍硬编码检查旧路径 `/etc/weiquan/weiquan.env` 是否可读。新站点用上面的空文件通过这一检查。生产 Compose 从三份分离的环境文件读取配置，旧文件中的值不会进入容器。已有旧文件按第 1 节做离线处置，切换后三份文件应各自具备所需配置。

克隆本次发布。填入仓库地址与本地发布人登记的完整提交 SHA。仓库地址使用不含口令或令牌的 URL，访问授权由服务器的 Git 凭据机制提供。

```bash
set -euo pipefail
read -r -p '仓库 URL：' REPO_URL
read -r -p '已批准提交的完整 SHA：' RELEASE_SHA
[[ "$RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]]
RELEASE_DIR="/srv/weiquan/releases/$RELEASE_SHA"
(umask 022; git clone --branch release/weiquan-2026-12-03 --single-branch "$REPO_URL" "$RELEASE_DIR")
cd "$RELEASE_DIR"
test "$(git rev-parse HEAD)" = "$RELEASE_SHA"
```

仓库的 `deploy/scripts/*.sh`、`deploy/monitoring/*.sh` 和 `deploy/backup/*.sh` 均以 `100644` 检出。首次准备时按下列方式执行：

- 在宿主机用 `bash deploy/scripts/preflight.sh`、`bash deploy/scripts/deploy.sh`、`bash deploy/scripts/smoke.sh` 或 `bash deploy/scripts/rollback.sh`。这些脚本之间也通过 Bash 调用。监控和告警的 systemd unit 用 `/usr/bin/bash` 运行 `deploy/monitoring/check-services.sh` 和 `deploy/monitoring/send-alert.sh`。以上调用只需要相应文件可读。
- 生产备份在容器中调用 `/app/deploy/backup/backup-postgres.sh`。Dockerfile 已将镜像内 `deploy/backup/*.sh` 设为 `0555`，因此它可直接调用 `check-postgres-compatibility.sh` 和 `prune-backups.sh`。若在独立环境用源码目录运行 `bash deploy/backup/backup-postgres.sh`，先在该目录执行 `chmod a+x deploy/backup/check-postgres-compatibility.sh deploy/backup/prune-backups.sh`。用源码执行隔离恢复时，按第 8 节单独准备 `replay-deletions.sh` 的执行权限。

首次上线先完成证书签发。使用 HTTP-01 时让现有 ACME 客户端通过 `/var/www/letsencrypt` 提供 challenge，待证书文件就位再加载仓库的完整 HTTPS 配置。已有站点若 Nginx 正在服务，先比对线上站点配置、域名和证书续期方式，再安排配置重载。以下以 Nginx 加载 `/etc/nginx/sites-enabled/` 的布局为例，其他布局安装到主配置实际加载的目录，同一虚拟主机只启用一份。

```bash
test -s /etc/letsencrypt/live/weiquan.072988.xyz/fullchain.pem
test -r /etc/letsencrypt/live/weiquan.072988.xyz/privkey.pem
install -m 0644 deploy/nginx/weiquan.072988.xyz.conf /etc/nginx/sites-available/weiquan.072988.xyz.conf
ln -sfn /etc/nginx/sites-available/weiquan.072988.xyz.conf /etc/nginx/sites-enabled/weiquan.072988.xyz.conf
nginx -t
systemctl start nginx
systemctl reload nginx
```

该配置提供 HTTP 跳转、ACME、代理限流、安全日志、`/internal` 拦截，以及普通 API 的无响应缓冲代理。改域名时同步更新站点配置的 `server_name` 和证书路径、应用的公开 Origin、支付通知地址及验收命令。生产使用 `deploy/compose.production.yml`，`deploy/compose.test.yml` 用于测试数据库。

## 3. 受保护的环境文件

以 `.env.production.example` 的三个区块为参考，各自写入对应文件。使用 LF 换行，三份文件均为 `root:root`、`0600`。以下“必填”包括启动、部署脚本或对应任务的必要配置，“推荐”和“可选”按本次发布安排填写。保留已部署系统的数据库身份、会话密钥和实际预算，配置变更通过重建 app 容器加载。

### `/etc/weiquan/postgres.env` · PostgreSQL 初始化

| 级别 | 变量 | 填写方式 |
| --- | --- | --- |
| 必填 | `POSTGRES_DB` | 数据库名，模板为 `weiquan`。 |
| 必填 | `POSTGRES_USER` | 数据库角色，模板为 `weiquan`。 |
| 必填 | `POSTGRES_PASSWORD` | 数据库原始口令。已有持久卷上的角色口令要通过数据库维护变更，仅修改此文件不会更新角色。 |

### `/etc/weiquan/app.env` · 应用

| 级别 | 变量 | 填写方式 |
| --- | --- | --- |
| 必填 | `DEPLOYMENT_MODE`、`KEY_MODE` | 分别为 `production`、`server`。 |
| 必填 | `DATABASE_URL` | `postgresql+psycopg://weiquan:URL_ENCODED_PASSWORD@postgres:5432/weiquan`。用实际角色、数据库名与经 URL 编码的口令。 |
| 必填 | `PUBLIC_BASE_URL`、`CORS_ORIGINS`、`COOKIE_SECURE` | 前两项都填同一 HTTPS 站点根地址，例如 `https://weiquan.072988.xyz`，Cookie 填 `true`。 |
| 必填 | `SESSION_SECRET`、`IP_HMAC_SECRET`、`PRIVACY_POLICY_VERSION` | 两个独立的随机值，每个至少 32 字节。政策版本填写当前已发布版本。 |
| 必填 | `LLM_PROVIDER`、`DEEPSEEK_API_KEY`、`QWEN_API_KEY` | 默认模型可选 `deepseek` 或 `qwen`，本版发布检查要求两把平台密钥均已配置。生产允许的供应商为 DeepSeek 和 Qwen，`qwen_flash`、`qwen_glm`、`qwen_kimi` 属于 Qwen 网关。 |
| 推荐 | `DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL` | 源码默认 `https://api.deepseek.com`、`deepseek-flash`。 |
| 推荐 | `QWEN_BASE_URL`、`QWEN_MODEL` | 源码默认 `https://maas.qianwenaiapi.com/compatible-mode/v1`、`qwen3.8-27b`。模型权限由上线验收确认。 |
| 可选 | `LLM_FALLBACK_PROVIDERS`、`CONTENT_REVIEW_PROVIDER`、`CUSTOM_LLM_ENABLED`、`CUSTOM_LLM_ALLOWED_HOSTS` | 前两项也受生产供应商白名单约束，回退模型按逗号分隔。无需自定义模型时可设 `CUSTOM_LLM_ENABLED=false`，启用时仅使用获批域名。`zhipu` 不符合当前生产平台白名单。 |
| 推荐 | `LLM_TIMEOUT_SECONDS`、`LLM_TOTAL_TIMEOUT_SECONDS`、`LLM_MAX_RETRIES` | 模板为 `45`、`60`、`1`。生产总等待时间上限为 90 秒。 |
| 必填 | `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`DIRECTMAIL_ACCOUNT_NAME` | 使用 app 专用 RAM 身份，授权 DirectMail 发信和私有 OSS 的删除清单前缀写入。邮箱使用已验证的发信地址。 |
| 必填 | `OSS_ENDPOINT`、`OSS_BUCKET`、`DELETION_MANIFEST_RECIPIENT` | 填实际 HTTPS OSS endpoint、私有 Bucket 名和加密删除清单用的 `age` 公开接收者。 |
| 推荐 | `DIRECTMAIL_REGION`、`DIRECTMAIL_FROM_ALIAS`、`TRUSTED_PROXY_CIDRS` | 邮件区域默认 `cn-hangzhou`，发件别名默认 `维权咨询助手`。代理只信任回环和实际代理来源，Docker 桥接范围按生产网络核对。 |
| 推荐 | `ROLLOUT_STAGE`、`PUBLIC_LAUNCH_APPROVED`、`NEW_WORK_ENABLED` | 先设 `internal` 或 `invited` 验收，批准公网开放后同时设 `ROLLOUT_STAGE=public`、`PUBLIC_LAUNCH_APPROVED=true`。正常受理设置 `NEW_WORK_ENABLED=true`。 |
| 推荐 | `INVITED_USER_LIMIT`、`REGISTRATION_CAPACITY_LIMIT`、`SESSION_RETENTION_DAYS` | 按批准的规模设置人数，模板两个上限均为 `1001`。会话保留默认且最多 `30` 天。 |
| 推荐 | `REGISTERED_DAILY_TOKEN_QUOTA`、`PLATFORM_DAILY_TOKEN_QUOTA`、`DAILY_SPEND_LIMIT_USD`、`DOCUMENT_GENERATION_ATTEMPT_LIMIT_PER_DAY` | 模板依次为 `100000`、`1000000`、`5.0`、`30`。按实际预算核对。 |
| 可选 | `PLATFORM_MAX_USD_PER_MILLION_TOKENS`、`DEEPSEEK_PRICE_INPUT_PER_MILLION`、`DEEPSEEK_PRICE_OUTPUT_PER_MILLION` | 可设置每百万 token 的美元单价上限。DeepSeek 输入、输出价均须配置或均留空。 |
| 可选 | `ANONYMOUS_TRIAL_ENABLED`、`TRIAL_LLM_PROVIDER`、`TRIAL_TOTAL_QUOTA`、`TRIAL_GLOBAL_DAILY_QUOTA` | `ANONYMOUS_TRIAL_ENABLED=false` 强制关闭。`true` 或省略时，生产仅在 `public`、`PUBLIC_LAUNCH_APPROVED=true` 且低价主模型与审核模型凭据齐全时开放。试用可选 `deepseek`、`qwen_flash`、`qwen`，锁定官方网关及 `deepseek-flash` 或 `qwen3.8-flash`。两项试用额度默认分别为 `5` 和 `50`，同时也是上限。 |
| 推荐 | `REQUIRE_CASE_ENTITLEMENT_FOR_AI_TOOLS`、`CASE_PRO_PASS_PRICE_FEN` | 免费公测设 `false`，五项 AI 工具免通行证门槛。默认单案价格 `1990` 分（19.90 元）。收费模式经批准后才设 `true`。配置支付渠道会单独开放相应的下单能力。 |
| 可选 | `CAPTCHA_ENABLED`、`CAPTCHA_SCENE_ID`、`CAPTCHA_PREFIX`、`CAPTCHA_ENDPOINT` | 默认 `false`。启用后场景 ID、前缀必填，endpoint 默认 `captcha.cn-shanghai.aliyuncs.com`。 |

Compose 为 app 固定注入 `STATUTES_DB_PATH=/app/data/statutes.db` 和 `LAW_LIBRARY_DB_PATH=/app/data/law-library.db`，后者用于法规查询及咨询补充检索。Compose 同时设置 `ATTACHMENT_TEMP_DIR=/app/.runtime/attachments`、`BACKUP_STAGING_DIR=/srv/weiquan/backup-staging`、`LOG_DIR=/srv/weiquan/logs`。这些值来自 Compose 的 `environment`，优先于 `app.env`。发布时直接使用镜像内的只读法库。

#### 可选支付渠道

每个渠道独立配置。不开通时整组留空。启用时必须配齐对应组，应用以真实的 PEM 换行解析 RSA-2048 私钥、公钥或证书。通过 Compose 的 env 文件将换行交给进程，例如使用双引号包住含 `\n` 转义的 PEM 值。私钥须为应用可直接解析的无口令 PEM，凭据只在受控服务器填写。完整配置仍需通过应用的渠道注册和实际回调验收。

| 渠道 | 启用时必填 | 可选项与默认值 |
| --- | --- | --- |
| 微信支付 v3 | `WECHAT_PAY_MCHID`（商户号）、`WECHAT_PAY_APPID`（应用 ID）、`WECHAT_PAY_SERIAL_NO`（商户证书序列号）、`WECHAT_PAY_PRIVATE_KEY_PEM`（商户签名私钥）、`WECHAT_PAY_API_V3_KEY`（32 字节解密密钥）、`WECHAT_PAY_PLATFORM_PUBLIC_KEY_PEM`（平台验签公钥或证书）、`WECHAT_PAY_NOTIFY_URL=https://weiquan.072988.xyz/api/billing/webhooks/wechat` | `WECHAT_PAY_PLATFORM_SERIAL_NO` 可指定平台序列号或公钥 ID，使用平台证书时可由证书推导。`WECHAT_PAY_BASE_URL` 默认 `https://api.mch.weixin.qq.com`，`WECHAT_PAY_WEBHOOK_MAX_SKEW_SECONDS` 默认 `300`。 |
| 支付宝 | `ALIPAY_APP_ID`（应用 ID）、`ALIPAY_PRIVATE_KEY_PEM`（应用签名私钥）、`ALIPAY_PUBLIC_KEY_PEM`（支付宝验签公钥）、`ALIPAY_NOTIFY_URL=https://weiquan.072988.xyz/api/billing/webhooks/alipay` | `ALIPAY_GATEWAY_URL` 默认 `https://openapi.alipay.com/gateway.do`。 |

生产支付网关须使用各自官方 HTTPS 域名，通知地址使用站点的 HTTPS POST 路径。代理应原样传递微信验签请求头和两个渠道的回调请求体。两种回调均由应用验签、校验订单渠道、金额及状态，重复通知按同一订单核对。保持服务器时钟同步。

### `/etc/weiquan/backup.env` · 隔离备份容器

| 级别 | 变量 | 填写方式 |
| --- | --- | --- |
| 必填 | `PGHOST`、`PGPORT` | `postgres`、`5432`。 |
| 必填 | `PGDATABASE`、`PGUSER`、`PGPASSWORD` | 对应实际备份连接的库、角色、原始口令。备份角色须能读取完整数据库。 |
| 必填 | `AGE_BACKUP_RECIPIENT` | 备份的 `age` 公开接收者。私钥离线保存。 |
| 必填 | `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`OSS_ENDPOINT`、`OSS_BUCKET` | 备份专用 RAM 身份、私有 Bucket 的 HTTPS endpoint 和名称。授权备份前缀的列举、上传、轮换删除操作，权限与 app 的发信和删除清单写入分开。 |
| 推荐 | `BACKUP_PREFIX` | 保留默认 `backups`，当前恢复脚本只接受 `backups/daily/`、`backups/weekly/` 下符合命名规则的对象。 |
| 由 Compose 设置 | `BACKUP_STAGING_DIR` | `/srv/weiquan/backup-staging`。 |
| 可选 | `BACKUP_TMPFS_DIR` | 默认 `/dev/shm`。明文 dump 必须放在 tmpfs，容量须容纳完整 dump。Compose 为备份容器设置 256 MiB `/dev/shm`。 |

备份脚本要求 `pg_dump` 与服务端均为 PostgreSQL 16，顺序为导出、`age` 加密、SHA-256 校验、私有 OSS 上传和轮换。`prune-backups.sh` 保留 7 份日备份、4 份周备份，上限 28 天。周备份按 UTC 周日生成。`last-success.json` 仅在这些步骤完成后更新。

## 4. 固定镜像与首次部署

从本次 Git 发布目录执行预检。下面默认在服务器构建，标签中的完整提交 SHA 对应本次检出。每个标签只用于一次发布产物。若发布人已推送包含同一份源码的构建镜像，则把 `IMAGE_SOURCE` 改为 `pull`，并设置 `IMAGE_REF` 为登记的 `镜像仓库/镜像名@sha256:摘要`。`latest` 会被脚本拒绝。

```bash
cd "$RELEASE_DIR"
export IMAGE_SOURCE=build
export IMAGE_REF="weiquan-agent:$RELEASE_SHA"
export PUBLIC_BASE_URL=https://weiquan.072988.xyz
bash deploy/scripts/preflight.sh
```

预检应输出 `preflight_succeeded`。它检查运行目录、Compose 配置和 `nginx -t`。`Dockerfile` 会执行前端 `npm ci`、`npm run typecheck` 和 `npm run build`，把 `/frontend/dist` 复制到 `/app/app/web-v2`。核心库由 `scripts/ingest_statutes.py` 生成并通过引文和召回检查。扩展库以 `LEGAL_LIBRARY_AS_OF=2026-10-25` 复制跟踪的发布包，再通过 `scripts/build_machine_statutes.py --bundle data/legal_library/2026-10-25 --output data/law-library.db --as-of 2026-10-25` 校验并构建。两份 SQLite 产物都在镜像中，前端构建产物也随镜像发布。

**仅对已确认的空库** 执行下面的首次部署命令。先检查是否已有 `weiquan-postgres` 容器或 `weiquan-postgres-data` 卷。命令列出任一已有对象时，先核实数据归属和迁移状态。若是首次尝试留下的卷，只有确认数据库为空才允许再次走首次流程。

```bash
docker ps -a --filter 'name=^/weiquan-postgres$'
docker volume ls --filter 'name=^weiquan-postgres-data$'
```

```bash
ALLOW_INITIAL_DEPLOY=1 bash deploy/scripts/deploy.sh
```

`deploy.sh` 会再次预检、准备镜像、检查双供应商配置与核心法库，随后 `up -d --no-recreate postgres`。脚本用 `public.alembic_version` 是否存在决定备份分支，因此由部署人先确认首次库确为空。随后它运行 `python -m alembic upgrade head`，强制重建 app，执行 smoke 和双供应商检查。成功输出 `deploy_succeeded image=...`，并更新 `/srv/weiquan/release-state/current-image`。若首次部署在迁移建表后的步骤中断，切勿直接重跑 `deploy.sh`，改按第 8 节“首次部署迁移后半途失败的安全续跑”处理。继续第 6 节，按当前上线阶段初始化验收账号后再做登录态检查。

## 5. 已有 PostgreSQL 的升级

`deploy.sh` 在已有 `alembic_version` 时从 **app** 容器调用 `/app/deploy/backup/backup-postgres.sh`。标准三文件配置只在 **backup** 容器提供完整备份变量与轮换权限。已有库采用下面的分步发布，使用隔离的备份服务保留三份配置的权限边界。`ALLOW_INITIAL_DEPLOY=1` 也不会跳过已有库的备份分支。

先执行第 4 节的镜像固定与预检。安排维护窗口，记录支付回调中断期间的渠道重试与对账安排。以当前已有容器记录回滚引用，对照第 1 节的锚点。旧引用应为可单独解析的固定镜像。若旧镜像只认旧迁移版本，先准备可用的前向修复镜像或经批准的恢复方案。

```bash
STATE_DIR=/srv/weiquan/release-state
old_image=$(docker inspect --format '{{.Config.Image}}' weiquan-app)
old_image_id=$(docker inspect --format '{{.Image}}' weiquan-app)
test "$old_image" != "$IMAGE_REF"
case "$old_image" in latest|*:latest|*@latest) exit 1 ;; esac
test "$(docker image inspect --format '{{.Id}}' "$old_image")" = "$old_image_id"
printf 'previous_image=%s image_id=%s\n' "$old_image" "$old_image_id"

case "$IMAGE_SOURCE" in
    build)
        docker compose -f deploy/compose.production.yml pull postgres
        docker compose -f deploy/compose.production.yml build --pull app
        ;;
    pull)
        docker compose -f deploy/compose.production.yml pull app postgres
        ;;
    *) exit 1 ;;
esac
docker compose -f deploy/compose.production.yml run --rm --no-deps app \
    python scripts/check_platform_providers.py --require deepseek --require qwen
docker compose -f deploy/compose.production.yml run --rm --no-deps app python scripts/verify_refs.py
docker compose -f deploy/compose.production.yml run --rm --no-deps app python scripts/check_recall.py
docker compose -f deploy/compose.production.yml run --rm --no-deps -T app python -m alembic heads \
    | grep -Fx '20261202_0014 (head)'
docker compose -f deploy/compose.production.yml run --rm --no-deps -T app python -c \
    'import sqlite3; db=sqlite3.connect("file:/app/data/law-library.db?mode=ro", uri=True); count=db.execute("SELECT count(*) FROM statutes").fetchone()[0]; assert count == 5563; print(count)'
docker compose -f deploy/compose.production.yml up -d --no-recreate postgres
docker compose -f deploy/compose.production.yml exec -T postgres sh -ceu \
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT version_num FROM alembic_version"'
```

`alembic heads` 应显示唯一 `20261202_0014 (head)`。最后一条命令应返回原数据库的 revision，先登记这个版本。暂停外部写入并在窗口内停止 app，再执行一次独立备份。并发的计划备份与这次备份使用同一个锁，若锁被占用，等现有任务结束后重新执行备份，再继续迁移。

```bash
printf '%s\n' "$old_image" > "$STATE_DIR/previous-image.tmp"
mv -f "$STATE_DIR/previous-image.tmp" "$STATE_DIR/previous-image"
docker compose -f deploy/compose.production.yml stop app
/usr/bin/flock -n /run/lock/weiquan-backup.lock docker compose -f deploy/compose.production.yml \
    --profile backup run --rm --no-deps backup /app/deploy/backup/backup-postgres.sh
test -s /srv/weiquan/backup-staging/last-success.json
```

本次备份必须输出 `backup_succeeded`。核对成功标记本次更新且 OSS 上存在该对象和对应 `.sha256` 后再继续。备份失败时保留旧 schema，使用旧镜像恢复服务并核对健康检查。

```bash
docker compose -f deploy/compose.production.yml run --rm --no-deps app python -m alembic upgrade head
docker compose -f deploy/compose.production.yml run --rm --no-deps -T app python -m alembic current \
    | grep -Fx '20261202_0014 (head)'
docker compose -f deploy/compose.production.yml up -d --no-deps --force-recreate app
bash deploy/scripts/smoke.sh
docker compose -f deploy/compose.production.yml exec -T app \
    python scripts/check_platform_providers.py --require deepseek --require qwen
printf '%s\n' "$IMAGE_REF" > "$STATE_DIR/current-image.tmp"
mv -f "$STATE_DIR/current-image.tmp" "$STATE_DIR/current-image"
```

在重建 app 前确认 `alembic current` 已返回 `20261202_0014 (head)`。`20261202_0013_s02_hardening.py` 接在 `20261113_0012` 后，`20261202_0014_case_entitlements.py` 接在 `0013` 后。任一步失败就停止发布并按第 8 节判断恢复方式。保留 PostgreSQL 容器和 `weiquan-postgres-data` 卷，避免 `docker compose down -v`。环境文件及 Nginx 配置若随发布调整，也要保留其受保护的可恢复版本。

## 6. 部署后验收

在服务器运行公开与回环巡检。`PUBLIC_BASE_URL` 为脚本进程的环境变量，`app.env` 中的同名变量只配置容器。需要从其他机器巡检公网时，可设置 `SMOKE_SKIP_LOCAL=1` 并保留 `PUBLIC_BASE_URL`。`smoke.sh` 检查存活、就绪、本地指标、公网页面、安全头、同源 CORS、SSE 预检和公网指标 404。SSE 用 OPTIONS 检查代理，整个巡检不消耗模型额度。下面的 JSON 断言命令使用服务器的 `python3`。

```bash
export PUBLIC_BASE_URL=https://weiquan.072988.xyz
PUBLIC_BASE_URL="$PUBLIC_BASE_URL" bash deploy/scripts/smoke.sh
docker compose -f deploy/compose.production.yml ps
docker inspect --format '{{.Config.Image}} {{.Image}}' weiquan-app
docker compose -f deploy/compose.production.yml exec -T app python -m alembic current
docker compose -f deploy/compose.production.yml exec -T app \
    python scripts/check_platform_providers.py --require deepseek --require qwen

curl -fsS http://127.0.0.1:8001/live
curl -fsS http://127.0.0.1:8001/ready | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"] == "ready"; assert all(d["checks"][k] == "ok" for k in ("session_database", "statute_database", "law_library")); print(d["checks"])'
curl -fsS "$PUBLIC_BASE_URL/api/tools/laws?limit=1" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["total_statutes"] == 5563 and d["verification_mode"] == "machine_verified"; print(d["total_statutes"], d["verification_mode"])'
curl -fsS "$PUBLIC_BASE_URL/api/runtime-config"
```

应得到 `smoke_succeeded`、`20261202_0014 (head)`、`5563 machine_verified` 和生产身份模式 `account`。按发布阶段核对 `anonymous_trial_enabled`。`/ready` 验证扩展法库可读且为机器核验库，精确条数以法规接口验收为准。浏览器确认新版前端能加载静态资源，法规页能翻页，搜索旅游法、保险法和物业管理条例可查看原文与来源。扩展库的效力时间以快照为准。

### 初始化验收账号

首次部署迁移成功、app 容器运行后，按已生效的 `ROLLOUT_STAGE` 建立普通测试账号。

- **`internal` 或 `invited`** 关闭网页自助注册。准备可接收邮件的测试邮箱并记录持有人对当前隐私政策的同意，再从发布目录执行邀请命令。保留 Compose 的交互终端，按提示两次无回显输入 10 至 128 字符的初始密码。邀请后在站点的登录窗口选择「已有验证码，验证邮箱」，输入邮件中的 6 位验证码完成验证，再登录。`invited` 还受 `INVITED_USER_LIMIT` 和数据库注册容量约束。

  ```bash
  read -r -p '验收账号邮箱：' TEST_EMAIL
  docker compose -f deploy/compose.production.yml exec app \
      python scripts/invite_user.py "$TEST_EMAIL" --privacy-consent-recorded
  ```

- **`public`** 在 `PUBLIC_LAUNCH_APPROVED=true` 生效后，可直接用测试邮箱在网站注册、同意当前隐私政策并完成邮件验证码验证，再登录。

仅在需要验收管理端时，新建一个与普通测试账号邮箱不同的管理员。记录该邮箱持有人的隐私政策同意后执行下列命令，两次无回显输入密码。该命令创建已验证的管理员，成功后可直接登录。邮箱须尚未注册。

```bash
read -r -p '管理员邮箱：' ADMIN_EMAIL
docker compose -f deploy/compose.production.yml exec app \
    python scripts/create_admin.py "$ADMIN_EMAIL" --privacy-consent-recorded
```

双供应商命令验证配置可用性。真实模型权限、余额及生成质量须用受控测试账号分别选择 DeepSeek 和 Qwen 验收，并记录结果和使用量。用测试案件验证免费模式无需通行证。在批准接入支付的环境里，通过测试账号的 `GET /api/sessions/{sid}/entitlement` 核对 `enforcement_enabled`、`price_fen` 和 `enabled_payment_channels`，再按商户获批方案验证创建订单、有效回调、重复通知和通行证到账。真实支付、退款和外部服务调用在各自授权范围内执行。

## 7. systemd、日志轮转与告警

仓库 unit 使用 `/srv/weiquan/current`。验收后让它指向本次发布目录。下面适用于 `current` 不存在或已是符号链接的情况。如果它还是实体目录，在维护窗口先将旧目录整体移到已登记的回滚位置，然后执行下列命令。保留旧目录以供回滚。

```bash
cd "$RELEASE_DIR"
ln -sfnT "$RELEASE_DIR" /srv/weiquan/current
install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer /etc/systemd/system/
install -m 0644 deploy/logrotate/weiquan /etc/logrotate.d/weiquan
install -d -m 0755 /etc/systemd/system/weiquan-backup.service.d
cat > /etc/systemd/system/weiquan-backup.service.d/image.conf <<'EOF'
[Service]
EnvironmentFile=/etc/weiquan/release.env
EOF
printf 'IMAGE_REF=%s\n' "$IMAGE_REF" > /etc/weiquan/release.env.changing
chmod 0600 /etc/weiquan/release.env.changing
mv -f /etc/weiquan/release.env.changing /etc/weiquan/release.env
systemctl daemon-reload
```

`image.conf` 和 `release.env` 是这里新增的服务器配置。它们让计划备份读取本次固定的 `IMAGE_REF`，否则它不会继承部署终端的 `export`，可能使用 Compose 的默认镜像 `weiquan-agent:0.0.0-local`。每次升级或回滚成功都同步这个固定引用。安装前核对已有 drop-in，保留站点已配置的其他设置。

| unit | 定时安排 | 执行动作 |
| --- | --- | --- |
| `weiquan-backup.timer` | 北京时间每天 03:15，随机延迟最多 15 分钟 | 用 `backup` profile 执行隔离加密备份，失败触发 `OnFailure`。 |
| `weiquan-cleanup.timer` | 每小时，随机延迟最多 10 分钟 | 在 app 执行 `python -m app.jobs.cleanup --limit 100`，失败触发 `OnFailure`。 |
| `weiquan-monitor.timer` | 开机 2 分钟后，之后约每 5 分钟 | 检查主机资源、容器重启、健康端点、队列、模型/邮件/验证码指标、Nginx 5xx 及备份时效，失败触发 `OnFailure`。 |

可选建 `/etc/weiquan/monitor.env`、`/etc/weiquan/alert.env`，均为 `root:root`、`0600`。

- `monitor.env` 可覆盖 `APP_BASE_URL`（默认 `http://127.0.0.1:8001`）、`APP_CONTAINER`（`weiquan-app`）、`POSTGRES_CONTAINER`（`weiquan-postgres`）、`DISK_PATH`（`/`）、`BACKUP_SUCCESS_MARKER`（`/srv/weiquan/backup-staging/last-success.json`）、`NGINX_ACCESS_LOG`（`/var/log/nginx/weiquan.access.log`）。可调阈值包括 `DISK_MAX_USED_PERCENT=80`、`MEM_MIN_AVAILABLE_PERCENT=10`、`SWAP_MAX_USED_PERCENT=20`、`LOAD_MAX_PER_CPU=2`、`RESTART_COUNT_MAX=3`、`NGINX_LOG_LINES=1000`、`NGINX_5XX_MAX=10`、`CONSULT_STREAM_FAILURE_MAX=10`、`MAIL_FAILURE_MAX=3`、`CAPTCHA_FAILURE_MAX=5`、`ATTACHMENT_MAX_AGE_SECONDS=3600`、`BACKUP_MAX_AGE_SECONDS=90000`。`PYTHON_BIN` 可指定 JSON 检查用解释器，默认按 Python 3、Python、jq 探测。
- `alert.env` 可设置 `ALERT_WEBHOOK_URL`（生产用 HTTPS）和 `ALERT_WEBHOOK_TOKEN`（可选 Bearer token），`ALERT_TIMEOUT_SECONDS` 默认 `10`。`ALERT_ALLOW_HTTP_LOCAL` 默认 `0`，值为 `1` 时仅允许本机 HTTP 测试地址。告警消息含 unit、主机和时间戳。没有 webhook 或投递失败时查看 journal 中的 `alert_degraded`。已配置时以接收端确实收到一条测试通知为验收。

首次先运行备份，再启用监控，避免空的成功标记触发告警。三个 timer 应有下一次调度时间。

```bash
systemctl start weiquan-backup.service
test -s /srv/weiquan/backup-staging/last-success.json
systemctl start weiquan-monitor.service
systemctl enable --now weiquan-backup.timer weiquan-cleanup.timer weiquan-monitor.timer
systemctl list-timers --all weiquan-backup.timer weiquan-cleanup.timer weiquan-monitor.timer
journalctl -u weiquan-backup.service -u weiquan-monitor.service --since today
```

通知接收人知道这是测试后，可运行一次 `systemctl start weiquan-alert@weiquan-monitor.service.service`。模板实例中保留被报告 unit 的 `.service` 后缀，末尾 `.service` 属于告警模板自身。检查 journal 的 `alert_sent` 并确认接收端收到。

## 8. 排障、回滚与恢复

| 信号 | 先核对 |
| --- | --- |
| `preflight_failed` | 旧标记文件、三份实际环境配置、运行目录权限，以及 `nginx -t`。 |
| `platform_providers_unconfigured` | 两个供应商的配置、官方网关和部署模式。配置变更后重建 app。 |
| `backup_failed` | PostgreSQL 16 客户端与服务端、独立备份角色、tmpfs 容量、`age` 接收者、OSS 权限及成功标记。 |
| `/ready` 503 | 检查返回体 `checks`。`session_database` 失败时核对实际迁移 revision。`statute_database` 或 `law_library` 失败时核对镜像与只读库。 |
| 公网 smoke 失败 | 查 TLS、CORS 同源配置、Nginx 到回环端口的代理、SSE 和 `/internal/` 拦截。 |

```bash
docker compose -f deploy/compose.production.yml logs --tail 100 app postgres
journalctl -u nginx -u weiquan-backup.service -u weiquan-cleanup.service -u weiquan-monitor.service --since today
tail -n 100 /var/log/nginx/weiquan.error.log
ls -l /srv/weiquan/logs
```

在受控终端查看日志，仅对外提供脱敏类别、状态码和请求 ID。仓库 logrotate 规则每日轮转 app JSONL 和 Nginx 站点日志，保留 14 份。

应用回滚前，从本次发布目录核对 `/srv/weiquan/release-state/previous-image` 和旧镜像是否仍可用。`rollback.sh` 使用上一个镜像、重新跑预检和 smoke，并更新状态文件。数据库 schema 保留在当前版本。`app/db/engine.py` 在本版仅接受 `20261202_0014`。如果旧镜像只支持迁移前版本，迁移成功后执行镜像回滚会导致旧应用的 `/ready` 失败。此时保持维护窗口，走兼容 `0014` 的前向修复或经批准的隔离恢复流程。首次部署没有旧镜像时，若在迁移建表前失败可修正后重试；一旦 `public.alembic_version` 已建立，严禁直接重跑 `deploy.sh`，须按下方“首次部署迁移后半途失败的安全续跑”执行。

```bash
STATE_DIR=/srv/weiquan/release-state
test -s "$STATE_DIR/previous-image"
docker image inspect --format '{{.Id}}' "$(<"$STATE_DIR/previous-image")"
PUBLIC_BASE_URL=https://weiquan.072988.xyz bash deploy/scripts/rollback.sh
export IMAGE_REF="$(<"$STATE_DIR/current-image")"
printf 'IMAGE_REF=%s\n' "$IMAGE_REF" > /etc/weiquan/release.env.changing
chmod 0600 /etc/weiquan/release.env.changing
mv -f /etc/weiquan/release.env.changing /etc/weiquan/release.env
docker inspect --format '{{.Config.Image}} {{.Image}}' weiquan-app
PUBLIC_BASE_URL=https://weiquan.072988.xyz bash deploy/scripts/smoke.sh
```

预期 `rollback_succeeded` 和 `smoke_succeeded`。若配置也随回滚恢复，按记录恢复已验证、与当前 schema 兼容的配置和 `/srv/weiquan/current` 指向，然后复验。发布过程中 app 已切换但 `current-image` 尚未更新时，以 `docker inspect` 确认实际运行引用。若备份失败且迁移尚未执行，可以运行 `IMAGE_REF="$old_image" docker compose -f deploy/compose.production.yml up -d --no-deps app` 并跑 smoke 恢复维护前服务。

### 首次部署迁移后半途失败的安全续跑

当首次部署已完成或开始执行 `alembic upgrade head`（`public.alembic_version` 表已创建），却在后续 `application_start_failed` 或 `smoke_failed` 等步骤中断时，**不可直接重试 `deploy/scripts/deploy.sh`**（即便继续传入 `ALLOW_INITIAL_DEPLOY=1` 也无效）：

- `deploy/scripts/deploy.sh:73-88` 通过 `to_regclass('public.alembic_version')` 探测到表已存在，判定 `database_exists=yes`。
- `deploy/scripts/deploy.sh:90-98` 随后进入已有库分支，执行 `compose run --rm --no-deps app /app/deploy/backup/backup-postgres.sh`。
- 在 `deploy/compose.production.yml:15-16` 中，`app` 服务仅挂载 `/etc/weiquan/app.env`，不挂载 `/etc/weiquan/backup.env`（只有 `deploy/compose.production.yml:122-123` 的 `backup` profile 服务挂载 `backup.env`）；因此缺少 `deploy/backup/backup-postgres.sh:32-39` 必需的 `PGHOST`、`PGPORT`、`PGUSER`、`PGPASSWORD`、`PGDATABASE`、`AGE_BACKUP_RECIPIENT` 及备份专用 OSS 凭据，最终在 `deploy.sh:95` 以 `deploy_failed category=backup_failed` 中断。

半途失败后的安全续跑流程如下：先修正导致失败的根因（如 `app.env`、Nginx 站点配置、证书或镜像问题；若改动了环境文件、Nginx 或镜像，先按第 4、5 节补跑 `bash deploy/scripts/preflight.sh`、镜像准备以及 `check_platform_providers.py` / `verify_refs.py` / `check_recall.py`），确认已导出 `RELEASE_DIR`、`IMAGE_REF` 和 `PUBLIC_BASE_URL` 后，先使用隔离的 `backup` profile 独立备份，再手动补跑迁移、重建启动、验收与状态落盘：

```bash
test -n "$RELEASE_DIR" && test -n "$IMAGE_REF" && test -n "$PUBLIC_BASE_URL"
cd "$RELEASE_DIR"
STATE_DIR=/srv/weiquan/release-state
mkdir -p -- "$STATE_DIR"

# 1. 确认 PostgreSQL 运行且 public.alembic_version 已存在
docker compose -f deploy/compose.production.yml up -d --no-recreate postgres
docker compose -f deploy/compose.production.yml exec -T postgres sh -ceu \
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc \
    "SELECT CASE WHEN to_regclass('\''public.alembic_version'\'') IS NULL THEN '\''no'\'' ELSE '\''yes'\'' END"'

# 2. 使用隔离 backup profile 先做一次独立备份并确认成功标记
/usr/bin/flock -n /run/lock/weiquan-backup.lock docker compose -f deploy/compose.production.yml \
    --profile backup run --rm --no-deps backup /app/deploy/backup/backup-postgres.sh
test -s /srv/weiquan/backup-staging/last-success.json

# 3. 手动补跑后续发布步骤（替代直接重跑 deploy.sh）
docker compose -f deploy/compose.production.yml run --rm --no-deps app python -m alembic upgrade head
docker compose -f deploy/compose.production.yml run --rm --no-deps -T app python -m alembic current \
    | grep -Fx '20261202_0014 (head)'
docker compose -f deploy/compose.production.yml up -d --no-deps --force-recreate app
PUBLIC_BASE_URL="$PUBLIC_BASE_URL" bash deploy/scripts/smoke.sh
docker compose -f deploy/compose.production.yml exec -T app \
    python scripts/check_platform_providers.py --require deepseek --require qwen
printf '%s\n' "$IMAGE_REF" > "$STATE_DIR/current-image.tmp"
mv -f "$STATE_DIR/current-image.tmp" "$STATE_DIR/current-image"
```

### 隔离数据库恢复与已知脚本限制

数据库恢复按 [加密备份与恢复](runbooks/backup-and-restore.md) 在隔离库执行。恢复环境须准备 `RESTORE_PGHOST`、`RESTORE_PGPORT`、`RESTORE_PGUSER`、`RESTORE_PGPASSWORD`、`RESTORE_PGDATABASE`、同值的 `RESTORE_CONFIRM_DATABASE`、`RESTORE_OUTPUT_DIR`、可读备份及删除清单的 OSS 凭据（`ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`OSS_ENDPOINT`、`OSS_BUCKET`），以及离线临时挂载且权限为 `0600` 的 `AGE_IDENTITY_FILE`。隔离环境须具备 PostgreSQL 16 的 `pg_restore` 与 `psql`、`age`、`sha256sum`、安装有 `oss2` 的 `python`（例如直接使用对应发布镜像容器）及充足的 `/dev/shm`。目标迁移版本 `EXPECTED_MIGRATION` 对本次升级后的备份填 `20261202_0014`，对升级前备份填第 5 节记录的原 revision（`restore-postgres.sh:7` 默认仍为 `20261113_0012`）。

> **已知脚本缺陷（`restore-postgres.sh:53` 时间戳解析失败）**：`deploy/backup/backup-postgres.sh:58` 使用 `date -u +%Y%m%dT%H%M%SZ` 生成无分隔符的紧凑时间戳（例如 `20261203T031500Z`），而 `deploy/backup/restore-postgres.sh:52-53` 用正则提取该串后直接执行 GNU `date -u -d "${BASH_REMATCH[1]}" +%s`。在 GNU coreutils 上，`date -u -d` 无法解析 `YYYYMMDDTHHMMSSZ` 紧凑格式，会报 `invalid date` 并以退出码 `1` 终止（受 `set -Eeuo pipefail` 影响，脚本会在第 53 行直接退出，甚至不会输出 `restore_failed`）。在该缺陷修复前，**请使用下面的手工拉取、校验、解密、恢复与删除重放命令替代直接执行 `restore-postgres.sh`**；若未来脚本修复后仍从源码目录运行 `restore-postgres.sh`，记得先按 `chmod a+x deploy/backup/replay-deletions.sh` 准备子脚本执行权限。

以下替代命令在子 shell 中严格复用 `deploy/backup/oss_objects.py` 与 `deploy/backup/replay-deletions.sh` 完成与 `restore-postgres.sh` 等价的全部校验和恢复动作（明文 dump 仅存于 `/dev/shm` 且退出自动清理；演练超过 24 小时的历史备份时，额外导出 `RESTORE_ALLOW_STALE=1`）：

```bash
read -r -p '待恢复的 OSS 对象键：' BACKUP_OBJECT_KEY
export BACKUP_OBJECT_KEY
export ALLOW_ISOLATED_RESTORE=1
export EXPECTED_MIGRATION="${EXPECTED_MIGRATION:-20261202_0014}"

(
    set -Eeuo pipefail
    umask 077

    RESTORE_RTO_SECONDS="${RESTORE_RTO_SECONDS:-14400}"
    STARTED_AT="$(date +%s)"
    WORK_DIR=""
    cleanup() {
        if [[ -n "$WORK_DIR" && -d "$WORK_DIR" ]]; then
            rm -rf -- "$WORK_DIR"
        fi
    }
    trap cleanup EXIT

    [[ "${ALLOW_ISOLATED_RESTORE:-}" == "1" ]]
    for variable in \
        RESTORE_PGHOST RESTORE_PGPORT RESTORE_PGUSER \
        RESTORE_PGPASSWORD RESTORE_PGDATABASE \
        RESTORE_CONFIRM_DATABASE AGE_IDENTITY_FILE \
        ALIYUN_ACCESS_KEY_ID ALIYUN_ACCESS_KEY_SECRET \
        OSS_ENDPOINT OSS_BUCKET RESTORE_OUTPUT_DIR BACKUP_OBJECT_KEY; do
        [[ -n "${!variable:-}" ]]
    done
    [[ "$RESTORE_CONFIRM_DATABASE" == "$RESTORE_PGDATABASE" ]]
    [[ -f "$AGE_IDENTITY_FILE" ]]
    [[ "$BACKUP_OBJECT_KEY" == backups/daily/weiquan-*.dump.age || \
       "$BACKUP_OBJECT_KEY" == backups/weekly/weiquan-*.dump.age ]]

    # 将紧凑时间戳 YYYYMMDDTHHMMSSZ 转为扩展 ISO-8601 再交给 GNU date 解析
    [[ "$BACKUP_OBJECT_KEY" =~ weiquan-([0-9]{8}T[0-9]{6}Z)\.dump\.age$ ]]
    COMPACT_TS="${BASH_REMATCH[1]}"
    ISO_TS="${COMPACT_TS:0:4}-${COMPACT_TS:4:2}-${COMPACT_TS:6:2}T${COMPACT_TS:9:2}:${COMPACT_TS:11:2}:${COMPACT_TS:13:2}Z"
    BACKUP_EPOCH="$(date -u -d "$ISO_TS" +%s)"
    AGE_SECONDS="$((STARTED_AT - BACKUP_EPOCH))"
    if ((AGE_SECONDS > 86400)) && [[ "${RESTORE_ALLOW_STALE:-}" != "1" ]]; then
        printf 'restore_failed category=rpo_exceeded\n' >&2
        exit 1
    fi

    # 1. 拉取加密备份与 SHA-256 校验文件到 /dev/shm，并校验摘要
    WORK_DIR="$(mktemp -d /dev/shm/weiquan-restore.XXXXXX)"
    ENCRYPTED="${WORK_DIR}/$(basename -- "$BACKUP_OBJECT_KEY")"
    CHECKSUM="${ENCRYPTED}.sha256"
    PLAIN_DUMP="${WORK_DIR}/restore.dump"
    python deploy/backup/oss_objects.py get --key "$BACKUP_OBJECT_KEY" --destination "$ENCRYPTED"
    python deploy/backup/oss_objects.py get --key "${BACKUP_OBJECT_KEY}.sha256" --destination "$CHECKSUM"
    (
        cd -- "$WORK_DIR"
        sha256sum --check "$(basename -- "$CHECKSUM")"
    )

    # 2. 使用离线临时私钥在 /dev/shm 内解密
    age --decrypt --identity "$AGE_IDENTITY_FILE" --output "$PLAIN_DUMP" "$ENCRYPTED"
    test -s "$PLAIN_DUMP"

    # 3. 恢复到隔离数据库并校验迁移版本与关键表
    export PGHOST="$RESTORE_PGHOST"
    export PGPORT="$RESTORE_PGPORT"
    export PGUSER="$RESTORE_PGUSER"
    export PGPASSWORD="$RESTORE_PGPASSWORD"
    export PGDATABASE="$RESTORE_PGDATABASE"

    pg_restore \
        --exit-on-error \
        --clean \
        --if-exists \
        --no-owner \
        --no-privileges \
        --dbname="$PGDATABASE" \
        "$PLAIN_DUMP"

    VERSION="$(psql -X -v ON_ERROR_STOP=1 -Atqc 'SELECT version_num FROM alembic_version')"
    [[ "$VERSION" == "$EXPECTED_MIGRATION" ]]
    psql -X -v ON_ERROR_STOP=1 -Atqc \
        'SELECT count(*) FROM users;
         SELECT count(*) FROM consultation_sessions;
         SELECT count(*) FROM quota_reservations;' >/dev/null

    # 4. 重放删除清单、清理到期会话并写入 restore-ready 标记
    bash deploy/backup/replay-deletions.sh
    psql -X -v ON_ERROR_STOP=1 -Atqc \
        "DELETE FROM consultation_sessions
         WHERE deleted_at IS NULL
           AND expires_at <= NOW();" >/dev/null

    ELAPSED="$(( $(date +%s) - STARTED_AT ))"
    ((ELAPSED <= RESTORE_RTO_SECONDS))
    mkdir -p -- "$RESTORE_OUTPUT_DIR"
    MARKER="${RESTORE_OUTPUT_DIR%/}/restore-ready"
    printf 'backup_key=%s\nmigration=%s\nelapsed_seconds=%s\n' \
        "$BACKUP_OBJECT_KEY" "$VERSION" "$ELAPSED" >"${MARKER}.tmp"
    mv -f -- "${MARKER}.tmp" "$MARKER"
    printf 'restore_succeeded elapsed_seconds=%s\n' "$ELAPSED"
)
```

上述步骤在指定隔离库运行会清理同名对象的 `pg_restore`，验证迁移和关键表，随后由 `replay-deletions.sh` 重放删除清单及清理到期会话。检查 `restore-ready`、数据范围和支付对账结果，获得切换批准后才恢复公网写入。恢复或演练结束后立即销毁临时挂载的离线私钥文件 `$AGE_IDENTITY_FILE`，并保留受影响的生产卷用于排查。

发布记录包含源码 SHA、镜像引用与 ID、迁移前后 revision、备份对象与校验状态、smoke 结果、法规条数、上线门控、定时任务与告警验证结果，以及仍待完成的真实模型或支付验收项。
