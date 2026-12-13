# v2 A6 后续集成清理报告

日期：2026-09-29。仅限本轮小范围集成清理，不代表 v2 整体交付完成。

## 依据与范围

已读取会话252摘要、docs/v2-a6-report.md 和 tests/test_v2_rental_statutes.py。
第734条两款的官方正文核验及入库已由 A6 完成；本轮沿用该报告的官方来源与
SHA-256 记录，没有重新下载、补写或重建正式法条库。

本轮仅修改以下六个文件：

- app/agent/grounding.py：只改734相关注释和三个触发词。
- data/statute_wishlist.yaml：更新734整条为完整两款已核验，移除第二款独立缺口条目。
- docs/statute-worklist.md：由现有 scripts/statute_worklist.py 重新生成。
- docs/npc-flk-api.md：清理部分录入的过时例子，关联A6核验记录及适用边界。
- tests/test_v2_rental_priority.py：新增16个测试用例。
- docs/v2-a6-followup-report.md：本报告。

## 最小修复及法律边界

原句“房东把房子租给别人，我享有同等条件优先承租权吗”已能在
 general_rental 下选择第五百零九条与第七百三十四条，并经真实检索进入一般依据包
及本地答复。新增精确短语为“优先承租”“优先租赁”“同等条件优先续租”。
保留原续住触发词、topic 门控、去重、适用提示和 basis_scope="general"；
不增加正式认定、不改变裁决。

第一款仍须核对租赁期限届满、继续使用及出租人未提异议；第二款仍须核对
租赁期限届满、房屋承租人、同等条件。引用不等于一定有权续租，不要求房东不得涨租。
单纯涨租、改租他人、优先交房租、泛称同等条件不新增734；商品等非租赁 topic
即使含新增词也不追加734。两类触发同时出现时只引用一次。

## TDD 与验证

1. 先写新测试，修改生产代码前运行：
   .venv/Scripts/python.exe -m pytest tests/test_v2_rental_priority.py -q
   结果：**6 failed / 10 passed**。四种精确问法及依据包缺734，另一个失败为
   wishlist 将“第七百三十四条第二款”误列待录。均为预期行为失败，无收集错误。
2. 最小修改后运行：
   .venv/Scripts/python.exe -m pytest tests/test_v2_rental_priority.py tests/test_v2_rental_statutes.py tests/test_grounding.py tests/test_statute_worklist.py -q
   结果：**89 passed**。
3. 执行既有脚本：
   .venv/Scripts/python.exe scripts/statute_worklist.py --output docs/statute-worklist.md
   结果：**待录入0条，已入库7条**。再次调用 load_wishlist、split_by_presence、render，
   与生成文档全文逐字比较通过；未手工编辑生成清单。
4. git diff --check 通过。相对本轮开始时的内存快照，grounding.py 的734注释和
   触发词块以外内容完全一致。data/seed_statutes.yaml 与 data/statutes.db 的
   SHA-256 前后一致。测试仅在临时目录构建隔离数据库，不写正式库。

## 未触碰范围

未编辑 frontend、pipeline、db模块、API、main、法条种子与正式数据库，也未修改
历史 HANDOFF 或他人的既有未提交部分。未读取 .env，未提交、推送或部署。
没有修改清单脚本的既有人工录入说明；该说明与接口文档的历史流程差异不属于本轮范围。
