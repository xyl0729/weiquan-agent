# Qwen 平台模型部署准备（2026-10-25）

## 当前判断与边界

本轮主代理只读检查公开 `https://weiquan.072988.xyz/api/providers`：DeepSeek
`available=true`、`is_default=true`；Qwen 已在目录中，模型为 `qwen3.8-27b`，
但 `available=false`，原因为服务端尚未配置。该响应证明线上目录已经认识 Qwen，
不证明服务器 env 文件内容，也不证明任一真实模型可调用。

代码核查：`app/providers/catalog.py` 在生产模式同时公开 DeepSeek 和 Qwen；
Qwen 是否可选由经过空值规范化后的 `Settings.qwen_api_key` 是否存在决定。
resolver/factory 与平台请求已支持 Qwen，不需要把目录的 `available` 硬改为 true。
结合公开响应，优先排查运行中的后端进程是否收到 `QWEN_API_KEY`。
本项配置排查未读取真实 `.env` 或服务器配置；本机受保护凭据的复用另见
`machine-library-and-qwen-handoff-2026-10-25.md`。没有连接服务器、部署或真实模型调用。

## 本地交付

- `.env.example` 补齐 Qwen 环境变量；DeepSeek 模型名对齐现有 Settings 的
  `deepseek-flash`。示例保持 `LLM_PROVIDER=fake`，复制示例不等于生产配置。
- `scripts/check_platform_providers.py` 离线检查进程环境，明确使用
  `Settings(_env_file=None)`，不会自动读取工作目录或仓库 `.env`。
  它保留生产完整配置校验，使用现有 ProviderCatalog，既不构造供应商实例，也不发网络请求。
- 报告仅输出目录字段、端点 origin 和配置状态，不输出密钥、数据库 DSN、
  完整 Settings 或原始校验异常。`ready=true` 只表示配置门槛通过，
  `network_checked=false` 表示未验证密钥有效性、模型权限、计费或端到端咨询。
- 退出码：`0` 所需供应商及默认项均已配置；`1` 所需项未配置；
  `2` Settings 无效。`--require` 可重复，默认供应商始终检查。

## 交给 Zcode 的服务端步骤（本轮未执行）

1. 经用户确认发布后，在服务器受保护的 `/etc/weiquan/weiquan.env` 注入：

   ```dotenv
   QWEN_API_KEY=<通过安全通道交付的服务端密钥>
   QWEN_MODEL=qwen3.8-27b
   QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1
   ```

   保留已有 `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`。
   想保持 DeepSeek 默认时保留 `LLM_PROVIDER=deepseek`；仅在明确需要改变默认项时
   设置 `LLM_PROVIDER=qwen`。启用 Qwen 作为可选项不需要改变默认项。
   Qwen key 必须进入后端进程，不能写入前端、Git、文档、日志或咨询请求。

2. 使用批准的不可变 `IMAGE_REF` 和匹配 release 中的
   `deploy/compose.production.yml`。该 compose 的 app 服务已经通过 `env_file`
   加载上述文件，没有 Qwen environment 覆盖。确保待验镜像包含新检查脚本，
   再在服务端执行离线预检（命令不打印 env 文件）：

   ```bash
   docker compose -f deploy/compose.production.yml run --rm --no-deps app \
     python scripts/check_platform_providers.py --require deepseek --require qwen
   ```

   这是临时 app 容器配置检查；不会调用模型、启动应用、迁移数据库或变更现有容器。
   它检查完整生产配置，法条文件和私有路径也必须满足正常生产要求。
   若报告 `invalid_settings`，对照 `app/config.py` 的生产要求检查受保护的环境，
   不要把包含密钥的配置转贴到聊天或日志。不能用 `model_construct` 绕过校验。

3. env_file 的修改不会自动注入已有容器。发布人员应按批准流程重建 app 容器；
   单纯 `docker restart` / `docker compose restart app` 会沿用旧环境。
   不要仅为启用 Qwen 重建 PostgreSQL。重建后对运行进程检查：

   ```bash
   docker compose -f deploy/compose.production.yml exec -T app \
     python scripts/check_platform_providers.py --require deepseek --require qwen
   curl --fail --silent --show-error https://weiquan.072988.xyz/api/providers
   ```

   `/api/providers` 应同时含 `deepseek` 与 `qwen`，均为 `available=true`，
   且仅一项 `is_default=true`，与预期默认设置一致。菜单应显示 Qwen 可选。
   配置中存在 key 不代表 key 或模型端点已获供应商授权。

4. 实际 Qwen 咨询、SSE、额度扣减及生产 UI 需发布后使用获准的测试账号、
   隐私同意和预算验证。明确选择 `provider_id=qwen`，核对返回
   `usage.provider=qwen`；失败应报错，不应静默回退 DeepSeek。
   本轮未执行真实调用，不能据离线预检宣称这一步通过。

## 本轮验证

新增检查器测试先失败（脚本尚不存在），实现后与
`tests/test_platform_qwen.py`、`tests/test_public_provider_policy.py` 共 22 项通过。
覆盖生产双模型与 Qwen 默认、缺 Qwen key、进程 env 与 dotenv 隔离、
错误输出不泄漏 URL 凭据/密钥，以及完整生产配置门槛。
测试使用合成密钥及 MockTransport/本地 fake，不代表真实供应商验收。
唯一警告来自现有 Starlette TestClient 对 httpx 的弃用提示。
日志：主工作区 `.tmp/qwen-deploy-red.log` 与 `.tmp/qwen-deploy-green.log`。
