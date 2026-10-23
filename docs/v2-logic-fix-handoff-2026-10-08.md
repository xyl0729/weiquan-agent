# 普通会话接续说明（2026-10-08）

## 接续后的状态入口
会话250／295已接续。2026-10-10共享事实保护、主题隔离、金额语义、IME与手机试用资料修复完成本地重新验收：pytest1358通过、前端152通过，类型检查／构建通过。当前成果及边界以[逻辑修复计划](v2-logic-repair-plan-2026-10-08.md)及[2026-10-08验收记录](v2-acceptance-2026-10-08.md)为准。原始问题、基线失败与约束保留如下，不再按历史“尚未修复”描述重复覆盖代码；未部署，未把模拟模型测试称为生产验收。

## 原始交接时的状态（历史记录）
本项目尚未完成重新验收。旧的“本地非部署范围已完成”和1181测试通过结论先于用户实际发现的逻辑错误，不能视为当前交付依据。当前会话错误设置的目标预算反复中断工作；接续时按普通开发任务执行，不要创建目标或调用目标工具。

## 项目与约束
- 工作目录：D:\agent development\weiquan-agent，分支 feat/v2-vue-frontend。
- 保留所有已修改、未跟踪文件；不reset/stash、不提交推送、不部署、不删除数据、不读或打印.env。
- 前端实现仍交给Antigravity（delegate_to_agent），后端主代理负责，用户允许非前端子代理。
- 保留已认可白底墨蓝界面与现有隐私、恢复、附件批量校验和semanticContext逻辑，不推翻页面。

## 最先处理的真实缺陷
1. 输入“租房子甲醛味道太重了”进入deposit_deduction并追问押金，明显错误。
2. “押金总额是2000元?”被直接保存为事实，应区分询问、假设与明确陈述，不应一刀切丢弃“押金2000元，能退吗？”里的真实陈述。
3. 领域名词（公司、工资、租房、装修、退款）不足以进入具体正式流程。
4. 明确否认某主题、切换话题后不能因模型高置信度或旧会话场景强行套回。

## 已有代码与测试
- tests/test_topic_reliability_matrix.py：子代理已写105项矩阵，最近报告27failed/78passed；主代理尚未修复这些红例，须自行重跑。
- app/providers/fake.py：宽泛关键词返回0.99置信度；_classify优先无条件返回current_scenario_id；金额按出现顺序抽取。尚未修复。
- app/agent/routing.py：candidate_score=0仍通过semantic_confident接受正式分类；明确否认未阻止该旁路。
- 不要用“零关键词一律拒绝”粗暴替代语义分类：现有test_high_confidence_semantic_formal_candidate_survives_zero_keywords是需要保留的真实同义表述正例。
- app/agent/pipeline.py：初始收集时已有playbook会强制覆盖路由；有历史plan直接走continue_case；需检查两条多轮路径。
- frontend/src/live/composerKeyboard.ts和frontend/tests/composer-keyboard.test.mjs已存在，Antigravity任务294结束，但未独立验收App.vue接线、测试或真实浏览器。
- 原计划事实保护模块app/agent/fact_assertions.py和tests/test_fact_assertions.py在最后检查时不存在；不要以为已实现。

## 验证
先复现红例再小范围修复，覆盖甲醛原例、疑问/假设/否定、正常押金正例、九类正式/16类指导、错误高置信候选、紧急优先、多轮纠正。
PowerShell命令：.\.venv\Scripts\python.exe -m pytest tests/test_topic_reliability_matrix.py --disable-socket --allow-hosts=127.0.0.1,localhost,::1 -q --tb=short
Windows asyncio需要上面的loopback allow-hosts，避免假失败。
前端运行node测试与npm run build；补Enter、Shift+Enter、中文IME、不重复提交真实浏览器用例。
最终跑后端、前端、Postgres及e2e，更新交付文档与验收说明；不能宣称任意自然语言100%正确。

## 环境注意
预览使用scripts/serve_v2_demo.py，保留.tmp/v2-ui-demo/app.db。不要用会清数据的serve_isolated_fake.py当用户预览。
重启只核实并停止本项目拥有的进程，不杀全部python。
中文写Python补丁请Set-Content -Encoding UTF8后执行，避免PowerShell管道编码破坏中文。
旧的.tmp/v2-final-source-manifest.json和验收计数在变更后必须刷新，不能盲跑硬编码1181的旧finalize脚本。
