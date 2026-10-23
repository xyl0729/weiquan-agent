# Git 恢复检查点

用户于2026-10-23明确要求先保存Git检查点，再继续完善。此前“不提交”的约束已被这一指令替代；推送和服务器部署仍未授权。

| 检查点 | Git提交／分支 | 内容 |
|---|---|---|
| 本轮改动前的已验证版本 | `7f0e35f7ce593c834ec4148f72c47b9239340c8a`；`checkpoint/v2-before-production-20261023` | 2026-10-13验证过的509份受控源码，包含此前未跟踪的Vue实现、测试与文档；当时1387项pytest与152项Node通过 |
| 本轮初始进行中快照 | `e3c7538de5d6662482479ec5f48abb5647e7e32f` | API缓存保护、依赖安全下限、回归测试及Antigravity设计提案；快照本身不代表最终验收通过 |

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
