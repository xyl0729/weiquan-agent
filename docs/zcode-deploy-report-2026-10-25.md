# 部署报告：v2 版本上线（2026-10-25）

按 [阶段A交接](zcode-statute-collection-handoff-2026-10-24.md) 与 [部署前核查](zcode-deploy-precheck-2026-10-24.md) 执行。代码基线 `68ee374`（HEAD `468f68c` 纯文档提交），源码包 SHA256
`176055ea661c73a3644dbb86c703ecb3a9d24f0db80810aa7c4846e021eb5ef0`（git archive HEAD，上传前后校验一致）。

## 结果

**部署成功。** `https://weiquan.072988.xyz` 现运行 `weiquan-agent:20261024-1`（Vue v2 前端 +
`app.vue_main:app` 入口），旧数据完整保留，回退路径已记录。

## 执行记录

| 步骤 | 结果 |
|---|---|
| preflight | 通过（Docker/Compose/Nginx/env/目录/compose config 均正常） |
| 镜像构建 | 成功；npm+Vue 构建约 10 分钟，Debian apt 下载因官方源慢约 25 分钟，pip 走 Dockerfile 默认阿里云 PyPI 镜像 |
| 镜像内法条检查 | verify_refs / check_recall 通过 |
| 迁移前备份 | `backup_succeeded`，对象 `backups/daily/weiquan-20261025T014034Z.dump.age`（已上传 OSS，加密） |
| 数据库迁移 | `20260810_0006 → 0007 → 0008 → 0009 → 20261024_0010` 全部成功 |
| 应用切换 | weiquan-app 更新为新镜像，healthy；postgres 容器按 `--no-recreate` 未动（仍 16.4-alpine） |
| smoke | `/live` `/ready` `/internal/metrics` 全 200 |

## 验收结果（实际执行）

- 容器：weiquan-app healthy（compose command 确认为 `app.vue_main:app`，端口仅 127.0.0.1:8001）。
- 前端：`/` 返回 Vue v2 入口（title「维权咨询助手」，UTF-8 正常）；`/static/assets/index-*.js`、
  CSS、favicon 全 200；新功能（法规/材料/文书）分包存在于懒加载 chunk。
- 公网 HTTPS：证书有效，HSTS/CSP 头正常，`/internal/metrics` 公网 404（边界保持）。
- API 公网链路：`/api/auth/captcha-config` 200、`/api/auth/me` 应用层 401 JSON（非 502）。
- 数据完好（仅计数）：users 3、consultation_sessions 1、consultation_turns 3；新表
  `case_action_progress`、`case_letter_drafts` 已建。
- 配置变更（唯一一处）：`/etc/weiquan/weiquan.env` 的 `PRIVACY_POLICY_VERSION`
  `2026-08-10 → 2026-10-23`（新政策正文生效日期一致，触发老用户重新同意）。原文件已备份为
  `weiquan.env.bak-20261025-before-v2-deploy`（0600）。
- 发布状态：`current-image=weiquan-agent:20261024-1`，`previous-image=weiquan-agent:2026.08.28-1`；
  `/srv/weiquan/current` 软链已对齐到 `/srv/weiquan/releases/20261024-1`。

## 回退方案

应用级：`bash deploy/scripts/rollback.sh`（按 previous-image 切回 2026.08.28-1 并 smoke）。
注意：迁移已到 0010，0007-0010 均为新增表/列的向前兼容迁移，旧应用可运行（交接基线即此兼容前提）；
如需回数据库须走隔离恢复流程并人工批准，不做 downgrade。迁移前加密备份在 OSS
`backups/daily/weiquan-20261025T014034Z.dump.age`。

## 未验证范围（如实声明）

- 真实模型调用（DeepSeek/Qwen）、邮件发送、注册/登录完整流程、附件上传、文书保存、SSE 咨询等
  业务深度流程：未执行（需测试账号/预算授权，未冒称通过）。smoke 与静态/API 链路为本次实际验证范围。
- 备份恢复演练：未执行（沿用手册要求，需隔离环境另行安排）。
- PostgreSQL 仍为 16.4-alpine（未重建容器）；升级到 16.15 需按手册另开维护窗口。
- Qwen 长稳测试此前即暂缓，本次未涉及。

## 服务器变更清单

1. 新增 `/srv/weiquan/releases/20261024-1/`（源码，root 0755）。
2. 新增镜像 `weiquan-agent:20261024-1`；旧镜像 `weiquan-agent:2026.08.28-1` 保留（回退用）。
3. `/etc/weiquan/weiquan.env` 仅改 PRIVACY_POLICY_VERSION 一行；新增备份文件。
4. `/srv/weiquan/current` 软链改指新 release。
5. `/root/weiquan-agent-release-20261024-1.tar.gz`、`/root/weiquan-deploy-20261024-1.log`（部署留档）。
6. 数据库 schema 0006→0010（增量迁移，无数据删除）。
