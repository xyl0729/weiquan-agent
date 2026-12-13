# 追问重复原建议：维修协议与零件处置

问题：用户补充“协议约定需我同意才能废弃”后，回答仍输出原有通用动作；再说明未同意后，也未推进处理。

根因：指导档案只看本轮文字，维修分支只接受 service_contract，unknown 主题漏掉该分支；动作来自固定档案，记入事实不等于改变动作。模型网络失败后的本地指导同样未传入前文。

本次修改：在正常与降级路径传入最近四轮同主题用户原话；unknown 下仅在有送修或维修方等上下文时使用送修档案，不改正式覆盖状态。补充授权条款后核对本次处置授权；明确未同意后改为书面异议、处置记录及补救方案。后续简短追问保留此前否认同意的原话。保留金额、证据、引用与责任认定校验。

验证：

- 新回归测试先复现两轮动作完全相同，以及网络失败后丢失未同意信息，再通过修复。
- `tests/test_repair_followup.py`、`test_guidance.py`、`test_grounding.py`、`test_pipeline.py`、`test_progression.py`、`test_whole_assistant_audit_regressions.py`：246 passed，1 条现有 TestClient 弃用警告。日志 `.tmp/followup-context-tests-20261029.log`。
- 真实 qwen3.8-max 隔离库测试：原始三轮均 HTTP 200、未降级，动作随协议与未同意信息改变；之后一次简短追问遇到 provider_network，未视为成功；补齐备用路径后再次真实追问成功，返回按本案事实组织的沟通文字及书面异议动作。结果 `.tmp/followup-context-live-20261029/turn-5.json`。成功调用合计 34472 tokens，未返回费用估算，不宣称零费用。
- 用户原库在启动前备份至 `.tmp/followup-backup-20261029/095100/app.db`，quick_check=ok，17 条 turn；自动化模型测试只写隔离测试库。

范围限制：这次验收针对截图中的送修多轮链路与其降级路径，不代表所有纠纷的追问都已完成个性化处理。前端未改，旧历史答复不自动重写，旧前端的 27B 固定标签仍可能与实际 Max 不同。未提交或部署。
