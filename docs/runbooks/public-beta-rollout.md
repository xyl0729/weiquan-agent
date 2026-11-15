# 公开测试分阶段开放手册

本手册用于在 ECS 上逐步开放维权咨询站点。
生产应用只监听 `127.0.0.1:8001`，不得停止、复用或修改本机开发端口 `8000`。

## 配置开关

- `ROLLOUT_STAGE=internal|invited|public`：发布阶段，默认 `internal`。
- `INVITED_USER_LIMIT=10`：邀请阶段累计账号占位上限，默认 10，可设为 1 至 1001（含管理员）。扩量不删除上一批账号。
- `PUBLIC_LAUNCH_APPROVED=false|true`：公开阶段的人工批准门禁。
- `NEW_WORK_ENABLED=false|true`：新咨询、匿名咨询和附件上传总开关。
- `REGISTRATION_CAPACITY_LIMIT=100`：本地内存认证库容量，默认 100，可设为 1 至 1001。生产 PostgreSQL 使用 `registration_capacity` 表中 `id=1` 的容量；只改此环境变量不会修改生产库。
- `CAPTCHA_ENABLED=false|true`：注册和首次匿名试用验证码开关，默认关闭，且不与
  发布阶段绑定。

`internal` 和 `invited` 都关闭网页公开注册。`invited` 账号只能通过服务器上的
`scripts/invite_user.py` 创建，且管理员、已停用账号和未过期待验证账号均占用观察期
名额。`public` 只在 production 配置同时设置 `PUBLIC_LAUNCH_APPROVED=true` 时通过
启动校验。当前内部、邀请和公开阶段均保持 `CAPTCHA_ENABLED=false`；以后只有用户
主动决定启用时才配置 CAPTCHA 场景。

## 公网前置门槛

进入任何公网观察前，逐项记录操作者、时间和结果：

1. `072988.xyz` 的网站 ICP 备案已通过，DNS 指向当前 ECS。
2. `weiquan.072988.xyz` 的 HTTPS、证书续期和独立 Nginx 日志均验证通过。
3. PostgreSQL 无宿主机公网端口，应用只绑定 `127.0.0.1:8001`。
4. DirectMail 发信域和私有 OSS 权限验证通过；仅在
   `CAPTCHA_ENABLED=true` 时要求 CAPTCHA 场景验证通过。
5. 加密备份、隔离恢复、删除清单重放和 30 天清理演练通过；RPO 不超过 24 小时，
   基础服务 RTO 不超过 4 小时。
6. 全量测试、法条引用、召回、依赖审计、Docker 构建、迁移、故障矩阵、资源测试
   和浏览器验收全部通过。
7. 两个并发咨询加一个 OCR 时无 OOM、持续 swap 或反复重启。

任一项没有证据时，保持 `ROLLOUT_STAGE=internal`。

## 阶段一：内部验证

设置：

```text
ROLLOUT_STAGE=internal
PUBLIC_LAUNCH_APPROVED=false
NEW_WORK_ENABLED=true
CAPTCHA_ENABLED=false
```

先用 `scripts/create_admin.py` 创建管理员，再通过受控服务器命令创建内部账号。验证
登录、邮箱验证、日/月配额、附件确认、历史删除、账号停用、监控、备份和恢复。网页
注册返回 `public_registration_closed` 属于预期行为。

## 阶段二：10 人观察

设置：

```text
ROLLOUT_STAGE=invited
INVITED_USER_LIMIT=10
PUBLIC_LAUNCH_APPROVED=false
NEW_WORK_ENABLED=true
CAPTCHA_ENABLED=false
```

使用以下命令逐个邀请，命令不会绕过数据库全局容量上限：

```bash
python scripts/invite_user.py user@example.com --privacy-consent-recorded
```

连续观察至少 7 天。每天核对跨用户访问事件、配额超发、容器重启、OOM、swap、磁盘、
PostgreSQL、备份、邮件、OCR、DeepSeek 结果和公网 HTTPS；验证码仅在启用时检查。
要求磁盘持续低于 80%，且无跨用户事件、配额超发、备份失败或持续资源恶化。

## 阶段三：最小真实冒烟

只有用户再次明确批准后才执行一次真实 DeepSeek 咨询。先保留观察期配置，核对实际
Provider、模型、request ID、usage、成功配额和脱敏日志。不得把 API Key、正文、
模型输出、附件文字、邮箱或 token 写入记录。冒烟失败时不重复消耗调用，按事件手册
处理并保持公开注册关闭。

## 阶段四：公开注册

只有前述门槛持续满足时才同时设置：

```text
ROLLOUT_STAGE=public
PUBLIC_LAUNCH_APPROVED=true
NEW_WORK_ENABLED=true
CAPTCHA_ENABLED=false
```

按 `deployment-and-rollback.md` 完成备份、迁移、固定镜像部署和只读冒烟。达到数据库
设置的有效占位上限后会拒绝新账号；登录用户仍可继续使用。累计千人试用可一直采用邀请阶段，无须开放公开注册。

## 累计 1000 名用户分批试用

2026-11-13 用户确认的目标是累计试用人数，不是同时在线或并发请求数。建议按 10、50、100、300、1000 名试用用户逐批开放；一个管理员另占一个名额，对应邀请上限 11、51、101、301、1001。每批扩大前检查实际错误正文、正常内容误拒、遗漏诉求、账号隔离、配额、响应时间和恢复证据；不能把模拟账号或模型评分算成真实用户或律师验收。

生产仍取数据库容量与邀请容量中的较小值。备份及发布审批完成后，由管理员通过受控数据库连接检查当前值与占位数，按本批目标更新同一行并核对结果。例如最终批次的可审查操作为：

```sql
BEGIN;
SELECT capacity_limit FROM registration_capacity WHERE id = 1 FOR UPDATE;
UPDATE registration_capacity SET capacity_limit = 1001, updated_at = CURRENT_TIMESTAMP WHERE id = 1;
SELECT capacity_limit FROM registration_capacity WHERE id = 1;
COMMIT;
```

这不是已执行记录。数据库无需修改表结构，不清空用户、未过期验证或历史数据。随后设置 `ROLLOUT_STAGE=invited`、`INVITED_USER_LIMIT=1001`、`PUBLIC_LAUNCH_APPROVED=false` 并按既有发布流程重启应用；更早批次将 1001 换成对应累计上限。默认值及现有生产数据本轮均未自动扩大。停止新增邀请时保留现有用户数据；容量限制不代表服务器已具备相应并发能力。

## 暂停和退回

发现所有权风险、配额超发、持续 OOM、数据库不稳定、恢复失败或磁盘风险时，先设置
`NEW_WORK_ENABLED=false` 并重新部署。该开关只停止新咨询、匿名咨询和附件上传；
登录、退出、历史读取、咨询删除、附件读取/确认/删除仍保持可用。

需要停止扩量时，将 `ROLLOUT_STAGE` 退回 `invited` 或 `internal`，并保持
`PUBLIC_LAUNCH_APPROVED=false`。镜像或迁移故障按 `deployment-and-rollback.md`
回滚；数据恢复按 `backup-and-restore.md` 执行。
# 注册账号 token 配额（2026-11-13）

`REGISTERED_DAILY_TOKEN_QUOTA=100000`：每账号北京时间每天零点重置。注册账号不再受每日10次/每月50次咨询成功次数限制；平台提取、生成、审核、修稿、重生成和HTTP重试共用当日token额度。按供应商输入+输出/total计量，推理已计入completion时不重复累计；不是只计算用户看到的字数。

每次请求先预留UTF-8输入估算、协议余量和明确输出上限，再以实际用量结算。预留是估算，不能保证供应商分词/特殊计费永不超额；超额仍记录实际用量、余量显示0并拒绝后续调用。超时或缺少usage的请求保留“预留/待结算”，不自动退款或冒充实际消耗；当日可能因此减少可用额度，次日新桶恢复。结果被审核拦截仍有模型消耗；查看、保存、复制、导出不收费。

游客次数、自带密钥及既有防刷/工具每日尝试限制保持原策略；本地完整测试身份不限制账号额度，本地内存配额重启不持久，正式环境依赖PostgreSQL。旧`REGISTERED_DAILY_QUOTA`/`REGISTERED_MONTHLY_QUOTA`不再生效；不要将旧次数换算成token。生产更新前先备份并执行迁移`20261113_0012`，旧记录保留，不自动删除；已生成token记录的回滚需要明确迁移方案。本轮未对用户数据库执行此迁移。

