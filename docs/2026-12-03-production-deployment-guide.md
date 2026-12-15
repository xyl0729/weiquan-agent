# 维权助手生产部署手册

## 2026-12-09 免费 Kado 候选版

这一版同时更新后端、前端和发布脚本。第 1 节中的 12 月 6 日分支名仅适用于当时的首页补丁。发布前记录本次实际源码包的 SHA-256 和构建出的镜像 ID，已有站点按第 5 节升级并保留可恢复备份。

匿名试用使用免费 Kado 时，在服务器的 `app.env` 设置 `ANONYMOUS_TRIAL_ENABLED=true`、`TRIAL_LLM_PROVIDER=kado_free`、`TRIAL_ALLOW_PAID_DEEPSEEK=false`，并从服务器的私密配置渠道注入 `KADO_TRIAL_API_KEY`。其余开放条件、超时和额度见第 3 节。登录后使用自有 Kado Key 的工具还需允许主机 `api.kado.so`。

发布后按第 6 节检查 HTTPS、`/ready`、前端资源和流式接口，再从未登录页面提交已验收的假货样本，核对方案、沟通稿和引用。登录后分别检查材料审阅、交叉核对、文书和时间线。记录错误码以区分渠道限流、超时和内容校验失败。


## 2026-12-06 首页滚动条修复

本次发布把未登录首页的滚动条移到主区域最右侧，保留居中的表单、匿名试用提示及滚动操作。修复以 `cef64ef` 为基线，当前在本地工作区。生产构建和前端 802 项测试已通过。浏览器已验证未登录、开始试用、桌面居中、小屏间距及相关咨询流程。

**已上线站点按下面顺序升级。** 本次补丁是前端样式和回归测试，数据库目标版本仍是 `20261204_0017`，沿用站点当前的 Nginx 和应用环境配置。

1. 将本次修复纳入获批发布提交，记录完整 SHA，按第 1 节发布。服务器使用第 2 节的 Git 检出命令放到新发布目录，保留正在运行的版本作为回滚锚点。
2. 按第 4 节固定新镜像并执行预检，再执行第 5 节的**已有数据库升级**流程。记录旧镜像，确认备份成功后再切换应用。`ALLOW_INITIAL_DEPLOY=1` 仅适用于空库首次部署。
3. 按第 6 节确认 `smoke_succeeded`，核对 `docker inspect` 返回的新镜像。用桌面浏览器新开无痕窗口访问首页，分别在开始试用前、同意隐私政策进入试用后查看。页面需要滚动时，滚动条贴主区域最右侧，表单仍然居中，底部的常见咨询场景可以滚到。
4. 验收通过后按第 7 节同步发布目录和计划备份的镜像引用。若需回滚，按第 8 节切回登记的旧镜像并复跑巡检。

## 2026-12-05 发布交接

本次候选版包含支付弹窗和窄屏布局修复。前端生产构建成功，前端 802 项、后端 5,052 项、PostgreSQL 集成 64 项、Playwright 浏览器 315 项通过。后端另有 1 项因 Windows 无法创建符号链接而跳过。目标数据库版本为 `20261204_0017`，镜像包含核心法库 121 条和 2026-10-25 快照扩展法库 5,563 条。

本地验收覆盖 `codex/prelaunch-plan25` 上以 `af2bb75` 为基线的工作区。该轮修复随后纳入 `cef64ef`。正式环境应使用通过预发布验收的同一镜像摘要。

**先走预发布。** 使用独立 Linux 主机或虚拟机、独立数据库和 HTTPS 域名。生产 Compose 固定了容器名、卷名、宿主机端口和目录，原样运行时每台主机承载一套实例。先设置 `ROLLOUT_STAGE=internal`、`PUBLIC_LAUNCH_APPROVED=false`、`ANONYMOUS_TRIAL_ENABLED=false`、`NEW_WORK_ENABLED=true` 和 `REQUIRE_CASE_ENTITLEMENT_FOR_AI_TOOLS=false`。使用受控账号执行第 6 节。真实邮件、模型、商户支付和 OSS 恢复通过目标环境验收后，再批准对应的公开功能。

首次部署从第 2 节配置 Linux、Nginx 与环境文件，再走第 4 节。已有站点核对第 1 至 4 节的发布准备后，走第 5 节备份和升级。两条路径都走第 6 节验收，并保留第 8 节的回滚及恢复信息。`https://weiquan.072988.xyz` 是下面的生产域名示例。

## 1. 发布前准备

- 服务器需要 Linux、Bash、Docker Engine 和 Compose 插件、Nginx、systemd、flock、logrotate、curl，以及 Python 3 或 jq。确认 DNS、80/443、正式 TLS 证书和续期可用，应用仅绑定宿主机 `127.0.0.1:8001`，PostgreSQL 只在 Compose 网络内提供服务。构建模式还需要访问 Docker 基础镜像、npm、PGDG、Debian 软件源及 Dockerfile 配置的 PyPI 镜像。
- 发布前登记当前 Git 提交、`weiquan-app` 的镜像引用与 ID、实际 PostgreSQL 迁移版本、部署配置版本和最近可恢复备份的对象键。保留上一镜像及其源码目录，提前在隔离库验证旧镜像能否读取升级后的 schema。确认支付启用时已有订单和回调的处置安排。
- 在离线受控环境清点旧发布包、备份和副本。对曾以明文出现的私钥或凭据先做泄露处置，在凭据签发方轮换或吊销，并核对切换后的访问。对 `age` 历史备份保留必要的离线旧解密身份，确认保留期内仍可恢复后再清理。清理旧发布包之前先确认它已退出回滚窗口。
- 服务器通过 Git 获取源码。上传前离线审查本次提交和待同步的 Git 历史，发布内容应包括 Dockerfile、`deploy/`、迁移、前端 lockfile 和 `data/legal_library/2026-10-25/` 的三份跟踪文件。真实 `.env`、私钥、生产备份、本地数据库和用户材料均留在受控位置。凭据通过服务器的私密配置渠道注入，操作时关闭 shell xtrace，Compose 配置检查使用 `config --quiet`。

本地发布人核对已获批提交后，将它推到单独的发布分支。示例使用 `origin` 和 `release/weiquan-2026-12-06-home-scroll`。采用其他远端或分支时，服务器使用同一个分支名和获批 SHA。

```powershell
$releaseSha = (Read-Host '已批准提交的完整 SHA').Trim()
$releaseBranch = 'release/weiquan-2026-12-06-home-scroll'
$headSha = git rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $releaseSha -cnotmatch '^[0-9a-f]{40}$' -or $headSha -cne $releaseSha) {
    throw '当前 HEAD 必须与已批准的完整 SHA 一致'
}
$worktreeStatus = git status --porcelain
if ($LASTEXITCODE -ne 0 -or $worktreeStatus) {
    throw '请确认已批准的修复已完整纳入提交，且发布工作区干净'
}
git ls-files -- data/legal_library/2026-10-25
git push origin "${releaseSha}:refs/heads/$releaseBranch"
if ($LASTEXITCODE -ne 0) { throw '发布分支推送失败' }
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

克隆本次发布。填入仓库地址、本地发布人登记的发布分支和完整提交 SHA。仓库地址使用不含口令或令牌的 URL，访问授权由服务器的 Git 凭据机制提供。

```bash
set -euo pipefail
read -r -p '仓库 URL：' REPO_URL
read -r -p '发布分支 [release/weiquan-2026-12-06-home-scroll]：' RELEASE_BRANCH
read -r -p '已批准提交的完整 SHA：' RELEASE_SHA
[[ "$RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]]
RELEASE_BRANCH="${RELEASE_BRANCH:-release/weiquan-2026-12-06-home-scroll}"
git check-ref-format --branch "$RELEASE_BRANCH" >/dev/null
RELEASE_DIR="/srv/weiquan/releases/$RELEASE_SHA"
(umask 022; git clone --branch "$RELEASE_BRANCH" --single-branch "$REPO_URL" "$RELEASE_DIR")
cd "$RELEASE_DIR"
test "$(git rev-parse HEAD)" = "$RELEASE_SHA"
```

仓库 `deploy/` 下的全部 11 个 `.sh` 脚本（`deploy/scripts/*.sh` 4 个、`deploy/monitoring/*.sh` 2 个、`deploy/backup/*.sh` 5 个，含 `replay-deletions.sh`）现已统一以 `100755` 可执行位跟踪，检出后即可直接执行：

- 在宿主机可直接运行 `./deploy/scripts/preflight.sh`、`./deploy/scripts/deploy.sh`、`./deploy/scripts/smoke.sh`、`./deploy/scripts/rollback.sh`（或继续用 `bash deploy/scripts/...`）。监控和告警的 systemd unit 仍通过 `/usr/bin/bash` 调用 `deploy/monitoring/check-services.sh` 和 `deploy/monitoring/send-alert.sh`。
- 生产备份在隔离的 `backup` profile 容器中调用 `/app/deploy/backup/backup-postgres.sh`，Dockerfile 也会将镜像内 `/app/deploy/backup/*.sh` 统一设为 `0555`。在独立 Linux 环境直接从 Git 检出目录运行 `deploy/backup/backup-postgres.sh` 或 `deploy/backup/restore-postgres.sh` 时，子脚本 `check-postgres-compatibility.sh`、`prune-backups.sh` 和 `replay-deletions.sh` 默认已具可执行权限，无需再手工 `chmod a+x`（若经非 POSIX 介质拷贝导致执行位丢失，再补设 `chmod 0755 deploy/backup/*.sh`）。

首次上线先完成证书签发。使用 HTTP-01 时让现有 ACME 客户端通过 `/var/www/letsencrypt` 提供 challenge，待证书文件就位再加载仓库的完整 HTTPS 配置。已有站点若 Nginx 正在服务，先比对线上站点配置、域名和证书续期方式，再安排配置重载。以下命令使用生产示例域名和 `/etc/nginx/sites-enabled/` 布局。用于预发布时先把配置内的 `server_name` 和证书路径换为预发布域名，再按实际配置名安装。其他布局安装到主配置实际加载的目录，同一虚拟主机只启用一份。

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
| 推荐 | `LLM_TIMEOUT_SECONDS`、`LLM_TOTAL_TIMEOUT_SECONDS`、`LLM_MAX_RETRIES` | 模板为 `45`、`90`、`1`。匿名免费模型的正式方案已在 90 秒总时限下实测，已有部署启用匿名免费模型时同步更新 `LLM_TOTAL_TIMEOUT_SECONDS=90`。生产总等待时间上限为 90 秒。 |
| 必填 | `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`DIRECTMAIL_ACCOUNT_NAME` | 使用 app 专用 RAM 身份，授权 DirectMail 发信和私有 OSS 的删除清单前缀写入。邮箱使用已验证的发信地址。 |
| 必填 | `OSS_ENDPOINT`、`OSS_BUCKET`、`DELETION_MANIFEST_RECIPIENT` | 填实际 HTTPS OSS endpoint、私有 Bucket 名和加密删除清单用的 `age` 公开接收者。 |
| 推荐 | `DIRECTMAIL_REGION`、`DIRECTMAIL_FROM_ALIAS`、`TRUSTED_PROXY_CIDRS` | 邮件区域默认 `cn-hangzhou`，发件别名默认 `维权咨询助手`。代理只信任回环和实际代理来源，Docker 桥接范围按生产网络核对。 |
| 推荐 | `ROLLOUT_STAGE`、`PUBLIC_LAUNCH_APPROVED`、`NEW_WORK_ENABLED` | 先设 `internal` 或 `invited` 验收，批准公网开放后同时设 `ROLLOUT_STAGE=public`、`PUBLIC_LAUNCH_APPROVED=true`。正常受理设置 `NEW_WORK_ENABLED=true`。 |
| 推荐 | `INVITED_USER_LIMIT`、`REGISTRATION_CAPACITY_LIMIT`、`SESSION_RETENTION_DAYS` | 按批准的规模设置人数，模板两个上限均为 `1001`。会话保留默认且最多 `30` 天。 |
| 推荐 | `REGISTERED_DAILY_TOKEN_QUOTA`、`PLATFORM_DAILY_TOKEN_QUOTA`、`DAILY_SPEND_LIMIT_USD`、`DOCUMENT_GENERATION_ATTEMPT_LIMIT_PER_DAY` | 模板依次为 `10000000`、`1000000`、`5.0`、`30`。按实际预算核对。 |
| 可选 | `PLATFORM_MAX_USD_PER_MILLION_TOKENS`、`DEEPSEEK_PRICE_INPUT_PER_MILLION`、`DEEPSEEK_PRICE_OUTPUT_PER_MILLION` | 可设置每百万 token 的美元单价上限。DeepSeek 输入、输出价均须配置或均留空。 |
| 可选 | `ANONYMOUS_TRIAL_ENABLED`、`TRIAL_LLM_PROVIDER`、`OPENROUTER_API_KEY`、`SILICONFLOW_TRIAL_API_KEY`、`KADO_TRIAL_API_KEY`、`TRIAL_ALLOW_PAID_DEEPSEEK` | 生产匿名试用仅在 `public` 且 `PUBLIC_LAUNCH_APPROVED=true` 时开放。默认 `openrouter_free` 使用固定的 NVIDIA 免费模型并设置零价格上限。`siliconflow_free` 使用截至北京时间 2026 年 12 月 15 日的 Xing4.1-Preview 免费期。站点承担 DeepSeek 费用时，可同时设置 `TRIAL_LLM_PROVIDER=deepseek` 和 `TRIAL_ALLOW_PAID_DEEPSEEK=true`，提取、生成和内容核对均使用官方 Flash，计入现有试用及平台令牌限额。渠道切换后试用者需重新确认隐私说明。免费期结束、所选密钥缺失、选择未启用的渠道或显式关闭时，匿名试用关闭。 |
| 可选 | `TRIAL_TOTAL_QUOTA`、`TRIAL_GLOBAL_DAILY_QUOTA` | 站内试用次数默认分别为 `5` 和 `50`，同时也是上限。一次咨询可能产生多次模型请求，服务商另行计算额度。 |
| 推荐 | `REQUIRE_CASE_ENTITLEMENT_FOR_AI_TOOLS`、`CASE_PRO_PASS_PRICE_FEN` | 免费公测设 `false`，五项 AI 工具免通行证门槛。默认单案价格 `1990` 分（19.90 元）。收费模式经批准后才设 `true`。配置支付渠道会单独开放相应的下单能力。 |
| 可选 | `CAPTCHA_ENABLED`、`CAPTCHA_SCENE_ID`、`CAPTCHA_PREFIX`、`CAPTCHA_ENDPOINT` | 默认 `false`。启用后场景 ID、前缀必填，endpoint 默认 `captcha.cn-shanghai.aliyuncs.com`。 |

Compose 为 app 固定注入 `STATUTES_DB_PATH=/app/data/statutes.db` 和 `LAW_LIBRARY_DB_PATH=/app/data/law-library.db`，后者用于法规查询及咨询补充检索（2026-10-25 快照全量 5,563 条机器核验法条）。Compose 同时设置 `ATTACHMENT_TEMP_DIR=/app/.runtime/attachments`、`BACKUP_STAGING_DIR=/srv/weiquan/backup-staging`、`LOG_DIR=/srv/weiquan/logs`。这些值来自 Compose 的 `environment`，优先于 `app.env`。发布时直接使用镜像内由 Dockerfile 构建并设为 `0444` 的只读法库（注：本地开发模式 `DEPLOYMENT_MODE=local` 下，仅当使用默认 `data/statutes.db` 且未显式设置 `LAW_LIBRARY_DB_PATH` 时，应用才会按 `90a65dd` 自动发现项目根目录的 `data/law-library.db`；生产模式不走本地自动发现，始终以 Compose 显式注入路径为准）。

使用 Kado Managed Free 开放匿名试用时，在 app.env 设置 `TRIAL_LLM_PROVIDER=kado_free` 和 `TRIAL_ALLOW_PAID_DEEPSEEK=false`，通过 `KADO_TRIAL_API_KEY` 注入免费密钥。候选配置使用 `LLM_STREAM_FIRST_CONTENT_TIMEOUT_SECONDS=35` 和 `LLM_TOTAL_TIMEOUT_SECONDS=90`。为匿名 Kado 页面配置 `KADO_TRIAL_STREAM_BUDGET_SECONDS=150`，让多步咨询共享这段时间完成成稿和审核。省略此配置时沿用全站总时限。自有 API 功能若也需要 Kado，将 `api.kado.so` 加入现有 `CUSTOM_LLM_ALLOWED_HOSTS`，在页面选用 `https://api.kado.so/v1` 和模型 `kado`。自有 API 使用用户在该页面提供的密钥。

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

小内存服务器可直接导入隔离环境验过的应用镜像。将镜像压缩包和配套的 SHA-256 校验文件放在同一目录，先运行 `sha256sum -c 校验文件`，通过后运行 `docker load -i 镜像压缩包`。用 `docker tag 导入的镜像标签 weiquan-agent:本次唯一版本号` 设置发布标签。在下面的预检和发布步骤中，将 `IMAGE_SOURCE` 设为 `local`，`IMAGE_REF` 设为这个唯一标签。这一路径使用本地应用镜像，PostgreSQL 仍按 Compose 中固定的摘要拉取。

从本次 Git 发布目录执行预检。下面是在服务器构建的示例，标签中的完整提交 SHA 对应本次检出。每个标签只用于一次发布产物。已上传到镜像仓库并完成预发布验收的镜像，通过 `IMAGE_SOURCE=pull` 和 `IMAGE_REF=镜像仓库/镜像名@sha256:摘要` 正式发布。`latest` 会被脚本拒绝。

```bash
cd "$RELEASE_DIR"
export IMAGE_SOURCE=build
export IMAGE_REF="weiquan-agent:$RELEASE_SHA"
read -r -p '本环境 HTTPS 站点根地址：' PUBLIC_BASE_URL
[[ "$PUBLIC_BASE_URL" =~ ^https://[A-Za-z0-9._-]+(:[0-9]+)?$ ]]
export PUBLIC_BASE_URL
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

`deploy.sh` 会再次预检、准备镜像、检查双供应商配置与核心法库，随后 `up -d --no-recreate postgres`。脚本用 `public.alembic_version` 是否存在决定备份分支，因此由部署人先确认首次库确为空。随后它运行 `python -m alembic upgrade head`，强制重建 app，执行 smoke 和双供应商检查。成功输出 `deploy_succeeded image=...`，并更新 `/srv/weiquan/release-state/current-image`。若首次部署在迁移建表后的步骤中断，修复根因后按第 8 节“首次部署迁移后半途失败的续跑”继续执行（此时 `deploy.sh` 会按已有库分支走隔离 `backup` profile 容器执行前置备份，或按 fail-closed 规则配合 `SKIP_PRE_DEPLOY_BACKUP=1` 复用刚完成的备份标记）。继续第 6 节，按当前上线阶段初始化验收账号后再做登录态检查。

## 5. 已有 PostgreSQL 的升级

`deploy/scripts/deploy.sh` 在探测到 `public.alembic_version` 已存在时，现已默认通过隔离的 **`backup` profile 容器** 执行前置备份（`docker compose -f deploy/compose.production.yml --profile backup run --rm --no-deps backup /app/deploy/backup/backup-postgres.sh`），直接加载 `/etc/weiquan/backup.env` 并保留三份环境文件的权限边界，不再从 `app` 容器调用备份脚本。`ALLOW_INITIAL_DEPLOY=1` 仍不会跳过已有库的备份分支。

`deploy.sh` 同时支持 **fail-closed** 的前置备份跳过开关（用于维护窗口内刚完成独立加锁备份后避免重复备份）：

| 变量 | 默认值 | 校验与行为（fail-closed） |
| --- | --- | --- |
| `SKIP_PRE_DEPLOY_BACKUP` | `0` | 仅接受 `0` 或 `1`（其他值报 `deploy_failed category=invalid_SKIP_PRE_DEPLOY_BACKUP`）。为 `0` 时调用隔离 `backup` profile 容器执行前置备份；为 `1` 时仅在通过下方成功标记校验后输出 `deploy_notice pre_deploy_backup=skipped` 并继续迁移。 |
| `BACKUP_SUCCESS_MARKER` | `/srv/weiquan/backup-staging/last-success.json` | 当 `SKIP_PRE_DEPLOY_BACKUP=1` 时，文件必须存在、可读且非空（否则 `recent_backup_marker_missing`），且包含通过 GNU `date -u` 往返校验的 UTC ISO-8601 字段 `"completed_at": "YYYY-MM-DDTHH:MM:SSZ"`（否则 `recent_backup_marker_invalid`）。 |
| `PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS` | `3600` | 仅接受正整数 `^[1-9][0-9]*$`（非法值报 `invalid_PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS`）。要求 `0 <= (now_utc - completed_at) <= PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS`，超时或未来时间戳均以 `recent_backup_marker_stale` 拒绝。 |

> **使用限制**：`SKIP_PRE_DEPLOY_BACKUP=1` 仅校验本地成功标记文件及其时间戳，不二次校验 OSS 对象完整性，也无法检测标记生成后的数据库写入；**仅限**在停写维护窗口内刚完成独立隔离备份并已人工确认 `backup_succeeded` 与 OSS 对象后立即使用。此外，`deploy.sh` 自身不会获取 `/run/lock/weiquan-backup.lock`，也不会在备份前停止 `app`。若需严格停写并防止与 `weiquan-backup.timer` 并发冲突，请按下方维护窗口流程执行；仅在确认无并发计划备份且可接受不停写快照时，才直接执行默认 `bash deploy/scripts/deploy.sh`。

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
    local)
        docker image inspect "$IMAGE_REF" >/dev/null || exit 1
        docker compose -f deploy/compose.production.yml pull postgres
        ;;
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
    | grep -Fx '20261204_0017 (head)'
docker compose -f deploy/compose.production.yml run --rm --no-deps -T app python -c \
    'import sqlite3; db=sqlite3.connect("file:/app/data/law-library.db?mode=ro", uri=True); count=db.execute("SELECT count(*) FROM statutes").fetchone()[0]; assert count == 5563; print(count)'
docker compose -f deploy/compose.production.yml up -d --no-recreate postgres
docker compose -f deploy/compose.production.yml exec -T postgres sh -ceu \
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT version_num FROM alembic_version"'
```

`alembic heads` 应显示唯一 `20261204_0017 (head)`。最后一条命令应返回原数据库的 revision，先登记这个版本。暂停外部写入并在窗口内停止 app，再使用与计划备份相同的锁执行一次独立隔离备份。若锁被占用，等现有任务结束后重新执行备份，再继续迁移。

```bash
mkdir -p -- "$STATE_DIR"
printf '%s\n' "$old_image" > "$STATE_DIR/previous-image.tmp"
mv -f "$STATE_DIR/previous-image.tmp" "$STATE_DIR/previous-image"
docker compose -f deploy/compose.production.yml stop app
/usr/bin/flock -n /run/lock/weiquan-backup.lock docker compose -f deploy/compose.production.yml \
    --profile backup run --rm --no-deps backup /app/deploy/backup/backup-postgres.sh
test -s /srv/weiquan/backup-staging/last-success.json
```

本次备份必须输出 `backup_succeeded`。核对成功标记本次更新且 OSS 上存在该对象和对应 `.sha256` 后再继续。备份失败时保留旧 schema，使用旧镜像恢复服务并核对健康检查。随后在 `PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS`（默认 3600 秒）窗口内复用该成功标记执行 `deploy.sh` 完成迁移、重建、验收与状态落盘：

```bash
SKIP_PRE_DEPLOY_BACKUP=1 bash deploy/scripts/deploy.sh
docker compose -f deploy/compose.production.yml exec -T app python -m alembic current \
    | grep -Fx '20261204_0017 (head)'
```

上述命令应依次输出 `deploy_notice pre_deploy_backup=skipped`、`smoke_succeeded` 和 `deploy_succeeded image=...`，随后 `alembic current` 返回 `20261204_0017 (head)`。若确认无并发 `weiquan-backup.service` 运行且无需单独加锁预备份，也可直接运行 `bash deploy/scripts/deploy.sh`（默认 `SKIP_PRE_DEPLOY_BACKUP=0`），由脚本自动调用隔离 `backup` profile 容器完成前置备份。`20261202_0013_s02_hardening.py` 接在 `20261113_0012` 后，`20261202_0014_case_entitlements.py` 接在 `0013` 后，再依次升级到 `20261204_0015`、`20261204_0016` 和 `20261204_0017`。注意：若迁移成功后 `smoke.sh` 失败且 `previous-image` 存在，`deploy.sh` 会自动尝试 `rollback.sh` 回滚镜像（不回滚 schema）；若旧镜像不兼容 `20261204_0017`，保持维护窗口并按第 8 节处理。保留 PostgreSQL 容器和 `weiquan-postgres-data` 卷，避免 `docker compose down -v`。环境文件及 Nginx 配置若随发布调整，也要保留其受保护的可恢复版本。

## 6. 部署后验收

在服务器运行公开与回环巡检。沿用第 4 节导出的 `PUBLIC_BASE_URL`，新终端须重新导出实际目标地址。`app.env` 中的同名变量只配置容器。需要从其他机器巡检时，可设置 `SMOKE_SKIP_LOCAL=1` 并保留 `PUBLIC_BASE_URL`。`smoke.sh` 检查存活、就绪、本地指标、HTTPS 页面、安全头、同源 CORS、SSE 预检和公网指标 404。SSE 用 OPTIONS 检查代理，整个巡检不消耗模型额度。下面的 JSON 断言命令使用服务器的 `python3`。

```bash
test -n "${PUBLIC_BASE_URL:?请先导出第 4 节的站点地址}"
bash deploy/scripts/smoke.sh
docker compose -f deploy/compose.production.yml ps
docker inspect --format '{{.Config.Image}} {{.Image}}' weiquan-app
docker compose -f deploy/compose.production.yml exec -T app python -m alembic current
docker compose -f deploy/compose.production.yml exec -T app \
    python scripts/check_platform_providers.py --require deepseek --require qwen

curl -fsS http://127.0.0.1:8001/live
curl -fsS http://127.0.0.1:8001/ready | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["status"] == "ready"; assert all(d["checks"][k] == "ok" for k in ("session_database", "statute_database", "law_library")); print(d["checks"])'
curl -fsS "$PUBLIC_BASE_URL/api/tools/laws?limit=1" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["total_statutes"] == 5563 and d["verification_mode"] == "machine_verified"; print(d["total_statutes"], d["verification_mode"])'
curl -fsS "$PUBLIC_BASE_URL/api/runtime-config" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("identity_mode") == "account"; assert isinstance(d.get("anonymous_trial_enabled"), bool); print(d)'
```

应得到 `smoke_succeeded`、`20261204_0017 (head)`、`5563 machine_verified` 和生产身份模式 `account`。按发布阶段核对 `anonymous_trial_enabled`。`/ready` 验证扩展法库可读且为机器核验库，精确条数以法规接口验收为准。浏览器确认新版前端能加载静态资源，法规页能翻页，搜索旅游法、保险法和物业管理条例可查看原文与来源。扩展库的效力时间以快照为准。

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

### 预发布现场验收

| 项目 | 完成标准 |
| --- | --- |
| 账号和邮件 | 测试邮箱实际收验证码，完成验证、登录和退出。`internal` 阶段确认自助注册与匿名试用关闭。 |
| 模型和案件 | 双供应商脚本确认配置后，用受控账号分别选择 DeepSeek 和 Qwen 发起一次测试咨询，查看流式输出与用量记录。检查案件历史、材料上传和文书导出。免费模式下验证无需通行证。 |
| 本次界面修复 | 用 324px 视口打开测试案件，确认提示条出现时仍能点开「查看案件资料」，标题可读且文书主要输入框在首屏。桌面拖动工作台侧栏后，中央内容仍可正常使用。 |
| 支付 | 在批准接入支付的环境里，通过测试账号的 `GET /api/sessions/{sid}/entitlement` 核对 `enforcement_enabled`、`price_fen` 和 `enabled_payment_channels`。对每个计划启用的渠道，按获批方案验证下单、到账、重复通知、退款和渠道对账。关闭购买弹窗后完成全额退款，再打开并点击取码，首次请求应生成新订单。核对历史订单和账务记录。 |
| 备份和恢复 | 确认目标环境实际备份到私有 OSS，再按第 8 节在隔离库恢复，观察到 `restore-ready`，核对迁移版本和删除清单重放。 |

保持未完成验收的功能关闭。验收完成并批准时，依实际开放范围调整第 3 节环境变量，重建 app，然后重复本节的巡检和获准功能验收。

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
| `weiquan-cleanup.timer` | 每小时，随机延迟最多 10 分钟 | 在 app 执行 `python -m app.jobs.cleanup --limit 100`，失败触发 `OnFailure`。每轮最多复核 10 笔旧单，同单自动尝试至少间隔 30 分钟。日志字段 `legacy_checkout_orders_settled` 统计资金状态已核定的订单。 |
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
| `backup_failed` | 隔离 `backup` profile 容器使用的 `/etc/weiquan/backup.env`、PostgreSQL 16 客户端与服务端、独立备份角色、tmpfs 容量、`age` 接收者、OSS 权限及成功标记。 |
| `recent_backup_marker_missing` / `recent_backup_marker_invalid` / `recent_backup_marker_stale` | 仅在 `SKIP_PRE_DEPLOY_BACKUP=1` 时触发。核对 `BACKUP_SUCCESS_MARKER`（默认 `/srv/weiquan/backup-staging/last-success.json`）可读非空、`completed_at` 为合法 UTC ISO-8601、宿主机时钟同步且未超出 `PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS`（默认 3600 秒）；否则先补跑隔离备份或取消跳过标志。 |
| `/ready` 503 | 检查返回体 `checks`。`session_database` 失败时核对实际迁移 revision。`statute_database` 或 `law_library` 失败时核对镜像与只读库。 |
| `public_runtime_config_invalid` | 核对运行镜像、域名和反向代理是否命中本次 app。`/api/runtime-config` 应包含布尔字段 `anonymous_trial_enabled`。 |
| 其他公网 smoke 失败 | 查 TLS、CORS 同源配置、Nginx 到回环端口的代理、SSE 和 `/internal/` 拦截。 |

```bash
docker compose -f deploy/compose.production.yml logs --tail 100 app postgres
journalctl -u nginx -u weiquan-backup.service -u weiquan-cleanup.service -u weiquan-monitor.service --since today
tail -n 100 /var/log/nginx/weiquan.error.log
ls -l /srv/weiquan/logs
```

在受控终端查看日志，仅对外提供脱敏类别、状态码和请求 ID。仓库 logrotate 规则每日轮转 app JSONL 和 Nginx 站点日志，保留 14 份。

应用回滚前，从本次发布目录核对 `/srv/weiquan/release-state/previous-image` 和旧镜像是否仍可用。`rollback.sh` 使用上一个镜像、重新跑预检和 smoke，并更新状态文件。数据库 schema 保留在当前版本。`app/db/engine.py` 在本版仅接受 `20261204_0017`。如果旧镜像只支持迁移前版本，迁移成功后执行镜像回滚会导致旧应用的 `/ready` 失败。此时保持维护窗口，走兼容 `0017` 的前向修复或经批准的隔离恢复流程。降级到 `0016` 会丢失新增的资金凭证以及独立关停状态。首次部署没有旧镜像时，若在迁移建表前失败可修正后重跑 `ALLOW_INITIAL_DEPLOY=1 bash deploy/scripts/deploy.sh`；一旦 `public.alembic_version` 已建立，按下方“首次部署迁移后半途失败的续跑”执行。

```bash
STATE_DIR=/srv/weiquan/release-state
test -n "${PUBLIC_BASE_URL:?请先导出第 4 节的站点地址}"
test -s "$STATE_DIR/previous-image"
docker image inspect --format '{{.Id}}' "$(<"$STATE_DIR/previous-image")"
bash deploy/scripts/rollback.sh
export IMAGE_REF="$(<"$STATE_DIR/current-image")"
printf 'IMAGE_REF=%s\n' "$IMAGE_REF" > /etc/weiquan/release.env.changing
chmod 0600 /etc/weiquan/release.env.changing
mv -f /etc/weiquan/release.env.changing /etc/weiquan/release.env
docker inspect --format '{{.Config.Image}} {{.Image}}' weiquan-app
bash deploy/scripts/smoke.sh
```

预期 `rollback_succeeded` 和 `smoke_succeeded`。若配置也随回滚恢复，按记录恢复已验证、与当前 schema 兼容的配置和 `/srv/weiquan/current` 指向，然后复验。发布过程中 app 已切换但 `current-image` 尚未更新时，以 `docker inspect` 确认实际运行引用。若备份失败且迁移尚未执行，可以运行 `IMAGE_REF="$old_image" docker compose -f deploy/compose.production.yml up -d --no-deps app` 并跑 smoke 恢复维护前服务。

### 首次部署迁移后半途失败的续跑

当首次部署已完成或开始执行 `alembic upgrade head`（`public.alembic_version` 表已创建），却在后续 `application_start_failed` 或 `smoke_failed` 等步骤中断时，`deploy/scripts/deploy.sh:103-135` 在下次运行会探测到 `database_exists=yes` 并进入已有库分支（即便仍传入 `ALLOW_INITIAL_DEPLOY=1` 也同样走已有库分支），通过隔离 `backup` profile 容器（`deploy/compose.production.yml:113-145`，挂载 `/etc/weiquan/backup.env`）执行前置备份。

排障并修复根因（例如 `app.env`、Nginx 站点配置、TLS 证书或镜像问题）后，确认已导出 `RELEASE_DIR`、`IMAGE_REF`、`IMAGE_SOURCE` 和 `PUBLIC_BASE_URL`：

- 若 `/etc/weiquan/backup.env` 已就位且无并发 `weiquan-backup.service` 运行，可直接重跑 `bash deploy/scripts/deploy.sh` 完成前置备份、迁移校验、重建启动、验收与状态落盘。
- 若希望先通过 `/run/lock/weiquan-backup.lock` 加锁执行一次独立隔离备份（或确认 `PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS` 默认 3600 秒内已有刚生成的有效 `last-success.json` 且期间无写入），可按如下步骤续跑：

```bash
test -n "$RELEASE_DIR" && test -n "$IMAGE_REF" && test -n "$PUBLIC_BASE_URL"
cd "$RELEASE_DIR"

# 1. 确认 PostgreSQL 运行且 public.alembic_version 已存在
docker compose -f deploy/compose.production.yml up -d --no-recreate postgres
docker compose -f deploy/compose.production.yml exec -T postgres sh -ceu \
    'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc \
    "SELECT CASE WHEN to_regclass('\''public.alembic_version'\'') IS NULL THEN '\''no'\'' ELSE '\''yes'\'' END"'

# 2. 使用隔离 backup profile 加锁完成一次独立备份并确认成功标记
/usr/bin/flock -n /run/lock/weiquan-backup.lock docker compose -f deploy/compose.production.yml \
    --profile backup run --rm --no-deps backup /app/deploy/backup/backup-postgres.sh
test -s /srv/weiquan/backup-staging/last-success.json

# 3. 复用有效备份标记完成续跑（校验失败则 fail-closed 终止）
SKIP_PRE_DEPLOY_BACKUP=1 bash deploy/scripts/deploy.sh
```

### 隔离数据库恢复

数据库恢复按 [加密备份与恢复](runbooks/backup-and-restore.md) 在隔离库执行。恢复环境须准备 `RESTORE_PGHOST`、`RESTORE_PGPORT`、`RESTORE_PGUSER`、`RESTORE_PGPASSWORD`、`RESTORE_PGDATABASE`、同值的 `RESTORE_CONFIRM_DATABASE`、`RESTORE_OUTPUT_DIR`、可读备份及删除清单的 OSS 凭据（`ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`OSS_ENDPOINT`、`OSS_BUCKET`），以及离线临时挂载且权限为 `0600` 的 `AGE_IDENTITY_FILE`。隔离环境须具备 PostgreSQL 16 的 `pg_restore` 与 `psql`、`age`、`sha256sum`、安装有 `oss2` 的 `python`（例如直接使用对应发布镜像容器）及充足的 `/dev/shm`。目标迁移版本 `EXPECTED_MIGRATION` 对本次升级后的备份填 `20261204_0017`，对升级前备份填第 5 节记录的原 revision（`deploy/backup/restore-postgres.sh:7` 默认仍为 `20261113_0012`）。

`deploy/backup/restore-postgres.sh:52-64` 现已原生支持 `backups/(daily|weekly)/weiquan-YYYYMMDDTHHMMSSZ.dump.age` 紧凑 UTC 时间戳：脚本会将其规范化为 `YYYY-MM-DDTHH:MM:SSZ` 并通过 GNU `date -u` 做往返校验，非法或不存在的日历时间会以 `restore_failed category=backup_timestamp_invalid` 拒绝；超出 24 小时 RPO 且未设置 `RESTORE_ALLOW_STALE=1` 时以 `restore_failed category=rpo_exceeded` 拒绝。仓库内 `deploy/backup/restore-postgres.sh` 与 `deploy/backup/replay-deletions.sh` 均已具 `100755` 可执行位（镜像内为 `0555`），可直接执行标准恢复脚本（演练超过 24 小时的历史备份时，额外导出 `RESTORE_ALLOW_STALE=1`）：

```bash
read -r -p '待恢复的 OSS 对象键：' BACKUP_OBJECT_KEY
export ALLOW_ISOLATED_RESTORE=1
# 本例恢复 0017 备份，恢复旧备份时改填该备份的实际 revision。
export EXPECTED_MIGRATION=20261204_0017
# 演练超过 24 小时的历史备份时，取消下一行注释：
# export RESTORE_ALLOW_STALE=1

deploy/backup/restore-postgres.sh --object-key "$BACKUP_OBJECT_KEY"
```

标准脚本会在 `/dev/shm` 临时目录中下载密文备份与 `.sha256` 并校验摘要（退出自动清理），使用 `age` 解密后向指定隔离库执行带 `--clean --if-exists --no-owner --no-privileges` 的 `pg_restore`，核验 `alembic_version` 与关键表（`users`、`consultation_sessions`、`quota_reservations`），调用 `replay-deletions.sh` 重放删除清单并清理到期会话，在确认耗时未超过 `RESTORE_RTO_SECONDS`（默认 `14400` 秒）后写入 `$RESTORE_OUTPUT_DIR/restore-ready` 并输出 `restore_succeeded elapsed_seconds=...`。检查 `restore-ready`、数据范围和支付对账结果，获得切换批准后才恢复公网写入。恢复或演练结束后立即销毁临时挂载的离线私钥文件 `$AGE_IDENTITY_FILE`，并保留受影响的生产卷用于排查。

#### 可选应急排障：分步手工核查

常规演练与灾难恢复请直接执行上方标准 `deploy/backup/restore-postgres.sh`；仅当需要针对失败分类（如 `checksum_invalid`、`decryption_failed`、`plaintext_dump_empty`、`pg_restore_failed`）逐段定位对象下载、摘要校验、解密或 dump 归档可读性问题时，才使用下方只读核查命令在 `/dev/shm` 内分步排查（不会修改数据库、不会写入 `restore-ready`，也不替代完整恢复与删除重放）：

```bash
read -r -p '待核查的 OSS 对象键：' BACKUP_OBJECT_KEY
export BACKUP_OBJECT_KEY

(
    set -Eeuo pipefail
    umask 077

    WORK_DIR=""
    cleanup() {
        if [[ -n "$WORK_DIR" && -d "$WORK_DIR" ]]; then
            rm -rf -- "$WORK_DIR"
        fi
    }
    trap cleanup EXIT

    [[ -f "$AGE_IDENTITY_FILE" ]]
    [[ "$BACKUP_OBJECT_KEY" == backups/daily/weiquan-*.dump.age || \
       "$BACKUP_OBJECT_KEY" == backups/weekly/weiquan-*.dump.age ]]

    WORK_DIR="$(mktemp -d /dev/shm/weiquan-restore-check.XXXXXX)"
    ENCRYPTED="${WORK_DIR}/$(basename -- "$BACKUP_OBJECT_KEY")"
    CHECKSUM="${ENCRYPTED}.sha256"
    PLAIN_DUMP="${WORK_DIR}/restore.dump"

    # 1. 拉取加密备份与 SHA-256 校验文件并校验摘要
    python deploy/backup/oss_objects.py get --key "$BACKUP_OBJECT_KEY" --destination "$ENCRYPTED"
    python deploy/backup/oss_objects.py get --key "${BACKUP_OBJECT_KEY}.sha256" --destination "$CHECKSUM"
    (
        cd -- "$WORK_DIR"
        sha256sum --check "$(basename -- "$CHECKSUM")"
    )

    # 2. 在 /dev/shm 内验证离线私钥解密与 pg_restore 目录可读
    age --decrypt --identity "$AGE_IDENTITY_FILE" --output "$PLAIN_DUMP" "$ENCRYPTED"
    test -s "$PLAIN_DUMP"
    pg_restore --list "$PLAIN_DUMP" >/dev/null
    printf 'manual_artifact_check_succeeded key=%s\n' "$BACKUP_OBJECT_KEY"
)
```

发布记录包含源码 SHA、镜像引用与 ID、迁移前后 revision、备份对象与校验状态、smoke 结果、法规条数、上线门控、定时任务与告警验证结果，以及仍待完成的真实模型或支付验收项。
