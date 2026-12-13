# 材料线索入库与案件表格导出

用户授权自行查找实用功能并继续增加。本批打通材料审阅到已有工作台的录入，并补充结构化交接输出；沿用白底墨蓝样式，不增加侧导航。

## 材料线索加入当前案件

材料审阅结果增加“加入当前案件”。仅已登录/本地身份且有当前案件时可用；无案件明确引导先开始咨询。弹窗显示目标案件标题、来源和原文段落，证据/日期候选默认均不选，用户勾选并可编辑标题/备注后确认，才使用现有GET/PUT workbench保存。日期只是待核对线索，confirmed=false，不写入咨询事实或法定期限。最多3条来源证据和30条去重日期候选，超限/截断有提示。

新建独立helper/composable（建议materialWorkbenchImport.ts），保留证据/提醒/时间线/主张/文书版本，不静默覆盖。GET baseline时捕获revision与latest_turn_id，PUT保留CAS；409保留选择与输入，用户可重新读取基线再确认。数量限制先检查，失败不部分写入。同一预览不得重复保存；保存成功后本次审阅禁用重复导入。

附件归属从当前案件GET session的各turn.response.attachments和GET attachment交叉核对。已bound且属于当前案件才可设置attachment_id；bound其他案件拒绝导入。confirmed但未发送的材料只创建文字记录，attachment_id=null，明确告知不关联原件；不自动绑定/发送附件。段落编号不是PDF页码。粘贴文本同样只作个人笔记。改输入/删材料/重审/清空/切案件/身份/卸载使迟到响应失效；保存前后都核对上下文，错误与finally也要隔离。所有文本与选项按最大长度校验，XML/HTML只作文本显示。

## 案件表格ZIP

后端新增只读GET `/api/sessions/{sid}/workbench/tables.zip`，参数`expected_latest_turn_id:UUID`、`expected_revision:int>=0`均必填，`redact:bool=true`。沿用require_read_principal、owner/sid权限，服务read当前工作台后比较两种版本，不同返回409。不写数据、不调用模型。返回application/zip与安全ASCII文件名`weiquan-tables-{sid}.zip`、no-store。

ZIP固定4个文件：证据台账.csv、事件时间线.csv、主张证据关联.csv、使用说明.txt。CSV为UTF-8 BOM、标准引号和CRLF；支持/反驳/相关、本人核对状态为中文，日期为空保留。证据用导出序号关联，主张无证据也保留一行。缺失材料原件不打包；未发送材料/全部对话/文书正文均不额外泄露。默认隐藏常见手机号/身份证号/邮箱，可沿用交接页隐私checkbox显式关闭。README说明范围、版本、核对状态与脱敏局限。

对所有文本单元格防CSV公式注入（前置空白/BOM后=,+,-,@及前置制表/回车换行均加单引号），只改变导出显示，不改数据库。逗号、换行、双引号保真。表格只导出已保存记录；有未保存编辑时禁用并说明。前端独立api/workbench-export.ts与composable，不扩张原1400行composable。切案件/身份/轮次/版本/脱敏选项/dirty或关闭时取消迟到下载；校验ZIP MIME/签名/体积，安全filename并释放Blob URL。

## 实施和验收

根代理先写后端失败测试，再实现纯CSV/ZIP服务和现有API路由；Antigravity只做两个独立前端子任务。测试覆盖特殊字符、公式注入、默认/关闭脱敏、空记录、无关联主张、冲突/权限/不变性，真实PG读路径，Node和实际HTTP无头导入/下载/迟到响应/三宽度回归。只使用隔离fake服务，无真实模型费用。Git恢复点已建立，主目录只在验证后快进、本地备份后启动，线上仍交Zcode部署。无DDL或JSON数据结构升级。

CSV边界参考：[OWASP CSV Injection](https://community.owasp.org/attacks/CSV_Injection)。除ASCII公式起始符外也处理全角变体与前置Unicode空白，所有字段使用双引号并转义内部引号。README说明CSV另存重开和不同软件的转义差异，不宣称其能保证所有下游编辑场景安全；原始库内容不改。
