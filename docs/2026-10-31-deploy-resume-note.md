# 2026-10-31 续办备忘：20261030 增量部署夜间状态

用户已关机休息。部署在服务器上以 nohup 自主运行，不依赖本地电脑。本文供次日继续。

## 已完成（断点前确认过）

- 本地构建前验证全绿：pytest 318+121 通过；前端 npm ci、node --test 589 项、typecheck、build 全过。
- 源码快照已上传并解压：服务器 `/root/weiquan-agent-release-20261030-1.tar.gz`
  （sha256 `254adc0a66b7ff4d917a533edb789c044eb53a52760ba4d932e308845f437867`）→
  `/srv/weiquan/releases/20261030-1/`，关键文件已验证（prose_guards.py、useToolWorkbenchSave.ts、
  data/legal_library/2026-10-25/ 三件套均在）。
- env 已合并（备份：`/etc/weiquan/weiquan.env.bak-20261030-before-dual-model`）：新增/更新
  QWEN_MODEL=qwen3.8-max、QWEN_BASE_URL、QWEN_API_KEY（用户提供的密钥）、
  LLM_TIMEOUT_SECONDS=45、LLM_TOTAL_TIMEOUT_SECONDS=60、LLM_MAX_RETRIES=1；
  LLM_PROVIDER=deepseek 未动。密钥临时文件两侧均已删除。
- preflight_succeeded；deploy.sh 已以 PID 699188 nohup 启动，日志
  `/root/weiquan-deploy-20261030-1.log`。镜像 `weiquan-agent:2026.10.30-purpose-negotiation-1`。
- 最后一次公网探测（约断开时）：站点仍 200（旧版本在跑），但延迟 9-14 秒——构建期内存硬撑。
- 之后 SSH 持续超时（构建吃满 2G 内存），未能抓到最终结果。

## 明天第一步（按顺序判断）

1. `ssh -i ~/.ssh/weiquan-120.26.49.206-ed25519 root@120.26.49.206`（通常构建结束后几分钟内可连）。
2. 看 `tail -30 /root/weiquan-deploy-20261030-1.log`：
   - `deploy_succeeded image=weiquan-agent:2026.10.30-purpose-negotiation-1` → 继续发布验证
     （smoke、check_platform_providers、/api/tools/laws?limit=1 总数对 manifest、公网 /ready），
     然后按交接文档做生产验收（合成材料+专用账号，DeepSeek≤1元预算）。
   - `deploy_failed category=…` → 按 category 处理；smoke 失败会自动回滚到
     `weiquan-agent:2026.10.24-1`（即 10-25 上线的版本），线上应仍是旧版正常运行。
   - 日志停在构建中途/机器无响应 → 阿里云控制台重启实例（构建有 Docker 缓存，重跑 deploy
     约 5 分钟续上）；重启后先确认 weiquan-app/postgres 容器自启状态再重跑 deploy。
3. 若 overnight 站点异常：先 `rollback.sh` 回旧镜像 + smoke，再排查，不盲目重跑。

## 明日剩余工作

发布验证 → 生产验收 9 项（双模型/追问/协商/材料审阅/保存归属/AI文书/文书持久化/失败恢复/账号数据）
→ 按交接文档「zcode需回交给用户的结果」出报告（镜像ID、迁移版本、双模型目录、真实调用记录、
验收逐项、回滚点）。交接文档：`docs/2026-10-30-zcode-deployment-handoff.md`。
