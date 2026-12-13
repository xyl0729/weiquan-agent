# 给Zcode：扩展法规查询与Qwen增量部署

## 本轮要求与交付边界

用户已于2026-10-25明确取消新增法规的逐条人工核验前置条件，要求机器核验修复后启用。此前`statute-ingestion-acceptance-2026-10-25.md`关于“必须等待新增逐条人工签核”的实施约束已由该新指令取代；其原包校验问题仍作为审计证据保留。本轮不伪造人工记录，所有新条文标明machine_verified。

只改本地项目与交付产物，服务器由Zcode后续部署。原三批原文、seed、旧召回集及playbooks保持不变。前端源码和布局未修改。

## 为何分开法规查询与咨询检索

将原始候选直接合并后，一次仅用于离线诊断、未启用的6031条实验库，使原92题Recall@5从0.989降到0.837（77/92完全命中）。原样塞入同一咨询索引会影响已有维权问题的定位，因此本次明确分库：

- `STATUTES_DB_PATH`：原97条，继续用于既有咨询/受控引用/规则和旧召回评测。
- `LAW_LIBRARY_DB_PATH`：经机器核验的扩展法规库，供现有“法规查询”页面关键词、法规分类与原文查询使用。可查询旅游、保险、物业等新增法规；没有据此声称新增所有领域的确定性法律咨询规则。
- 无LAW_LIBRARY_DB_PATH时保留既有查询兼容行为；生产compose明确指定新库。指定但缺失时法规查询503且ready失败，不能静默显示97条掩盖发布遗漏。

## 法规产物与安装

本轮实际启用**61部法规、5562条**：5465条新增机器核验正文，加原97条不变。八处民法典分编标题混入已按源Word的精确结构边界修复。原83部中另22部被机器门禁排除：13部旧.doc尚未可靠提取、1部原Word含重复条号、6部缺官方效力证据、1部Word标题不符、1部施行日期无法确认。逐部名称和原因在verification-report.json的documents中，均不是等待用户逐条签核。

同版本效力冲突、缺公布日期、地方机关/地方类型及未知范围均排除。官方搜索响应明确为全国人大/其常委会、国务院、最高法院，但未返回法规类型时，以制定机关作为国家层级来源证据，类型仍保留null，记录issuer-only依据；不补造类型，也不以原候选硬编码的“全国”作为唯一证明。

可部署内容在`data/legal_library/2026-10-25/`：machine-statutes.jsonl、verification-report.json、manifest.json。原始Word/PDF与临时SQLite不进入镜像；来源指纹、版本、原批次、机器检查及排除原因留在产物中。安装器验证产物文件指纹、结构、来源/报告绑定后重建独立SQLite；这一步不冒称在服务器重新核验原始Word。

Dockerfile复制上述目录，离线调用`build_machine_statutes.py --bundle ...`生成`/app/data/law-library.db`，并将该文件设为只读。原seed的入库、引用、旧召回门禁仍保留。compose提供`LAW_LIBRARY_DB_PATH=/app/data/law-library.db`，不要把两个路径改成同一文件。

```bash
python scripts/build_machine_statutes.py --verify data/legal_library/2026-10-25 --as-of 2026-10-25
python scripts/build_machine_statutes.py --bundle data/legal_library/2026-10-25 --output /tmp/new-law-library.db --as-of 2026-10-25
```

构建输出必须是新路径。受保护原包的report哈希差异仅保留为已知报告问题，不能自动对原包重新签名；源正文或机器输入不匹配时不得忽略。新库是2026-10-25收录和效力证据快照，不是实时完整全国法库。

## 千问为何在线上不可用

本轮只读公开`/api/providers`确认：DeepSeek可用且默认；Qwen目录项存在，但available=false。现有代码只有在后端进程收到非空QWEN_API_KEY后才开放Qwen。不是前端缺少按钮，也不应把available硬写成true。

本机已把用户此前提供的Qwen凭据经既有Windows DPAPI读取到受限目录：`.tmp/private-qwen-deployment-20261025/qwen.env`。该目录只向当前Windows用户授权，不进入Git、镜像或公开包。文件包含QWEN_API_KEY/QWEN_MODEL/QWEN_BASE_URL；不要把文件内容打印到聊天、日志或写入前端。该文件不是完整生产配置，不能用它覆盖服务器现有env。

由Zcode在获准部署时，通过安全通道将这三个变量合并进服务器受保护的`/etc/weiquan/weiquan.env`，保留现有DeepSeek和数据库、邮件、OSS等配置。保持原DeepSeek默认可保留LLM_PROVIDER=deepseek；如用户希望默认千问，可设LLM_PROVIDER=qwen。两个key均配置后两项均可选。Qwen3.8-27B及当前端点沿用用户此前配置，本轮未调用真实模型验证密钥有效性。

使用新镜像执行离线配置检查，再按原部署/回滚流程重建app容器；单纯restart不会载入新env_file。不要为此重建PostgreSQL。

```bash
docker compose -f deploy/compose.production.yml run --rm --no-deps app python scripts/check_platform_providers.py --require deepseek --require qwen
```

完整Qwen配置说明见`qwen-deployment-readiness-2026-10-25.md`。

## 部署后验收（由Zcode执行，本轮未连接服务器）

1. `/ready`检查law_library=ok，原statute_database及其他检查仍正常。
2. `/api/tools/laws?limit=1`的total_statutes应与新产物manifest总数相同、verification_mode=machine_verified。按旅游法、保险法、物业管理条例各查询一次，核对原文和官方来源。核对民法典第204条尾部无下一分编标题。
3. `/api/providers`同时有deepseek、qwen，两者available=true且只有一个默认项。检查菜单可选Qwen，不能据配置就宣称真实调用成功。
4. 用获准测试账号明确选择qwen进行一次咨询，确认usage.provider=qwen、正常额度扣减与SSE；供应商异常不得悄悄回退。
5. 参考原部署备份与回滚流程；本次是法规查询和配置增量，不迁移/覆盖业务数据卷。

## 实际验收记录

主代理与自己的审查代理按完整条文边界，分别核对61份原Word，5465/5465新增正文一致（只忽略排版空白）；旧seed97/97逐字段不变。原259个受保护文件的指纹保持不变。没有把机器核验记为人工审核。

实际运行记录（本机主工作区.tmp）：

| 检查 | 结果 | 证据 |
|---|---|---|
| 全后端与隔离PostgreSQL | 1763 passed、1 skipped、2个既有弃用警告 | activation-full-backend.log / .xml |
| 新增打包与Git字节保护 | 2 passed；后加的Git过滤测试不在上一行总数内 | artifact-git-filters-green.log |
| 新法规页桌面/手机真实DOM | 2 passed，local+fake | activation-browser-target.log |
| 完整后台浏览器回归 | 121 passed，3个既有弃用警告，含上行2项 | activation-browser.log / .xml |
| Node / 类型 / 生产前端构建 | 275 passed / 退出0 / 退出0 | activation-node.log / activation-typecheck.log / activation-build.log |
| 既有引用与召回 | 引用通过，Recall@5=0.989，91/92完全命中 | activation-legacy-refs.log / activation-legacy-recall.log |
| Git导出产物重建 | 仅从Git index三文件重建5562条，逐字节哈希保持 | activation-git-export-20261025 / activation-git-export-installed.db |
| 本地运行实例 | 8000端口ready；law_library=ok；5562条/61部；Qwen可选且默认 | activation-local-http.json |

Windows未授予创建文件symlink权限，1项悬空文件symlink测试明确跳过；目录junction边界及独占发布竞争已有运行覆盖。曾因PATH缺bash跳过的目标已用本机Git Bash恢复并重跑，全量没有该跳过。Linux发布竞争通过独占mkdir及hardlink消除，测试使用跨平台故障注入，没有冒称本机运行Linux。

Git对校验产物设置-text，保护manifest指纹不被Windows/Linux换行转换破坏；固定CRLF字节的行尾检查使用cr-at-eol。发布文件从Git index导出后验证安装，不依赖本地未追踪的Word。未运行完整Docker镜像构建；Zcode部署时仍需构建、生产验收及回滚检查。

本地实例地址为http://127.0.0.1:8000/，默认Qwen3.8-27B。启动助手为ignored的.tmp/serve_activated_preview_20261025.py；保留原本地app.db和上传目录。本轮只验证配置目录和无模型调用的HTTP查询，不宣称真实Qwen密钥/权限/生成质量已验收；没有真实模型费用。线上仍待Zcode发布。

实际HTTP样例：旅游法112条、保险法185条、物业管理条例67条，均返回官方来源；Qwen目录项available=true且is_default=true。本地未配置DeepSeek密钥，故本地DeepSeek显示不可用；服务器应保留原有DeepSeek密钥并合并Qwen三变量，不能拿本地的单供应商片段替换完整服务器配置。

本轮改动前Git检查点为`checkpoint/before-machine-activation-20261025`（62476cd）。核心机器发布修复89d8574，查询/部署接线及产物c0ef3ad，字节保护行尾检查84a2c2d；最终文档提交之后工作区本地快进整合，不push、不连接生产。
