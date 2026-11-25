# 生产部署与回滚

本文适用于 `weiquan.072988.xyz` 的单机生产部署。应用（Vue 3 v2 前端 + FastAPI 后端）只映射
`127.0.0.1:8001`，宿主机 Nginx 负责 HTTPS；PostgreSQL 与备份作业容器不发布宿主机端口。
现有本地开发服务使用的 `8000` 端口不属于本流程，任何部署或回滚命令都不得
停止、占用或复用它。

## 上线前置条件

在服务器发布前，必须确认：

- 网站 ICP 备案已经通过，`weiquan.072988.xyz` 的 DNS 已指向服务器。
- `weiquan.072988.xyz` 已取得有效 HTTPS 证书。
- 已参照 `.env.production.example` 在服务器创建 3 个最小权限环境文件，权限均为 `0600`，不进入仓库：
  - `/etc/weiquan/postgres.env`：仅挂载给 `weiquan-postgres`，只含 `POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD`（严禁放入 LLM API Key、会话密钥或 OSS 凭据）。
  - `/etc/weiquan/app.env`：仅挂载给 `weiquan-app`，含生产 `Settings`、`DATABASE_URL`、DeepSeek 与千问（Qwen）平台密钥、DirectMail 及仅允许写入删除清单的最小权限 OSS 凭据（严禁授予备份删除权限，也不含 `POSTGRES_*`/`PGPASSWORD`）。
  - `/etc/weiquan/backup.env`：仅挂载给隔离的 `weiquan-backup`（`--profile backup`）一次性容器，含 `PGHOST=postgres`、`PGPORT=5432`、`PGDATABASE`、`PGUSER`、`PGPASSWORD`、`AGE_BACKUP_RECIPIENT` 与专用备份/清理 RAM OSS 凭据。
- DirectMail、私有 OSS、DeepSeek + 千问（Qwen）双平台模型（共 5 个平台模型：`deepseek`、`qwen`、`qwen_flash`、`qwen_glm`、`qwen_kimi`）及 `age` 备份接收者配置已完成。
- 当前发布显式设置 `CAPTCHA_ENABLED=false`。只有以后主动改为 `true` 时，才需要
  配置并验证 CAPTCHA 场景 ID 和前缀。
- `data/seed_statutes.yaml`（121 条核心法条）、召回基准与 `data/legal_library/2026-10-25`（5,563 条扩充法库）已随代码检出；CI 与镜像构建中的法条引用、召回门禁及 `build_machine_statutes.py --verify` 均已通过。生成的 `data/statutes.db` 与 `data/law-library.db` 只存在于镜像内且保持只读（`0444`）。
- 同一份源码经过 CI，记录提交 SHA 或交付 ZIP 的 SHA256、CI 运行链接和部署镜像摘要。
  发布完成后用 `docker inspect --format '{{.Image}}' weiquan-app` 核对实际运行的镜像。
- 已完成隔离恢复演练。生产模型冒烟使用已授权的测试预算。

不要在终端输出、提交或复制上述环境文件内容。验证码保持关闭时，不要求 `CAPTCHA_SCENE_ID` 或 `CAPTCHA_PREFIX`。

`PLATFORM_DAILY_TOKEN_QUOTA` 默认一百万，由注册和试用用户共用，北京时间零点重置，
覆盖平台模型的生成、审核、修稿和重试。自有 API 使用各自的密钥和账单。
如需应用侧费用估算上限，按所有已启用模型的最高输入或输出单价设置
`PLATFORM_MAX_USD_PER_MILLION_TOKENS`，以美元计。服务用 `DAILY_SPEND_LIMIT_USD`
折算共享 token 上限并取更小值。模型超时或未报告用量时保留预留金额对应的 token。
供应商账单硬上限仍由供应商侧设置。

## 首次准备

安装 Docker Engine、Compose 插件、Nginx 和 Certbot。然后由管理员创建目录与 3 个 `0600` 环境文件：

```bash
sudo install -d -o root -g root -m 0750 /etc/weiquan
sudo install -d -o 10001 -g 10001 -m 0700 \
  /srv/weiquan/attachments \
  /srv/weiquan/backup-staging \
  /srv/weiquan/logs
sudo install -d -o root -g root -m 0750 \
  /srv/weiquan/release-state
```

按 `.env.production.example` 分别填写 `/etc/weiquan/postgres.env`、`/etc/weiquan/app.env` 与 `/etc/weiquan/backup.env` 并确保 `chmod 0600` 与 LF 换行符。

systemd 单元使用稳定路径 `/srv/weiquan/current`。从待发布代码的仓库根目录创建
或更新该链接，并安装宿主机配置：

```bash
sudo ln -sfn "$(pwd)" /srv/weiquan/current
sudo install -m 0644 deploy/systemd/*.service deploy/systemd/*.timer \
  /etc/systemd/system/
sudo install -m 0644 deploy/logrotate/weiquan /etc/logrotate.d/weiquan
sudo systemctl daemon-reload
sudo logrotate --debug /etc/logrotate.d/weiquan
```

Nginx 配置直接引用正式证书路径，因此首次签发证书前不要启用它。先用
Certbot 的临时 HTTP/ACME 配置完成证书签发，再安装并启用正式配置：

```bash
sudo install -m 0644 deploy/nginx/weiquan.072988.xyz.conf \
  /etc/nginx/sites-available/
sudo ln -sfn /etc/nginx/sites-available/weiquan.072988.xyz.conf \
  /etc/nginx/sites-enabled/weiquan.072988.xyz.conf
sudo nginx -t
sudo systemctl reload nginx
```

公网请求 `/internal/` 必须返回 404；运维指标只允许从服务器回环地址读取。第一次
成功发布后先通过隔离 `weiquan-backup` profile 手工执行并确认一份加密备份，再启用定时任务，避免尚无备份时产生误报：

```bash
sudo systemctl start weiquan-backup.service
sudo systemctl status weiquan-backup.service
sudo systemctl enable --now \
  weiquan-monitor.timer weiquan-backup.timer weiquan-cleanup.timer
```

## 预检与发布

`IMAGE_REF` 必须是固定版本标签或镜像摘要，禁止使用 `latest`。`IMAGE_SOURCE`
只允许设为 `pull` 或 `build`，默认值是 `pull`：

- `pull` 拉取已经发布到镜像仓库的固定镜像。
- `build` 从服务器当前检出的代码构建并赋予 `IMAGE_REF` 标签，不需要购买私有
  镜像仓库，但会占用服务器的构建时间、内存和网络。

使用镜像仓库时，从仓库根目录执行：

```bash
export IMAGE_SOURCE='pull'
export IMAGE_REF='registry.example/weiquan-agent:2026.08.10-1'
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/preflight.sh
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/deploy.sh
```

不使用镜像仓库时，改用本地固定标签：

```bash
export IMAGE_SOURCE='build'
export IMAGE_REF='weiquan-agent:2026.08.11-1'
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/preflight.sh
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE \
  /usr/bin/bash deploy/scripts/deploy.sh
```

首次空数据库部署还需要显式确认：

```bash
export ALLOW_INITIAL_DEPLOY=1
sudo --preserve-env=IMAGE_REF,IMAGE_SOURCE,ALLOW_INITIAL_DEPLOY \
  /usr/bin/bash deploy/scripts/deploy.sh
unset ALLOW_INITIAL_DEPLOY
```

`preflight.sh` 检查 Docker Compose、受控环境文件、法条种子、可写私有目录、
Nginx 配置和 `127.0.0.1:8001` 边界。`deploy.sh` 的固定顺序是：

1. 运行预检，并按 `IMAGE_SOURCE` 拉取或构建固定镜像（镜像构建阶段自动编译 Vue 3 v2 前端并构建 121 核心 + 5,563 扩充只读法库）。
2. 在数据库操作前检查 DeepSeek 和千问均已配置，再在镜像内运行法条引用和召回门禁，确认只读法条库已经生成。双模型配置及验收见 `docs/dual-model-release-handoff-2026-10-27.md`。
3. 以 `--no-recreate` 启动或复用 PostgreSQL，禁止应用发布替换已有数据库容器，
   并在 120 秒内等待真实查询成功；超时会停止发布。
4. 已有数据库先运行加密的 `backup-postgres.sh`（日常定时备份通过 `weiquan-backup.service` 使用 `--profile backup` 独立容器与 `/etc/weiquan/backup.env` 执行）；任何失败都会停止发布。
5. 运行 `alembic upgrade head`。
6. 以 `--no-deps --force-recreate` 只更新应用容器，重新加载服务端模型环境配置，不重建 PostgreSQL。
7. 运行只读 `smoke.sh`，检查 `/live`、`/ready` 和 `/internal/metrics`，再在运行中的 app 容器复查 DeepSeek 和千问配置。失败沿原路径回滚；回滚本身不强制旧版本具备新双模型配置。
8. 冒烟成功后才写入 `current-image` 和 `previous-image` 状态。

PostgreSQL 配置变更不属于普通应用发布。需要变更数据库容器配置时，必须另开维护
窗口，在完成备份并明确批准停机后执行，不能移除上述 `--no-recreate` 保护。

自动冒烟不调用 `/api/consult`，也不会调用真实 DeepSeek、千问、DirectMail、CAPTCHA
或 OSS 业务接口。发布后运行：

```bash
docker compose -f deploy/compose.production.yml ps
sudo /usr/bin/bash deploy/scripts/smoke.sh
sudo /usr/bin/bash deploy/monitoring/check-services.sh
```

## 应用回滚

健康检查失败时，使用：

```bash
sudo /usr/bin/bash deploy/scripts/rollback.sh
```

`rollback.sh` 只把应用切回 `previous-image` 并重新执行 `smoke.sh`。它不会执行
`alembic downgrade`，也不会自动运行 `restore-postgres.sh`。因此每次迁移必须保持
向前兼容上一应用版本。数据库损坏或迁移不可向前修复时，先关闭新咨询，再严格按
`backup-and-restore.md` 在隔离环境验证备份；恢复数据库需要独立人工批准。

## 故障停止条件

以下任一情况都必须停止发布或扩量：备份失败、迁移失败、`/ready` 非 200、
PostgreSQL 重启、持续 swap/OOM、磁盘达到 80%、出现跨用户访问、配额超发、
Nginx 5xx 持续升高。保留无内容的时间、镜像版本、请求 ID 和
错误类别，禁止记录密码、令牌、用户正文、OCR 文本或文件名。
