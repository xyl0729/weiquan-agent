# 同轮重新生成设计与当前状态

## 语义

只重新尝试最新已降级答复的模型成文，不重跑事实提取，不增加用户消息或会话轮次。身份、事实、规则结论、法条、证据与处理步骤保持不变；成功仅替换reply.text/guidance.direct_answer/plan.summary及degraded、usage。正文不再按字符强制截断，避免删去法律条件。

## 授权与限制

POST /api/sessions/{session_id}/turns/{turn_id}/regenerate，返回ConsultResponse。local或注册身份可调用，注册身份沿用CSRF、隐私确认；试用不可调用此端点。必须属于当前owner、未过期、未删除、最新turn且degraded=true，并有保存的成文快照。

每轮最多2次，间隔至少30秒；已开始的请求拒绝并发claim。以随机claim token和事务CAS完成写入，新轮次到来后不得覆盖其内容。不会再次预留/扣减咨询quota，但真实模型usage仍记账。

## 私有快照

持久化response中增加_regeneration，包括已通过校验的GroundingPacket与原draft、尝试记录。存储层公开投影剔除该字段。历史API和ConsultResponse不包含它。升级前的降级记录没有快照，拒绝重生成，而不是凭当前配置重建不可信依据。

## 超时与失败

服务层asyncio.timeout强制应用总模型期限，不仅把timeout参数传给provider。失败保留原规则答复，取消释放claim并传播取消异常。模型结果必须通过身份、grounding与ConsultResponse校验。服务异常不伪造成文成功。

## 当前验证

主会话本地已运行20项服务/状态/SQLite/API定向测试通过，包括：同轮同ID、无重复消息、结论法条不变、再次失败保留原文、非最新与异主拒绝、删除冲突、取消记录、超时保护、法律条件不截断。
另行补充中的验证：真实SQLite并发、过期边界、注册权限/CSRF、Postgres存储契约/集成。不能将20项通过解释为完整交付。崩溃后的started claim恢复策略也需最终审查。

## 前端

client.regenerateTurn校验返回session/turn与请求一致；state.regenerateLatest只替换原位response，不增加用户消息，保留created_at。界面只有真正成功且degraded=false才提示重新生成完成。

## 2026-09-29 接续复验

同轮重新生成相关七个测试文件本次运行：70 passed、24 skipped、2 warnings。覆盖注册身份、Origin/CSRF、登录会话绑定、隐私确认、异主拒绝、私有快照公开投影、费用记账，以及服务/SQLite状态保护。24个跳过项都是没有配置 TEST_POSTGRES_URL 的实际 PostgreSQL 集成测试，不能据此认定 PostgreSQL 已完成验收。

中断恢复的5项边界测试已通过：started claim 超过180秒可标记 abandoned 后重新领取；旧 worker 不能凭旧 token 提交；已中断尝试仍计入每轮两次上限。该恢复不增加新用户消息或咨询配额扣减。
