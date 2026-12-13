# v2 部署交接文档（交给接手模型）

**用户最新执行顺序（2026-10-24）：Zcode先部署当前已验收版本，再采集与审核法规，Codex随后负责新法规入库和咨询接线。** 统一任务入口见[给Zcode的分阶段交接](zcode-statute-collection-handoff-2026-10-24.md)。本文件历史段落中“此前不部署/不得现在执行”描述的是当时Codex的任务边界，不阻止用户本次明确交给Zcode的部署任务。实际服务器、连接权限、开放范围与配置依用户提供的信息执行；本次文档修改本身没有连接或操作服务器。先部署现有97条版本，新采集数据不得直接覆盖线上法条库。

当前最新本地版本（2026-10-24）：独立法规查询、材料线索审阅、个人文书起草及最左窄图标导航。后端`8983066`/`8daa0ab`/`2d64f56`、前端与根浏览器测试`d1d4e36`；完整后端1620、浏览器119、Node275及类型/构建通过，见[本批验收](v2-legal-tools-acceptance-2026-10-24.md)。无数据库迁移，SQLite仍schema6 / PostgreSQL head `20261024_0010`。功能前检查点`checkpoint/v2-before-legal-tools-20261024` → `fa9525d`；最终记录提交后建立`checkpoint/v2-legal-tools-verified-20261024`。预览保留数据库与附件，重启前有一致性备份，地址127.0.0.1:8000。未调用真实模型、未推送或部署；Linux镜像、生产邮件/CAPTCHA/OSS、异机恢复及真实供应商稳定性仍需目标环境验收。后续主代理采用后台测试，可见UI操作交Antigravity，审查用主代理自己的子代理。

上一批法睿参考界面`eba04c6`、材料冲突保护`7998aba`；后端1578、浏览器101、Node249及类型/构建通过，精确范围与当时工作区说明见[界面验收](v2-farui-simplify-acceptance-2026-10-24.md)及[材料验收](v2-material-conflicts-acceptance-2026-10-24.md)。下方计数是历史批次快照。

2026-10-24协商文书草稿批次本地验收完成：后端`f3e0a71`、前端`0855ca2`，完整后端1558、浏览器98、Node249项及类型/构建通过，SQLite升级为schema6，PostgreSQL head为`20261024_0010`，新增`case_letter_drafts`。准确证据见[协商草稿验收](v2-letter-drafts-acceptance-2026-10-24.md)。批次前检查点`checkpoint/v2-before-letter-drafts-20261024`指向`d33b043`；本地迁移前schema5一致性备份位于`.tmp/v2-ui-demo/app-before-letter-migration-20261024-132107.db`。回退须先保全后续数据并匹配代码与数据库，不能只退Git或直接覆盖数据库。生产未迁移，本批无真实模型调用、推送或部署。

2026-10-24最新批次：历史文字与可拖宽度`b0224d6`，行动记录/摘要后端`e7320a7`，前端与浏览器回归`1fabb5a`。完整本地后端1529、浏览器89、Node225通过，类型/构建通过，准确证据见[本批验收](v2-case-progress-acceptance-2026-10-24.md)。SQLite为schema5，PostgreSQL head为`20261024_0009`，新增`case_action_progress`。本地预览已受控迁移且保留迁移前schema4一致性备份；生产尚未迁移。不要只退代码，也不要把旧源码压缩包当作本批交付。用户原dirty环境模板和本地脚本仍排除；本批没有真实模型请求、推送或部署。

2026-10-23后续案情核对/历史管理批次见[本批验收](v2-case-management-acceptance-2026-10-23.md)：最新本地pytest1577（后端1500/浏览器77）、Node193、类型与构建通过。SQLite schema4及PostgreSQL head `20261023_0008`，部署/回退须核对匹配代码与数据，不能只退Git。Qwen稳定性按用户要求暂缓，本批无真实模型调用。旧 `.tmp/v2-delivery-20261023/` 保留，本批包在独立目录 `.tmp/v2-case-management-delivery-20261023/`，最终提交与摘要以其清单为准。

上一批记录（已被上述后续批次补充）：2026-10-23，本地pytest1539／Node177、类型检查和构建通过；界面按用户要求恢复原样。**这是部署准备交接，不是上线许可或生产验收通过证明。服务器部署仍由用户另行安排。** 本地加固及重新验收由主代理负责，前端设计由Google Antigravity负责；未运行Docker、远程部署或CI，未直接读取或打印.env/秘密。真实模型测试仅通过应用正常配置加载。下列上线操作仅供将来获得单独授权后制定计划，不得现在执行。

本轮入口为[2026-10-23上线准备加固验收](v2-acceptance-2026-10-23.md)。用户已要求先Git：509份基线保存在`7f0e35f`及恢复分支`checkpoint/v2-before-production-20261023`；后续模块分别提交，见[恢复说明](v2-git-checkpoints-2026-10-23.md)。2026-10-13的ZIP属于历史基线，不能替代本轮新提交；本轮源码／构建候选目录.tmp/v2-delivery-20261023/，核对delivery-manifest.json及逐文件清单；不代表已部署。

上一轮完整本地验收见[2026-10-13接续修复与交付验收](v2-acceptance-2026-10-13.md)。该轮1387／152以及更早计数都是历史快照，不能替代2026-10-23新增补丁的最终验收。部署前必须核对最终Git提交、源码清单和最新报告。

2026-10-13本地最终结果：pytest1387通过（1333后端／集成、54浏览器），0失败／错误／跳过，4项弃用警告；前端152通过，类型检查／构建通过，引用与Recall@5=0.989（91/92）通过。共享事实保护新增29项回归，真实DeepSeek三个合成案例通过。本地预览为保留数据的local+fake，不是线上服务。

历史发布物位于`.tmp/v2-delivery-20261013/`，只对应恢复基线。新发布物必须取本轮最新验收记录指定的目录及提交，先核对归档SHA256，再核对源码逐文件SHA256；环境文件／模板、数据库、附件与依赖目录不入源码包。生产配置按下表另行安全注入；构建ZIP只是本地构建产物，不能冒充Docker镜像或Linux验收。压缩包解压的Linux权限也需在目标环境核对。

## 1. 发布物与已知状态

项目：维权咨询助手，Python/FastAPI 后端、Vue 前端。开发目录 `D:\agent development\weiquan-agent`，分支 `feat/v2-vue-frontend`。已按用户2026-10-23指令建立本地Git基线并分模块提交，尚未推送：不能只拉远端分支就假定取得本次成果。接手时核对最终Git提交、源码清单与验收结果。禁止reset、stash、push、deploy或强制覆盖工作区；用户已明确授权的本地检查点提交可以执行。前端由Google Antigravity负责，主代理负责后端与集成验收。

- 新界面入口 `app.vue_main:app`。`app.main:app` 是旧界面，不可混用。
- Dockerfile 多阶段构建 Vue；Compose 的 command 已修正为 Vue 入口（原来覆盖成旧入口，会导致上线后显示旧页）。
- 本地演示脚本 `scripts/serve_v2_demo.py` 使用 local+fake，仅供演示，**不能用于生产**。
- 当前补丁包含共享事实保护、金额局部标签、正式／一般指导的换题隔离、键盘与语义标签接线。发布前必须使用最终源码与依赖再运行测试，不能引用旧报告代替；精确通过范围见当前验收记录。
- 最新真实DeepSeek记录：2026-10-23已使用`deepseek-flash`（对应DeepSeek-V4.1-Flash-1017）完成10轮合成材料／追问检查，包括金额更正、假设性发票、换案与租房检测报告，全部通过。后续本地通用押金模板修复未再次付费实测，须结合最新离线验收评估；不能把该10轮记录说成所有最终补丁均已真实重测。累计测试保守费用上界0.449708元，未超过1元，本轮不再追加DeepSeek调用。
- 已加入可选自有API及请求级平台DeepSeek／Qwen切换；LLM_PROVIDER决定部署默认模型。OpenRouter指定免费模型JSON连接曾成功，材料请求返回429后立即停止，未通过完整场景验收；用户指定转发接口Chat／Responses均401，未绕过接口权限。这些旧接口配置已移除。千问Qwen3.8-27B的十项材料检查通过（9轮连续加同一会话恢复最后未发出的一轮），四模型及过期Flash的精确范围见当前报告；自有API密钥仍由用户当次输入；平台Qwen通过服务端安全注入QWEN_API_KEY，当前本地DPAPI测试凭据不进入Git、发布包或生产部署。平台真实首轮3个独立检查另有2次格式拒绝、1次完整通过，详见当前报告。供应商连通或稳定性缺口不能用mock代替。
- 当前机器没有可用docker命令；Docker实际build/up、生产邮件/CAPTCHA/OSS尚不能据本地测试认定通过。本机真实PostgreSQL16.15集成已通过，但不能代替Linux部署环境演练。
- 部分早期视觉报告夸大验收：重复截图、预览冒充真实入口、手机截图被确认弹窗遮挡。仅以最终实际浏览器操作为准。

## 2. 接手前需要用户提供/确认

服务器OS/架构、SSH连接方式（安全通道提供凭据）、域名与DNS、备案/公网开放条件、当前服务和数据是否存在、发布窗口、最终源码版本、DeepSeek权限和预算、阿里云邮件/CAPTCHA/OSS配置、备份接收公钥与恢复私钥保管人。未知项必须询问，不猜测服务器参数。已有Nginx示例域名 `weiquan.072988.xyz` 不是默认授权目标。

结合阅读 `docs/runbooks/deployment-and-rollback.md` 及备份/恢复手册；本文件提供v2补充。若手册与最终脚本不一致，先报告并纠正文档/计划，不照抄旧命令。另需确认Linux Bash、Docker Engine/Compose v2、Nginx、curl、镜像/包源/PGDG网络访问、TLS证书、磁盘与内存余量，以及可读受控配置、访问Docker、检查Nginx及写发布状态目录的操作身份。不得靠放宽权限绕过失败。

## 3. 配置与数据安全

生产Compose：`deploy/compose.production.yml`，app和postgres均从固定的 `/etc/weiquan/weiquan.env` 注入环境。只由获授权人员通过安全通道维护真实秘密（建议root所有、0600），不贴聊天、不提交仓库，不输出完整compose config、docker inspect环境、env或set -x日志。配置仅用 `docker compose -f deploy/compose.production.yml config --quiet` 检查；它不是应用生产配置校验。Compose的服务级env_file不负责提供宿主脚本的IMAGE_REF/IMAGE_SOURCE等变量；不要source秘密文件，也不要把秘密写进命令行。

下表同时列出 `app/config.py` 的生产校验与更严格的运维要求（以最终代码为准）；校验通过不证明凭据可用、公钥有对应私钥、两个秘密独立或隐私政策内容合格：

| 变量 | 要求 |
|---|---|
| DEPLOYMENT_MODE | production，不能为绕过校验改成local |
| ROLLOUT_STAGE | 默认internal；public需用户批准并设置PUBLIC_LAUNCH_APPROVED |
| DATABASE_URL | `postgresql+psycopg://...@postgres:5432/...`，凭据与PostgreSQL一致，特殊字符正确编码 |
| POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB | 首次建库凭据；现有卷改变量不会自动改库密码 |
| PUBLIC_BASE_URL / CORS_ORIGINS | 已确认的非localhost HTTPS站点根URL，不带路径、凭据、query或fragment；CORS_ORIGINS为逗号分隔字符串，去重后的集合必须恰好等于该origin（包括实际端口），不用通配符 |
| COOKIE_SECURE | true |
| LLM_PROVIDER / KEY_MODE | deepseek 或 qwen / server；必须配置所选默认模型的服务端密钥 |
| DEEPSEEK_API_KEY / DEEPSEEK_MODEL / DEEPSEEK_BASE_URL | 安全注入密钥；当前默认模型deepseek-flash仍须账号实际可用；生产启动校验强制HTTPS并禁止URL内凭据，本地模拟HTTP仍可用 |
| CUSTOM_LLM_ENABLED / CUSTOM_LLM_ALLOWED_HOSTS | 自有API总开关及精确HTTPS服务域名许可；默认域名api.deepseek.com、api.openai.com、maas.qianwenaiapi.com；旧转发及失败OpenRouter默认许可／预设已移除。千问使用/compatible-mode/v1。运营者可收紧或关闭；许可不是供应商背书，不设通配符或内网地址 |
| SESSION_SECRET / IP_HMAC_SECRET | 各自独立高熵秘密，至少32字节；更新会影响现有会话/标识 |
| ALIYUN_ACCESS_KEY_ID / ALIYUN_ACCESS_KEY_SECRET | 最小权限账户，不能把凭据输出到日志 |
| DIRECTMAIL_ACCOUNT_NAME | 已验证发信账户 |
| OSS_ENDPOINT / OSS_BUCKET | 与实际区域、权限匹配；生产端点必须为无URL凭据、query或fragment的HTTPS地址 |
| DELETION_MANIFEST_RECIPIENT | 有对应恢复密钥的接收公钥 |
| PRIVACY_POLICY_VERSION | 本轮政策已加入自有API数据目的地及秘密暂存说明；上线须使用新版本，例如2026-10-23，触发旧账户重新同意，不沿用旧政策版本或local-development |
| CAPTCHA_ENABLED / CAPTCHA_SCENE_ID / CAPTCHA_PREFIX | 当前默认false；是否启用须明确风控决策，不能把校验通过当作已启用。启用时scene和合法DNS label形式的prefix必填，并需真实SDK验收 |
| QWEN_API_KEY / QWEN_MODEL / QWEN_BASE_URL | 平台Qwen服务端秘密，默认模型qwen3.8-27b，地址https://maas.qianwenaiapi.com/compatible-mode/v1；LLM_PROVIDER=qwen时必须配置该密钥，可不配置DeepSeek密钥；两者均配置时均可从菜单选择。切换不触发调用，平台额度照常执行 |
| DEEPSEEK_PRICE_INPUT_PER_MILLION / DEEPSEEK_PRICE_OUTPUT_PER_MILLION | 两者同时配置或同时留空；真实单价与费用上限按用户预算确认 |

费用、每日配额、留存时间、请求长度等按用户预算和最终配置确定，不照搬设计图占位数字。`.env.example`仅供参考，不一定涵盖全部生产字段。

自有API仅登录账户／本地模式可用，需单独同意把本轮咨询、同案上下文及已确认材料发往所填服务。API Key仅保留当前标签页内存并随当前HTTPS请求使用，刷新／退出／换号清除；不保存到浏览器持久存储、数据库、审计或日志。连接测试仅发送合成JSON，保存设置不触发模型请求。自有API不扣平台咨询额度，但仍执行认证、CSRF、隐私、所有权、并发／超时与法律引用校验。失败不自动改用其他在线服务；从历史重新生成需重新提供当前配置。

### 3.1 备份独立配置（应用配置通过不代表备份可用）

`deploy.sh` 对已有迁移表的数据库先运行 `backup-postgres.sh`。该脚本不从DATABASE_URL或POSTGRES_*推导连接，必须另外安全注入：

- `PGHOST=postgres`、`PGPORT=5432`、`PGUSER`、`PGPASSWORD`、`PGDATABASE`：必须与应用DATABASE_URL、实际Postgres实例及POSTGRES_*指向同一数据库/凭据；DSN中的转义密码与PGPASSWORD原始密码不能混淆。现有卷的真实凭据需另核实。
- `AGE_BACKUP_RECIPIENT`：备份加密公钥，不等同于 `DELETION_MANIFEST_RECIPIENT`；恢复方须能解密备份和删除清单，若两者不同需准备相应身份密钥。
- `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`OSS_ENDPOINT`、`OSS_BUCKET`、`BACKUP_STAGING_DIR`：备份会上传、列举并按保留策略清理远端备份，不是只读操作，须审核作用域/权限与保留要求。
- `BACKUP_PREFIX` 默认 `backups`；当前恢复入口只接受 `backups/daily/` 或 `backups/weekly/` 下的规定文件名，擅改前缀会与恢复脚本不兼容。

持久化：Postgres卷 `weiquan-postgres-data`；宿主 `/srv/weiquan/attachments` → 容器 `/app/.runtime/attachments`，`/srv/weiquan/backup-staging` 和 `/srv/weiquan/logs` 同路径挂载。须在授权后检查精确目录的UID/GID 10001读写权、父目录可遍历性和磁盘空间，不使用777或递归改整棵/srv权限。Compose的environment固定覆盖附件、日志、备份暂存和法条库路径，不能只改env文件就假定生效。

应用rootfs只读，内存临时区 `/tmp` 为256MiB、`/dev/shm` 为256MiB；备份默认在 `/dev/shm` 写明文dump，恢复还需同时容纳密文/明文及删除清单。容量需按真实备份大小评估，不能用随意落盘明文绕过。容器限额app 1024MiB、postgres 512MiB不代表宿主有足够构建/运行内存。

发布状态默认 `/srv/weiquan/release-state`（宿主路径，可通过 `RELEASE_STATE_DIR` 更改，发布与回滚须一致）。禁止 `docker compose down -v`、删除数据卷、清空已有目录；不要用旧 `serve_isolated_fake.py` 作为生产启动器。

## 4. 最终源码与镜像验证（未来授权阶段）

交接时先取得主代理最终补丁的验收记录及源码清单；与候选发布快照不一致的旧结果不得直接沿用。需要对最终快照补验证时，使用隔离环境，不能连接生产数据库。

前端命令在最终源码的 `frontend` 目录运行；package.json要求Node `^20.19.0 || >=22.12.0`，Docker构建阶段固定 `node:22.23.4-bookworm-slim`及经核对的manifest digest：

```sh
npm ci
node --test --test-concurrency=1 tests/*.test.mjs
npm run typecheck
npm run build
```

Python测试环境安装 `requirements-dev.txt`（包含requirements.txt）。Postgres集成只允许专用可丢弃库 `TEST_POSTGRES_URL`；精确测试命令及最终计数跟随主代理验收记录，不在这里用缺少数据库/浏览器条件的普通pytest替代全量验收。

Docker运行阶段为 `python:3.11.17-slim-bookworm`及经核对的manifest digest，从PGDG安装PostgreSQL客户端major 16和age；构建需访问npm、配置的PyPI镜像、Debian/PGDG及校验通过的PGDG签名公钥。固定的pip/setuptools版本或任何源不可用时应报告，不擅自升级/换源或跳过校验。requirements.txt主要是版本范围和安全下限，**不是完整锁文件**；本地已审计的解析结果不能保证未来容器会解析到同一套依赖。需记录实际依赖清单、镜像ID/digest和源码快照哈希，并在目标镜像重新审计。

**版本配置已对齐：生产Compose、测试Compose及CI均固定 `postgres:16.15-alpine`与同一manifest digest。** 本地实际测试为Windows PostgreSQL16.15，尚未证明Linux镜像可用或完成系统库扫描。备份兼容检查只要求客户端/服务端major均为16，不证明平台或系统库安全性。`deploy.sh`保留`--no-recreate postgres`，不会自动更新既有数据库容器；现有16.4实例的补丁升级需要在部署阶段单独审批、备份、安排维护窗口并演练。

Docker将构建产物复制到 `/app/app/web-v2`；`app.vue_main` 优先取该目录，否则取 `frontend/dist`，缺失有效index.html会在启动时报错，不会退回旧界面。不要把本机dist/node_modules混入容器构建。普通标签即使不是latest也可被覆盖；发布应使用不可重写唯一标签/已核对digest，保留上一个镜像用于回滚。

## 5. 发布顺序（仅Linux未来计划；本次禁止执行）

先获得独立部署授权，确定服务器、数据归属、TLS、备份/恢复演练、维护窗口及回退条件。命令只在获授权操作身份的同一个shell、用户确认的最终源码根目录运行；不要假定sudo会保留导出的IMAGE_REF等变量，也不要用sudo -E透传所有环境。`<唯一发布标签>` 必须人工替换为已批准的不可重写版本，不能照抄占位符：

```sh
export IMAGE_REF='weiquan-agent:<唯一发布标签>'
export IMAGE_SOURCE=build
bash deploy/scripts/preflight.sh
```

上述选择从批准快照构建；若走已发布镜像交付路径，须另选已验证的仓库引用/digest并设置 `IMAGE_SOURCE=pull`（脚本默认值）。不要拿本地未上传的标签使用默认pull路径。

**preflight的范围有限：** 只检查docker/nginx/curl命令存在、Compose v2可调用、IMAGE_REF非空、IMAGE_SOURCE合法、环境文件/seed可读、三个运行目录对当前操作者可写、compose config --quiet及nginx -t。它不验证Docker daemon可用、容器UID权限、秘密/应用Settings、外部服务、TLS公网可达、磁盘空间或可恢复备份。内部APP_URL检查是固定常量，不是监听端口探测；不能把preflight_succeeded当成这些条件已满足。

仅当已人工确认目标实例/数据库为空、没有待保留的非Alembic表，且用户同意初始化时，才选择首次部署分支：

```sh
ALLOW_INITIAL_DEPLOY=1 bash deploy/scripts/deploy.sh
```

已有库升级选择下面的分支（两者二选一，不连续执行）；此时须确认调用环境没有遗留的ALLOW_INITIAL_DEPLOY=1：

```sh
ALLOW_INITIAL_DEPLOY=0 bash deploy/scripts/deploy.sh
```

脚本真实顺序：创建发布状态目录 → preflight → 拉取postgres并构建/拉取app → 镜像内法条引用/召回检查 → 启动postgres（`--no-recreate`）→ 查询 `public.alembic_version` 是否存在 → 存在则执行备份，否则要求首次部署标志 → `alembic upgrade head` → 记录旧镜像引用 → 启动app → 宿主回环地址smoke → 写current-image。

必须在运行前处理这些缺口：
- “有alembic_version”仅触发备份，“无该表”不证明空库；探测使用POSTGRES_*，备份用PG*，迁移用DATABASE_URL，三者必须指向同一实例/数据库。不能用首次部署标志绕过已有库备份。
- 备份成功包含OSS上传和保留策略清理，但没有解密/恢复演练；没有已验证的可恢复备份不得升级。首次部署分支不执行备份，需另外批准并安排周期备份，不能把deploy成功当成备份计划已经安装。
- 脚本不停止旧app、不排空SSE/在途写入、不进入维护模式；备份及0007 DDL时旧服务可能仍写库。维护窗口、暂停新请求和旧版本/schema兼容必须先有方案，不能宣称零停机或无数据损失回退。
- `--no-recreate postgres` 不会重建已有容器来应用新镜像/环境，挂载配置是否生效需另核查；不能把本次pull结果当作正在运行的Postgres版本，也不要擅自重建现有数据库容器。
- 只在最终smoke失败且previous-image存在时尝试应用回滚，且回滚失败被忽略后仍以smoke_failed退出。迁移失败、app启动命令失败等路径没有自动回滚；退出失败不代表数据库/容器未变化。失败后停止，核对实际状态，不能盲目重跑。

## 6. 网络与上线验收（仅未来授权阶段）

应用端口仅 `127.0.0.1:8001`，Postgres不暴露公网。宿主Nginx代理；若调整网络拓扑，要审查当前 `--forwarded-allow-ips '*'` 的信任边界，保证不受不可信客户端直接访问。Nginx替换为实际域名/证书路径，`nginx -t`通过后再reload。

`deploy/nginx/weiquan.072988.xyz.conf`含SSE要求：proxy_buffering off、HTTP/1.1、120秒读超时；不能加会缓冲流的网关配置。备案/公网许可未满足时不开放80/443。

```sh
bash deploy/scripts/smoke.sh
```

smoke.sh仅对固定 `http://127.0.0.1:8001` 的 `/live`、`/ready`、`/internal/metrics` 做curl状态检查（不检查响应体、不走Nginx/TLS、不测试SSE、不调用模型/邮件/CAPTCHA/OSS）。Compose自身healthcheck只探测 `/live`。因此容器healthy或smoke_succeeded都不等于站点/业务验收；禁止为smoke开放公网内部metrics。还必须在后续授权阶段确认：
- `/`是真实Vue入口而非旧界面或设计稿；静态资源200、CSP正常，无生产调试切换器。
- 账户注册/验证/登录/退出/密码重置、隐私更新提示、试用及配额限制正常。
- 附件上传、核对确认、删除和跨账户隔离；未确认附件不得发给模型。
- SSE进度、成功答复、断网/超时、草稿保留、历史打开与错误提示；重复点击不重复发送。
- 同轮重新生成不新增用户消息、不重复扣咨询额度；再次失败保留原方案。
- 模型参与说明准确：fake不能称真模型，缺记录不能断言未调用。
- 桌面及手机：紧凑输入、长文滚动、键盘、抽屉、复制、证据勾选、法条展开均实际操作，截图不能被弹窗遮挡。
- 真实模型受控合成案例验收需独立授权成本，不能把mock或HTTP200当成模型成文合格。

## 7. 回滚与故障处理（须另行授权）

先收集脱敏状态/日志/HTTP状态，不公开环境或用户材料。502先查app进程、/ready、Nginx上游和迁移，不盲目重建数据库。

仅在已核对release-state中的previous-image确为预期旧镜像、该镜像仍可取得且与当前数据库兼容时，才将以下命令纳入已批准计划：

```sh
bash deploy/scripts/rollback.sh
```

它只按previous-image执行app的compose up并做smoke，**不恢复源码、配置、Postgres镜像或数据库，不验证schema向后兼容，也不主动pull/校验旧镜像digest**。current-image/previous-image记录的是引用字符串，不是内容证明；首次发布可能根本没有旧镜像。不要盲目alembic downgrade，也不要因脚本报告回滚成功就认为业务和数据已恢复。

### 7.1 恢复脚本不是无损预览

`deploy/backup/restore-postgres.sh` 使用 `pg_restore --clean --if-exists`，会删除/替换目标库中dump涉及的对象，失败时也可能已部分写入；它不创建数据库、不保证事务性回滚、不切换生产流量。`ALLOW_ISOLATED_RESTORE=1` 加库名确认只是一道人工声明，代码并不证明目标与生产隔离。必须先由获授权人员创建独立空库、核对主机/端口/库名/权限和网络隔离；不得直接复用生产Compose目标或恢复覆盖生产。

恢复前准备：
- Linux Bash/GNU工具、兼容的Postgres 16客户端、age、Python/oss2及网络访问；可写且有足够容量的 `/dev/shm`。这条Linux恢复链本次未执行，时间戳解析、资源限额和运行身份均需隔离演练验证。
- 安全注入 `RESTORE_PGHOST`、`RESTORE_PGPORT`、`RESTORE_PGUSER`、`RESTORE_PGPASSWORD`、`RESTORE_PGDATABASE`；`RESTORE_CONFIRM_DATABASE` 必须与目标库名一致，但不能代替目标身份核查。
- `AGE_IDENTITY_FILE` 指向受限可读私钥文件；`ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET`、`OSS_ENDPOINT`、`OSS_BUCKET`；`RESTORE_OUTPUT_DIR` 为该次隔离演练独有、可写的状态目录。现有Compose没有恢复私钥挂载，不能假定容器可读取宿主私钥；挂载/注入方案另行审批，私钥不进入源码包或镜像。
- 显式确认 `ALLOW_ISOLATED_RESTORE=1`、实际备份迁移版本和 `--object-key`（仅接受 `backups/daily/weiquan-*.dump.age` 或 `backups/weekly/weiquan-*.dump.age`），并确保同key的 `.sha256` 对象可下载。
- 默认RPO门槛24小时、`RESTORE_RTO_SECONDS=14400`。旧备份超24小时会被拒绝；`RESTORE_ALLOW_STALE=1` 只能在明确接受数据时间差后用于批准的演练，不是常规绕过。

脚本顺序是下载并核对密文checksum → 解密 → **恢复写库** → 检查EXPECTED_MIGRATION及关键表 → 重放删除清单 → 删除过期会话 → 检查RTO → 写restore-ready。迁移版本检查发生在写库之后；预先核实版本，不能把“版本不符”视作未改变数据库。RTO超限也不会撤销恢复。不要把旧restore-ready当作本次成功，必须对上本次退出状态、备份key与版本。

删除清单默认前缀 `deletion-manifests`、重放上限 `DELETION_REPLAY_LIMIT=1000`；需核实全部适用清单覆盖且可解密，恢复就绪标记不代替这一核查，避免复活已删除数据。任何将恢复库接入生产、覆盖现有库或改变流量的操作都需要独立计划及用户再次确认。

## 8. 可直接交给另一模型的准备说明（不是执行授权）

> 请先做本仓库v2部署准备，不进行服务器部署。阅读docs/v2-deployment-handoff.md、docs/v2-acceptance-2026-10-08.md和运维手册，并核对最终源码。工作区有大量未跟踪文件，不可git archive HEAD或整目录含秘密打包；禁止自行reset/stash/commit/push/deploy，不读取.env/真实秘密。先确认用户认可的源码快照、最终补丁验收证据及缺失前提；旧1181／133及更早计数不是本次补丁的验收依据。未执行Docker、CI、远端或生产外部服务验收；真实模型记录与依赖审计的日期、范围须区分本次本地测试。前端由Google Antigravity负责。先输出差距、风险及待确认问题，不发起上线操作。只有用户另行明确委托部署后，才制定针对实际服务器、域名和既有数据的计划并取得确认，包含备份连接与age公钥、隔离恢复演练、停写／迁移／应用回滚边界；不得绕过生产校验或覆盖未知服务。实际执行后再报告镜像ID/digest、迁移状态、脱敏业务验收和恢复证据；没有执行或被阻塞时明确说明，不能伪装上线完成。

## 8a. 审计迁移与备份兼容（2026-10-07）

`migrations/versions/20261007_0007_audit_order.py` 的revision为 `20261007_0007`，父版本 `20260810_0006`；给 `content_audit_records` 新增非空BigInteger Identity列 `event_sequence`。部署必须先迁移再启新版应用；DDL锁等待/旧app同时写入的影响需按实际数据量在维护计划中评估。downgrade会删除该列及其排序值，不是恢复备份。

既有记录保留，但不能从随机UUID重建相同时间戳记录的历史精确插入顺序。本地独立Postgres覆盖0006带数据升级、重复升级、metadata检查；是否已在最终快照重跑以当前验收日志为准，不能外推到目标Docker/Postgres环境。

恢复脚本默认 `EXPECTED_MIGRATION=20261007_0007`。部署脚本在升级**之前**备份，因此0006→0007这次发布产生的迁移前备份通常仍是0006；必须查明实际版本。恢复这种备份时，在已批准的隔离恢复目标显式设置 `EXPECTED_MIGRATION=20260810_0006`，完成恢复/删除重放核查后，再使用最终源码及明确指向隔离目标的DATABASE_URL迁移到0007并验收，不能误用生产DSN。

不要为通过检查盲改EXPECTED_MIGRATION或备份版本；0006默认检查失败时可能已经恢复写库。应用镜像回滚不等于数据库回滚，恢复旧备份还涉及备份后新增数据的损失与已删除数据的保护。

## 9. 依赖安全与源码交接（2026-10-07）

按2026-10-07的历史审计快照，Python依赖修复为：pypdf 6.15.0→6.19.0、urllib3 2.7.0→2.8.0、multidict 6.7.1→6.9.1；requirements.txt同步安全下限，新增回归。pip-audit复查未发现已知漏洞；这不是未来无漏洞保证。前端source-map-js已锁到1.2.2，主代理npm ci后使用官方registry单次审计为0漏洞。镜像站audit接口404不代表安全通过。不得用旧虚拟环境、旧lockfile或缓存镜像代替最终构建。

当前工作区有大量未提交/未跟踪源码（包括frontend、迁移0007、新接口与测试）。旧HEAD不是完整交付物，SHA单独也不能标识当前脏工作区。接手方应先核对工作区差异，得到用户认可后生成确定的源码版本/快照；不要自行reset/stash或只复制旧commit。不得把.env、.tmp、.vite、node_modules、本地数据库、附件、日志、临时_verify_live.py打包进发布材料。最终镜像需重新执行漏洞与构建扫描；本机无Docker，不能声称镜像扫描通过。


### 避免遗漏未跟踪成果

交付前使用 `git status --short` 与 `git ls-files --others --exclude-standard` 核对文件清单；**不要直接 git archive HEAD**，它会遗漏本次未提交/未跟踪实现。也不要对整个目录无差别压缩，因为其中有环境秘密和用户/测试数据。应以显式审核的源码白名单生成交付清单并逐项计算哈希，从用户认可的最终快照制作交付版本，再在干净目录重新安装和构建。两个git命令只列候选路径，不是自动打包白名单；不读取.env或秘密来做核对。构建上下文也须来自这份受控快照，.dockerignore不是任意目录无秘密的保证。

必须包含：`frontend/src`、`frontend/tests`、前端package.json/package-lock.json及构建配置、`app/agent/fact_assertions.py`、`app/agent/fact_summary.py`、重新生成相关服务/接口、`app/vue_main.py`、迁移0007、`scripts`中的运行/验证脚本、相关测试、Dockerfile、.dockerignore、requirements*.txt、alembic.ini及完整迁移链、data/seed_statutes.yaml和data/retrieval_benchmark.yaml、部署配置及文档。仅以这些举例为准也不够：按完整差异清单逐项审查。排除`.env`、`.env.*`真实配置与任何秘密/私钥、`.git`、`.tmp`、`.vite`、`.venv`、node_modules、dist、app/web-v2、浏览器状态/测试缓存、真实数据库、用户附件、日志和临时_verify_live.py；占位模板只有经用户确认不含秘密后才可列入白名单，本次不读取模板。项目未自动提交；源码指纹用于核对本地验收版本，不替代Git发布版本。

Windows本地查看方式见 [本地演示](v2-local-demo.md)；该脚本特意固定fake，绝不能拿去上线。

最终本地源码清单与SHA256位于`.tmp/v2-final-source-manifest.json`，构建输出指纹位于`.tmp/v2-final-build-manifest.json`，捕获日期2026-10-10。清单包含本次未跟踪实现，但不是Git提交；`.env.example`本次未读取或哈希，明确排除，不能把清单当作完整可部署配置包。接手方仍应从用户认可的快照取得完整源码；不把整个`.tmp`交付到服务器。
