# 独立法律工具本地验收

本批本地验收完成：后端1620、完整浏览器119、Node275项通过，类型检查与构建通过。起点 `fa9525d`，改动前恢复分支 `checkpoint/v2-before-legal-tools-20261024`。后端 `8983066`、公开语料提示 `8daa0ab`、审查修正 `2d64f56`，前端及根浏览器测试 `d1d4e36`。计划及固定接口见[实施计划](v2-legal-tools-plan-2026-10-24.md)。本批没有部署或真实模型调用。

## 功能与边界

法规查询读取现有本地语料，支持原文关键词、精确法律分类和分页，返回条号、正文、生效日期和官方出处。它不是全国完整实时法规搜索。数据库缺失不会自动创建空库，返回脱敏503；检索参数及SQL通配符均按字面处理。

材料审阅接受粘贴文字，或当前用户已核对确认的1至3份材料。结果包括原文段落、明确日期/金额、需核对条款线索和待填写证明事项的证据目录。不推断金额角色、条款效力、法律后果或胜负；不伪造PDF页码。上限合计12000字、500个非空段落，超限拒绝且不截断。绑定到案件的材料可只读审阅，不重新绑定或改写。

文书起草是要素式个人草稿，提供退款申请、催款通知、情况说明三种类型；只取用户填写内容，缺项显式标记。不是起诉状、律师函或自动法律判断，不自动发出。新独立工具不保存草稿，需下载保留；既有案件协商文书的持久化草稿继续保留。

这些接口不调用模型，不新增咨询轮次、不更改原案情、材料状态或模型额度。私人POST复用登录和CSRF校验；法规GET公开只读。无数据库迁移，SQLite仍为schema6，PostgreSQL head仍为20261024_0010。

## 已验证后端

- 新接口先验证404，日志 `.tmp/v2-tools-red.log`；分页大整数边界先验证失败再修复，`.tmp/v2-tools-offset-red.log`。
- 原35项新增目标测试全部通过：`.tmp/v2-tools-target-final2.xml` / `.log`。
- 公开语料提示不泄漏内部维护文档路径，先验证失败再修复：`.tmp/v2-tools-public-warning-red.log`。
- 主代理自己的只读审查子代理发现中文紧邻凭据漏检、金额线索遗漏负号，两项均先复现失败再修正；补丁 `2d64f56`，红测试见 `.tmp/v2-tools-review-red.log`、`.tmp/v2-tools-signed-currency-red.log`。修复后子代理复审通过。
- 最新42项目标测试通过，19.36秒：`.tmp/v2-tools-review-target-final.xml` / `.log`。
- 最新完整后端1620项通过，0失败、错误、跳过，2条既有弃用警告，208.28秒；使用隔离PostgreSQL运行并正常停止：`.tmp/v2-tools-review-backend-full.xml` / `.log`。此前1613项结果是修复前快照。
- 最新后端源码与顶层测试234个Python文件指纹 `.tmp/v2-tools-review-backend-fingerprint.json` 用于最终核对。
- 后端暂存扫描 `.tmp/v2-tools-backend-gitleaks.json` 无凭据发现。
- 审查修复暂存扫描 `.tmp/v2-tools-review-staged-scan.json` 无凭据发现。

## 前端与本地预览

前端由Antigravity实现，最左52px功能栏内为42×44px按钮，旁边保留咨询记录；工具页隐藏案件资料栏，原咨询保留左右拖宽、资料收起与紧凑输入。移动端使用顶部工具入口及工具标签，不挤压正文。法规范围提示精简，材料可查看原文，文书可选要素折叠。没有读取或提交秘密，未执行真实供应商调用、推送或部署。

首版由Antigravity实现，主代理独立验证Node270项、类型及构建通过；独立真实HTTP浏览器检查22项中19通过、3失败（窄导航按钮样式覆盖、多材料并行确认丢响应、拖宽预算漏算新增导航栏），日志 `.tmp/v2-tools-browser-root2.xml` / `.log`。这不是最终通过结果。自己的审查子代理另复现生成期间切换身份导致文书永久忙碌、切换模板旧响应覆盖；后者由延迟Promise复现，前者亦有真实浏览器红测试 `.tmp/v2-tools-document-identity-red.log`。全部交由Antigravity修正，主代理维护根测试并复验。

已按用户要求在Chrome打开首版桌面预览。用户随后要求主代理不再直接操控电脑，后续采用后台独立浏览器回归；若需要可见页面操作，交由Antigravity执行。前端实现限Antigravity，代码审查由主代理自己的子代理负责。

修正后主代理独立验证：Node275项通过（`.tmp/v2-tools-root-node-final.log`），类型及构建通过（`.tmp/v2-tools-root-build-final.log`）；独立工具18项及既有布局5项，合计23项后台浏览器通过，86.34秒（`.tmp/v2-tools-browser-target-final.xml` / `.log`）。涵盖1440/390/324布局、真实检索/上传审阅/下载、草稿保护、离开继续原动作、晚上传作废、并行确认、身份切换和拖宽持久化。自己的子代理对文书/材料及宽度计算复审通过，主代理核对三文件哈希一致；原23项通过后还恢复两处标题占位过滤条件的误改，随后使用恢复后的源码重新构建并执行下列完整验收。

最终恢复后的源码重新冻结、构建并由主代理独立验证：

- Node275项通过，0失败/跳过，32.17秒：`.tmp/v2-tools-root-node-frozen.log`。子任务报告的280项未作为验收计数。
- 类型与生产构建通过：`.tmp/v2-tools-root-build-frozen.log`。
- 完整后台浏览器119项通过，0失败/错误/跳过，3条既有弃用警告，492.01秒：`.tmp/v2-tools-browser-full-frozen.xml` / `.log`。覆盖原101项及本批18项，包含旧咨询/追问、材料、登录/隐私、模型菜单、历史、协商草稿、键盘/IME及拖宽。
- 前端源码/Node测试/构建/根浏览器测试150个文件指纹 `.tmp/v2-tools-frontend-frozen-fingerprint.json`，完整测试后与后端234文件指纹一起核对，均0变化。
- 暂存凭据扫描 `.tmp/v2-tools-frontend-staged-scan.json` 0发现，提交差异检查通过。完整提交范围扫描见 `.tmp/v2-tools-final-range-scan.json`。
- 自己的审查子代理最终审查App/CSS其余diff，未发现新P1/P2；两处历史占位判断已由Antigravity恢复，主代理确认误改diff消失。
- README首页图更新为最终后台测试生成的1440×900真实页面截图，来源 `.tmp/v2-tools-browser-verified/feature-rail-1440.png`，不包含用户案情。

本地预览保留原schema6数据库及附件；受控重启前使用SQLite backup API生成一致性备份 `.tmp/v2-ui-demo/app-before-tools-preview-20261024-220840.db`，integrity_check为ok，SHA256为 `764a3623047ecb56fbe79b93fcd04d5dfd950cb5132cf54ab2d1bbf3f741105e`。证明 `.tmp/v2-tools-preview-backup.json`。重启后127.0.0.1:8000的存活、就绪、静态资源和三工具真实接口均200；没有发送咨询或供应商请求。最终构建已更新到该本地预览，旧标签页需刷新；最终静态文件与就绪证明见 `.tmp/v2-tools-preview-final.json`。完整本地验收不替代Linux镜像、生产邮件/CAPTCHA/OSS、异机恢复和真实供应商稳定性验收。
