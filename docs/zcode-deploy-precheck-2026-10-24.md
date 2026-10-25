# Zcode 部署前核查备忘（2026-10-24，未执行部署）

状态：用户要求暂停，次日继续。今天仅做只读核查，服务器无任何变更，线上服务正常。

## 任务入口

按 `docs/zcode-statute-collection-handoff-2026-10-24.md` 阶段 A 执行：先部署当前已验收版本
（代码基线 `68ee374`，HEAD `468f68c` 为纯文档提交，工作区干净），再做法规采集（阶段 B）。

## 服务器现状（已核实，root via ~/.ssh/weiquan-120.26.49.206-ed25519）

- SSH：`ssh -i ~/.ssh/weiquan-120.26.49.206-ed25519 root@120.26.49.206`，连通正常。
- 运行中：`weiquan-app`（镜像 `weiquan-agent:2026.08.28-1`，healthy，8 周）+
  `weiquan-postgres`（postgres:16.4-alpine，healthy）。`/live`、`/ready` 均 200。
- Compose 项目名 `weiquan`（compose.production.yml `name: weiquan`），数据卷为命名卷
  `weiquan-postgres-data`，与发布目录名无关，换新 release 目录不会误连空库。
- 发布布局：`/srv/weiquan/releases/<tag>` + `/srv/weiquan/current` 软链（现指 20260828-1）；
  历次发布都是在 release 目录里用 `IMAGE_SOURCE=build` 跑 deploy.sh，该流程在此机器验证过。
- 数据库迁移版本 `20260810_0006`，目标 `20261024_0010`（差 0007/0008/0009/0010 四步；
  deploy.sh 会先自动备份再升级）。
- `/etc/weiquan/weiquan.env` 存在（root 0600），变量名齐全（DEPLOYMENT_MODE、LLM_PROVIDER、
  KEY_MODE、DEEPSEEK_*、OSS/ALIYUN、DIRECTMAIL、AGE_BACKUP_RECIPIENT、
  DELETION_MANIFEST_RECIPIENT、PRIVACY_POLICY_VERSION、配额等）。**未读取值，明日也只按名核对。**
- 资源：磁盘 40G 用 45%；内存 1.6G + 2G swap。主要风险是 Docker 构建里 npm ci + Vue 构建吃内存，
  若 OOM 再处理（此前 8 月两次构建成功，可参考）。
- Nginx：`weiquan.072988.xyz.conf` 已启用（公网 HTTPS 复验放在部署后）。

## 注意点

- **不要删除旧 release 目录**：运行中的 postgres 容器仍 bind 挂载
  `/srv/weiquan/releases/20260811-5/deploy/postgres/postgresql.conf`（--no-recreate 一直未重建它）。
- deploy.sh 用 `--no-recreate` 保护 postgres，不会把 16.4 重建为 16.15，符合手册预期。
- 新版本入口 `app.vue_main:app`（compose 已固定），不能用旧 `app.main:app`。
- 明日部署前唯一待核对项：`app/config.py` 生产必填字段与 env 变量名清单比对
  （如 CUSTOM_LLM_ENABLED 等是否可选），只看变量名不读值。

## 明日执行顺序

1. 核对 config.py 必填项 vs `/etc/weiquan/weiquan.env` 变量名（缺则向用户确认补什么，不猜值）。
2. `git archive HEAD` 打包（工作区干净，无需手工白名单）→ scp → 解压到
   `/srv/weiquan/releases/20261024-1`。
3. 在该目录：`IMAGE_SOURCE=build IMAGE_REF=weiquan-agent:20261024-1`
   preflight.sh → `ALLOW_INITIAL_DEPLOY=0` deploy.sh（已有库，会先备份再迁移）。
4. 验收：/live /ready、Vue 前端静态资源、登录/历史/上传/文书/法规工具、Nginx 公网、
   备份产物与回退路径（previous-image=weiquan-agent:2026.08.28-1）。
5. 交付部署与回退报告；随后才进入阶段 B 法规采集。
