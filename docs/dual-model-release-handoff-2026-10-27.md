# DeepSeek 与千问双模型发布交接

用户要求：部署后的普通用户可以在现有模型菜单中选择 DeepSeek 或千问，不必自行提供 API Key。默认项继续由 `LLM_PROVIDER` 决定；启用第二个模型不改变默认项。

## 当前状态

本轮只读访问线上 `/api/providers`，返回 DeepSeek 可用且默认；千问 `qwen3.8-27b` 存在但不可用，公开原因为服务端尚未配置 Qwen。没有读取服务器环境文件，也没有部署或调用线上模型。

生产目录、请求级切换以及咨询／材料／文书 API 原本已经支持两项。主要缺口是发布脚本没有强制第二项就绪，不能把前端 `available` 写死为 true 代替配置。

## 已改的发布行为

`deploy/scripts/deploy.sh` 现在执行：

1. 准备目标镜像后，在启动／修改数据库之前运行 `check_platform_providers.py --require deepseek --require qwen`。缺少任一服务端配置则停止，错误分类为 `platform_providers_unconfigured`。
2. 保留 PostgreSQL 的 `--no-recreate`、备份及迁移保护；只对 app 使用 `--no-deps --force-recreate`，确保新的 env_file 内容被应用进程加载。
3. 应用启动和只读健康冒烟后，在运行中的 app 容器再次检查双模型配置。失败走原有回滚路径，不把新镜像记作发布成功。
4. `rollback.sh` 与通用 `smoke.sh` 没有新增双模型要求，避免回滚到旧版单供应商时救援流程被新功能门禁阻断。

## Zcode 部署步骤

在服务器受保护的 `/etc/weiquan/weiquan.env` 合并并保留以下两组配置。真实密钥通过现有私密通道交付，不能放入 Git、前端、文档或公开日志；不要用本地单模型配置覆盖整个服务器环境文件。

```dotenv
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=<保留原服务端密钥>
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_BASE_URL=https://api.deepseek.com
QWEN_API_KEY=<通过私密通道注入千问密钥>
QWEN_MODEL=qwen3.8-27b
QWEN_BASE_URL=https://maas.qianwenaiapi.com/compatible-mode/v1
```

以上端点／型号沿用现有项目配置。若希望默认千问，设置 `LLM_PROVIDER=qwen`，两组密钥仍均须保留。此前受保护的千问交付片段及注意事项见 `machine-library-and-qwen-handoff-2026-10-25.md` 和 `qwen-deployment-readiness-2026-10-25.md`。

使用包含本文件的最新提交构建前端和不可变应用镜像，按现有 `deploy.sh` 发布；不要只 `docker restart`。本轮不新增数据库迁移。所有生产备份、变更窗口和旧版回滚步骤沿用现有运行手册。

发布后检查：

```bash
docker compose -f deploy/compose.production.yml exec -T app \
  python scripts/check_platform_providers.py --require deepseek --require qwen
curl --fail --silent --show-error https://weiquan.072988.xyz/api/providers
```

验收条件：仅展示实际配置的状态；`deepseek` 和 `qwen` 均为 `available=true`，两者恰好一个 `is_default=true`。打开模型菜单可选两者，平台选择不要求用户输入密钥。分别选择后做一条合成咨询并核对响应的 `usage.provider`；文书／材料也沿用选择。失败要显示真实失败，不能悄悄换模型。

离线门禁的 `network_checked=false` 只表示配置正确，不证明密钥未过期、端点权限或余额。实际调用在发布后按已授权预算进行：DeepSeek 真实测试仍遵守总额不超过人民币 1 元的要求；本轮未调用任何真实模型。

## 验证

- 真实 Bash + 临时 Docker 命令桩执行发布脚本：缺第二模型时在数据库变更前阻断、成功时前后均检查两项并重建 app、运行态失败走原回滚。
- 生产配置下公开 API 同时返回两项可用，DeepSeek 默认和千问默认各有一条回归，响应不包含合成密钥。
- 发布／配置／供应商选择相关回归 **137 通过，0 跳过**；只读审查通过。没有真实 Docker 部署或线上模型调用。
- 恢复点 `checkpoint/before-dual-provider-release-20261027` 指向 `cce33c5`；它是代码恢复点，不代替服务器数据备份。
