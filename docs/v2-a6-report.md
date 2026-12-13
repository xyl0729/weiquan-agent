# v2 A6：民法典第703、721、734条租赁依据接入核验

日期：2026-09-29。范围：仅 A6，不代表 v2 整体交付完成。

## 结论与最小补丁

当前工作区在本任务开始前，`app/agent/grounding.py` 的
`general_basis_refs("general_rental", message)` 已有三条法条的条件选择，
`GENERAL_BASIS_REF_SET` 也已允许三条引用；通用检索链通过这些 ref 读取本地库。
因此没有重复接线，也没有将他人已有的未提交改动计作本任务新增。

真实缺口是**第734条只录了第一款**。本次从全国人大官方 Word 原文核验后补齐
第二款，同时同步本地 SQLite 正文和 FTS 索引，补充离线回归测试。

没有修改任何租赁 YAML：当前正式租赁 playbook 仅有 `deposit_deduction.yaml`，
解决押金正常损耗、实际损坏、欠费、提前退租等问题；其规则缺少本次三个问题的
独立事实条件，直接把三条加入 `legal_basis` 会被既有规则无条件引用。
第703条定义不是押金返还请求权依据，第721条也不能由泛称的“欠费”直接推出
欠租到期，第734条更不因出现退租押金就当然适用。不为覆盖率强行添加。

## 改动文件

| 文件 | 本次改动 |
|---|---|
| `data/seed_statutes.yaml` | 仅补全民法典第734条第二款；第703、721条及其他条目、来源、日期不变 |
| `data/statutes.db` | 本地被 Git 忽略的生成文件；事务更新第734条正文与对应 FTS 文档（rowid 52），不改其他行、ID 或 metadata |
| `tests/test_v2_rental_statutes.py` | 新增25个参数化测试用例，覆盖核验文本、条件召回、依据包/本地答复、FTS、去重及押金规则不变 |
| `docs/v2-a6-report.md` | 本报告，记录来源、验证及范围外遗留项 |

种子与数据库仍为97条。数据库更新前在授权临时目录保留了只读核验备份；
没有重建或覆盖其他法条。没有修改 frontend、API、pipeline、已有测试、包依赖、
`.env`，也没有读取或输出 `.env` 或任何密钥；未提交、推送或部署。

## 官方正文核验与来源

已先读交接、人工核验清单、租赁 playbook、种子以及检索/规则测试；
发现正文缺口后补读 `docs/npc-flk-api.md`。

1. 官方详情页：
   <https://flk.npc.gov.cn/detail?id=ff808081729d1efe01729d50b5c500bf>
2. 交接指定的详情 API：
   <https://flk.npc.gov.cn/law-search/search/flfgDetails?bbbs=ff808081729d1efe01729d50b5c500bf>
   返回法规名称“中华人民共和国民法典”、公布日期 `2020-05-28`、
   施行日期 `2021-01-01`、`sxx=3`。`content` 只有条号目录树，不能当正文。
3. 沿官网详情页公开使用的下载接口获取 Word 原文：
   <https://flk.npc.gov.cn/law-search/download/pc?format=docx&bbbs=ff808081729d1efe01729d50b5c500bf&fileId=>
   读取响应指向的官方文件，不保存或输出临时签名 URL。
4. Word 原文 SHA-256：
   `6926a597a66c5aad4803591ce9a51a8eebe847260f5ba2805210b608ded78353`。
   与 `docs/legal-data-verification-checklist.md` 2026-08-16核验记录一致。
5. 从 `word/document.xml` 提取相邻条号之间的完整段落：
   - 第703条、第721条与当前种子**逐字一致**，无需修改。
   - 第734条原第一款**逐字一致**，但缺少第二款，已补入：

   > 租赁期限届满，房屋承租人享有以同等条件优先承租的权利。

新测试中的三条完整期望正文也与本轮官方摘录逐字比较通过。
没有新增“第七百三十四条第二款”这一虚构独立条号。

## 每条法条的适用场景与边界

以下均为**保留并测试已有的 general_rental 条件选择**，不是新增裁决：

| 条文 | 已接入并验证的场景 | 相关性及限制 |
|---|---|---|
| 第703条 | 没签书面合同但交付房屋、持续付租；二房东/转租中租赁关系受到质疑 | 定义租赁合同，帮助核对使用收益与支付租金的关系；不单凭本条断言合同成立、转租合法或必然退押金 |
| 第721条 | 房东要求提前交租；交租时间未约定或不清楚 | 先按约定期限支付；补充规则须满足约定缺失/不明且依第510条仍不能确定等前提，不能把所有欠费判成欠租或改变约定期限 |
| 第734条 | 到期后继续居住、出租人此前未提异议；租期届满、房东仍出租而拒绝同等条件续租 | 第一款涉及原合同继续有效且租期不定期；第二款仅针对房屋承租人同等条件优先承租。补全文字不等于作出“必须续租”“不得涨租”或“拒租必然违法”的结论 |

测试使用真实 `infer_topic`、`general_basis_refs`、SQLite 检索、
`GroundingStatute` 和 `build_local_answer`，验证三条可进入一般依据及本地答复；
不调用模型或加载应用设置。仍使用 `basis_scope="general"` 和适用条件提示，
不生成正式裁决。额外验证单纯涨租、押金损耗、维修、甲醛和不能居住等既有依据
不被本次三条污染，非租赁主题也不追加三条。押金6组代表性规则结果和依据范围不变。

## TDD 与验证结果

### 1. 先复现缺口

在修改种子和数据库前运行：

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_v2_rental_statutes.py --tb=short
```

在校正新测试的 coverage_mode 枚举及既有危及健康/维修行为假设后，得到
**4 failed / 21 passed**。四个真实失败为：

- 第734条种子正文缺少第二款；
- 两个第734条场景虽已选中 ref，但强制召回的正文不完整；
- “房屋承租人同等条件优先承租”全文检索首位不是第734条。

随后才修改生产数据；相同测试变为 **25 passed**。

### 2. 相关回归

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_v2_rental_statutes.py tests/test_playbooks.py tests/test_rules.py tests/test_retrieval.py tests/test_grounding.py tests/test_ingest.py tests/test_verify_refs.py tests/test_topic_inference.py tests/test_expansion_fallback.py tests/test_statute_worklist.py --tb=short
```

结果：**171 passed**。

### 3. 独立落盘与数据校验

- 写入后立即重新读取内容；种子结构比较只有第734条一个条目变化。
- 97条种子所有字段与本地 SQLite 逐条相等；97条 FTS 文档也逐条相等。
- SQLite `PRAGMA integrity_check`：`ok`。
- `scripts.verify_refs.verify_refs`：无缺失引用；`assert_data_gate_ready` 通过。
- `evaluate_recall_at_5`：92个样本，91个完全命中，Recall@5
  **0.9891304347826086**，高于0.90门槛。
- 对补丁前数据库备份运行相同评测，结果与补丁后完全一致。原有漏召回为
  `renovation-02` 的 `民法典.第七百八十一条`，不是本次回归。
- `git diff --check` 通过（本任务范围）。未运行全项目/API/前端/模型测试，
  不将本报告中的171项通过解释为整体项目验收。

## 尚未解决／主会话集成提示

1. **旧记录需由主会话另行清理。** `app/agent/grounding.py` 的注释、
   `data/statute_wishlist.yaml` 和 `docs/npc-flk-api.md` 仍称第734条只含第一款。
   这些不在本次写范围，未修改。待录清单中的第二款独立项不会自动被整条补全
   标成已完成；本报告提供核验依据供主会话清理，勿再重复新增独立条号。
2. **没有扩展所有续租表达的触发词。** 实测“房东把房子租给别人，我享有同等条件
   优先承租权吗”仍只选第509条；包含“租期届满/不让续租”等既有触发词的对应
   场景则可选第734条且读到两款全文。本任务不能修改 grounding/路由，也不以
   往押金 YAML 硬塞第734条来伪装解决。后续如补纯优先承租表达，应由主会话
   扩展条件并保留租期届满、房屋租赁、同等条件等适用边界。
3. **全库基准存在原有装修样本缺口。** 上述 `renovation-02` 补丁前后相同，
   不属于租赁 A6，未调整。
4. **本地数据库是被忽略的生成文件。** 本次已实际同步；其他环境仍应按原有入库
   流程从修改后的 `data/seed_statutes.yaml` 生成，不依赖 Git 交付本机二进制。
