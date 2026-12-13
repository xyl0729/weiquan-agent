# Git 恢复检查点

用户于2026-10-23明确要求先保存Git检查点，再继续完善。此前“不提交”的约束已被这一指令替代；推送和服务器部署仍未授权。

| 检查点 | Git提交／分支 | 内容 |
|---|---|---|
| 本轮改动前的已验证版本 | `7f0e35f7ce593c834ec4148f72c47b9239340c8a`；`checkpoint/v2-before-production-20261023` | 2026-10-13验证过的509份受控源码，包含此前未跟踪的Vue实现、测试与文档；当时1387项pytest与152项Node通过 |
| 本轮初始进行中快照 | `e3c7538de5d6662482479ec5f48abb5647e7e32f` | API缓存保护、依赖安全下限、回归测试及Antigravity设计提案；快照本身不代表最终验收通过 |
| 新增自有API前 | `e84629b`；`checkpoint/v2-before-custom-models-20261023` | 新版Flash配置、材料续问与去重、通用押金回复、1元测试预算及材料核对前端；当时完整pytest1454、Node152和构建通过 |
| 请求级自有API后端 | `b96afe6` | 端点许可、临时凭据、认证／隐私、配额隔离与真实免费模型测试脚本；不是完整前端交付 |
| 凭据及旧重试保护 | `a23aacb`、`076c21c` | 拒绝编码密钥和公开配置夹带密钥；失败重试保留原答复 |
| 材料理解失败恢复契约 | `c8c6602` | 区分可冻结重成文与理解失败，未绑定材料可手动重发；新增明确免费聊天预设与有界测试选择；该后端全量1444通过 |

| 自有API及视觉恢复基线 | `e90c54d`；`checkpoint/v2-before-desktop-redesign-20261023` | 后端1444／浏览器65／Node169曾通过；用户取消视觉改版后，五个视觉文件精确恢复至此版本 |
| 千问及失效接口清理 | `683865a` | 新增千问路径与Qwen推理参数，清除失败预设／旧许可，后端1456通过 |
| 恢复界面后的模型集成 | `89d477e` | 原视觉保留，千问预设与材料恢复；浏览器66、Node170、构建通过 |

基线由上次归档及SHA256清单重建，核对本轮仅有5个受控文件发生变化后保存；没有回退或覆盖工作区文件。环境文件、凭据、运行数据库／附件／依赖目录及未审查的本地脚本未加入新提交。原有`.env.example`修改与`_verify_live.py`留在工作区。

## 查看和恢复

```powershell
git log --oneline --decorate -8
git show --stat 7f0e35f
git diff 7f0e35f..HEAD -- app frontend requirements.txt
```

若之后需要实际恢复，先查看`git status`并保存之后的新工作；可从恢复分支创建独立的恢复分支：

```powershell
git switch -c restore/v2-before-production checkpoint/v2-before-production-20261023
```

这会保留当前开发分支及其后续提交。不要用强制覆盖命令处理尚未保存的工作。Git保存代码；Python／Node安装目录和数据库不随提交恢复，需要依据目标提交的依赖文件重新准备对应环境。历史基线用于回归定位，后续发布应选择通过最新安全审计和环境验收的提交。

## 平台Qwen与最终菜单检查点

- checkpoint/v2-before-platform-model-menu-20261023 → 89d477e：新增小菜单前、已恢复白底墨蓝的版本。
- 098bdee：平台Qwen后端、生产可选默认、公开目录、平台额度与12项定向回归；后端全量1468通过。
- db50cc0 / checkpoint/v2-platform-model-menu-20261023：保留整体原界面的快捷菜单，前端177、类型／构建通过；原有66浏览器项通过，修复后菜单5项补跑通过，去重71，另重复键盘用例2次。原失败记录和分段范围见验收报告。

需要恢复菜单前版本时，优先另建分支或检出到新目录进行比较，先保存任何新工作；不要直接reset覆盖当前工作区。原有.env.example修改和_verify_live.py未加入本轮提交。未推送、未部署。

## 案情核对与历史管理批次

- 改动前：`checkpoint/v2-before-case-management-20261023` → `c0bb895`。
- 实现计划：`36e9d31`。后端与数据库：`78e8eb3`，1500项隔离验收通过。前端与E2E：`8a382bb`，77浏览器/193 Node通过；详情见[本批报告](v2-case-management-acceptance-2026-10-23.md)。
- SQLite升级到4，PostgreSQL迁移head为`20261023_0008`。代码检查点不等于数据库备份；恢复前先保全当前数据，使用匹配的代码与数据库版本。预览迁移前一致性备份路径见本批报告。降级迁移会删除目录元数据，不能称为无损恢复。

## 阅读布局与办理进度批次（2026-10-24）

- `checkpoint/v2-before-history-layout-fix-20261023` → `408b555`：历史文字/宽度调整前。
- `b0224d6`，以及`checkpoint/v2-panel-layout-verified-20261024`：长标题完整换行、更多操作和左右可拖宽度；[该批验收](v2-panel-layout-acceptance-2026-10-23.md)保留准确的分段测试范围。
- `checkpoint/v2-before-case-progress-20261024` → `b0224d6`：新增个人行动记录与摘要导出前。
- 后端`e7320a7`：个人行动记录表与当前案件摘要，完整后端1529项含真实隔离PostgreSQL通过。SQLite schema5，PostgreSQL head `20261024_0009`。
- 前端与独立浏览器回归`1fabb5a`：完整89浏览器、225 Node、类型/构建通过；包含历史可读性与双侧拖动的回归，不以早期分段82项结果代替当前验收。
- schema4一致性备份和代码/数据恢复限制见[办理进度验收](v2-case-progress-acceptance-2026-10-24.md)。不要用旧代码直接打开schema5，也不要用旧备份覆盖后来新增数据。

## 协商文书草稿（2026-10-24）

功能前检查点`checkpoint/v2-before-letter-drafts-20261024` → `d33b043`；计划`a3d46d9`，后端`f3e0a71`，前端及独立回归`0855ca2`。本地后端1558、浏览器98、Node249及类型/构建通过，见[验收](v2-letter-drafts-acceptance-2026-10-24.md)。最终文档提交后建立`checkpoint/v2-letter-drafts-verified-20261024`。SQLite schema6 / PostgreSQL head0010，新增草稿表；回退必须先保全后续新增数据，匹配代码及数据库，不能只退Git或盲目downgrade。迁移前schema5一致性备份、摘要与哈希见验收。旧归档不含本批功能，本批无推送或部署。

## 材料冲突与法睿参考界面（2026-10-24）

材料修复前`checkpoint/v2-before-material-conflicts-20261024` → `8e67a55`；材料保护`7998aba`，已核查版本`checkpoint/v2-material-conflicts-verified-20261024` → `d487aaf`。视觉改动前另有`checkpoint/v2-before-farui-simplify-20261024`；最新前端`eba04c6`，最终文档后建立`checkpoint/v2-farui-simplified-verified-20261024`。后端1578、浏览器101、Node249和类型/构建通过，参见[当前验收](v2-farui-simplify-acceptance-2026-10-24.md)。恢复时先保全当前工作区和后续数据库数据，核对SQLite schema6 / PostgreSQL0010匹配要求；不盲目reset或覆盖数据。未推送，旧归档不代表当前交付。

## 独立法律工具与窄导航（2026-10-24）

- 功能前检查点`checkpoint/v2-before-legal-tools-20261024` → `fa9525d`，可以查看本批之前的界面与功能。
- 计划`42a57f9`；后端工具`8983066`；公开语料提示`8daa0ab`；凭据边界和带符号金额修正`2d64f56`。
- 前端及根浏览器测试`d1d4e36`。前端由Antigravity实现，审查由主代理自己的子代理完成，最终后台独立验证后端1620、浏览器119、Node275及类型/构建通过。
- `checkpoint/v2-legal-tools-verified-20261024`指向本批最终验收记录提交，源码/构建指纹及证据见[验收](v2-legal-tools-acceptance-2026-10-24.md)。无数据库迁移，仍SQLite schema6 / PostgreSQL0010；保留本地演示数据库与附件，重启前有一致性备份。
- 恢复时先保全后续工作和数据，再从检查点建立独立分支查看；不要reset、覆盖数据库或以旧归档代替本批交付。未推送或部署。
