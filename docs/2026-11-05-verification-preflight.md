# 冻结验收准备：空正文、预算及记录补齐

2026-11-05。**阶段工程修复保留，整体未验收，法律专业验收未完成。** 本轮没有新模型请求，未读取测试密钥；不修改业务源代码或用户数据，仅新增计划、报告和临时验收记录工具。

## 结论及证据

旧第10次请求的空正文只能确认：HTTP200、completion_tokens=2400、reasoning_tokens=2400、text_tokens=0，正文为空。输入3309、总5709。原捕获没有完整供应商响应或finish_reason，终止原因现在无法恢复；**不能将其补写成length，也不能确定过滤、服务端异常等其他可能原因已排除。**

原脚本 `C:\Users\aill\AppData\Local\Temp\weiquan-delivery-fixes-fqkaf99q\bounded_new_generation.py` 直接使用httpx请求，把两个案例合在results数组中，设置max_tokens=2400，绕过QwenProvider请求准备。它不是网站正常生成、审核、公开响应的验收。

| 实际准备路径 | 输出预算 | thinking控制 | 证据 |
| --- | ---: | --- | --- |
| 旧直接请求 | 2400 | 没有enable_thinking字段 | 原请求/脚本 |
| 网站Qwen抽取、咨询成文 | 8192 | enable_thinking=false | 冻结provider纯内存prepare验证 |
| 独立内容审核 | 8000 | enable_thinking=false | 同上；content_review.review_payload |
| 材料比较生成/修稿 | 6144 | enable_thinking=false | 同上；crosscheck_materials |

该配置差异可能影响空正文，**尚未有新真实请求证明其就是全部原因**，也尚未证明上游遵循关闭推理参数。

源码默认单次时限45秒、总时限60秒。旧bounded_live脚本覆盖为60/90秒，不能以旧成功代表默认配置成功；`app/config.py`注释还写每轮抽取＋成文两次，但现在审核及修稿会增加调用。实际超时控制与时间消耗须留证判断，本轮不为达标增大时限。

`app/providers/deepseek.py::_parse_response` 和 `UsageInfo` 仅保留汇总token，未保留finish_reason和细分。修补位置选在**验收传输记录层**，不改变冻结生产响应schema或业务校验。生产常态遥测仍只有汇总，这是本轮明确保留的限制。

## 记录器和本地自检

临时目录：`C:\Users\aill\AppData\Local\Temp\weiquan-verification-preflight-ss_p71cr`。

- `response_recorder.py`：捕获prepare后的请求；记录case/操作/序号、预算、thinking、时限、HTTP、耗时、request_id、完整usage、每个choice的finish_reason和正文存在情况。供应商原始响应字节原样保存并校验哈希，必要时分片，禁止将正文手修成成功结果。
- 缺失reasoning/text/total计数保留null，不用0或completion减reasoning推算。原第10次补档在 `old-empty-diagnostic.json`，finish_reason=null，来源明确为未记录。
- 默认调用预算0；记录器无凭证读取和网络运行入口。失败/超时先计一次，未确定用量即停；空正文、length或过滤会阻止后续自动请求。试验停止导致未完成的修稿须单独标注，不能全部归因为网站业务缺陷。
- 单文件256KiB、目录2MiB限额；请求前预留空间，原始响应分片。极端超大响应无法完整写入时停止并报告证据缺失，不做静默截断后声称原样保留。预算预留使用本地估算，不是计费上界保证。

执行 `check_preflight.py`，使用httpx.MockTransport，禁止外网socket；仅放行Windows事件循环必需的回环连接。验证了预算默认阻挡、准备后参数、空正文及不同finish_reason、字段缺失、非JSON、原字节一致性、超时计数和后续停止。结果文件：`preflight-result.json`。首次自检被Windows事件循环回环连接拦住，修正仅在测试工具，重跑通过。

这只证明验收记录工具可工作，**不是法律内容验证，也不是新真实供应商验收**。不将本地fixture的length赋给旧实际响应。

## 冻结与既有用量

- 331个业务/数据文件逐项哈希与前轮冻结清单相符，无变更。清单SHA256：`bb60f92637ee04687c8f1a123d5ad74a5f93dc24f0c3ba8c70af888c6c18718f`。
- 旧预算ledger仍为10次、57,004总token；本轮新调用0。
- 9份原始证据已复制并逐字节校验，共62,513字节；未复制整个数据库或个人截图。临时工具与证据总量最终见 `artifact-inventory.json`。前轮pytest较大临时DB仍在，不将本轮小资料目录说成全部历史测试空间。

## 下一步及未解决项

最小方案：**最多14次请求，11次正常路径＋3次共享修稿/审核余量，累计160,000总token停止线**。唯一模型为千问测试路由deepseek-v4.1-flash。具体输入、顺序、停止条件、保存导出核对步骤见 `docs/superpowers/plans/2026-11-05-frozen-live-verification.md`。用户明确新预算及可用测试额度前，不执行。

专业资料见 `docs/2026-11-05-legal-review-pack.md` 与临时目录 `review-pack-index.json`：原始输入、完整旧API答案、引用、明确待测的新结果，以及17项逐争点审查表。旧实际答案中的培训边界、调减路径、维修503和物流环节误判均已定位，不能把旧版观察充作当前冻结版复测结果。

尚未完成：新真实生成/审核/必要修稿、最终内容逐项验收、冻结版实际保存导出、默认时限的真实表现、上游thinking参数行为、材料关系保护的实际误拒率及错放率、官方现行效力复核和法律专业人员书面意见。没有实际发生的修稿分支及高风险文书专业审查，不以其他通过项替代。
