# 2026-10-02 真实模型冒烟复核

仅合成案例、隔离数据库、官方HTTPS端点、无自动重试，不输出凭据或真实用户材料。

首次调用前因测试脚本使用不支持的deployment_mode=development触发owner校验，未发生HTTP请求。已改为local并补回归。此处是测试脚本错误，不是模型失败。

有效运行证据：`.tmp/v2-smoke/run-27d3ofxo/summary.json`。

| 场景 | 结果 |
|---|---|
| 押金 | extract_facts与compose_grounded_answer均成功；degraded=false；formal/initial_plan；7条引用与数据库一致；成文成功 |
| 加班 | extract_facts成功；compose_grounded_answer返回provider_invalid_output；HTTP200不代表有效成文；degraded=true保留规则方案；10条引用一致 |
| 甲醛 | 发生失败后停止支出策略，未执行 |

尚未定位加班输出具体违反哪项结构/安全限制；只凭provider_invalid_output不能归因。后续应为provider校验增加不含原始内容的诊断测试，定位后再做一次受控复验，禁止为了过测试删掉事实/金额/法律条件校验。当前不能宣称三场景真实模型测试完成。

## 2026-10-02 后续定位与复验（覆盖前述未通过状态）

### 根因与修复

新增仅白名单类别的校验诊断，不输出原始回答、请求标识、凭据或验证错误输入。加班失败定位为 `schema_used_statute_ids_too_long`：依据包允许12条，结果模型只允许8条，而该案例有10条。仅提示模型少列引用仍偶发失败，因此统一成文引用上限到依据包的12条，并保留完整包内集合校验；12条可通过、13条拒绝、包外引用拒绝，均有回归。未放宽事实、数字、结论或法条真实性检查。

成文请求新增从Schema提取的output_limits，避免接口约束只存在于解析端。甲醛原输入只有“身体不适”，脚本却断言必须急救，现将其契约改为既有路由规定的一般指导；新增测试确认“呼吸困难、需要急救”仍触发urgent_medical。生产风险路由没有改动。

### 有效最终运行

证据：`.tmp/v2-smoke/run-t12ovx57/summary.json`，`all_successful=true`，总耗时10.765秒，无自动重试。

| 场景 | 实际结果 | 引用 |
|---|---|---|
| 押金 | 真实提取与成文成功，formal/initial_plan，无降级 | 7条，来源一致 |
| 加班 | 真实提取与成文成功，formal/initial_plan，无降级 | 10条，来源一致 |
| 甲醛 | 真实提取与成文成功，unverified_guidance，无降级；不夸大为确证甲醛或急救诊断 | 2条，来源一致 |

这是一次受控合成案例通过，不承诺模型稳定性百分之百；此前失败记录保留。保留安全降级和同轮重生成功能。
