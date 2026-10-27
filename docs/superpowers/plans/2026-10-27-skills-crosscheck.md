# 技能中心与多材料交叉核对 Implementation Plan

> **For agentic workers:** Use the existing implementation and review workflow task by task. Frontend implementation belongs to Antigravity CLI; native agents perform read-only reviews.

**Goal:** 交付可执行的技能中心及首个多材料交叉核对技能，同时让用户在本机看到 Antigravity 执行进度。

**Architecture:** 新增独立交叉核对协议与接口，复用现有材料清洗、供应商 transport、身份、隐私、额度和计费用法；不改旧审阅 API。报告引用服务端回填原文。技能目录只包含真实可用入口。

**Tech Stack:** FastAPI/Pydantic、现有 OpenAI 兼容供应商、Vue/TypeScript、标准库本地进度服务器。

**Spec:** 用户已批准继续上一轮 `docs/practical-feature-review-2026-10-27.md` 的技能中心与多材料核对方向；本文件细化首批交付范围。

## Global Constraints

- 不限消费／租房／劳动三类；按任务组织。无新依赖、数据库迁移、生产部署或自动对外提交。
- 沿用 DeepSeek、千问和用户当次自有 API；离线模型不得冒充 AI。默认模型及发布双模型门禁保持。
- 任意自然文本、不要求固定模板；2–3 份文本或 2–3 份已确认归属附件，两种方式互斥。总计 12000 字／500 非空段落，关注点最多500字。
- 结果只表明“待核对差异／相互印证线索／材料缺口”，不认定真伪、违法或应赔数额；不自动写入已确认事实。
- 每个发现必须定位真实原文；比较类至少引用两份不同材料。禁止模型自写引文、网址或法条。
- 切换案件、身份、模型、输入或关闭页面后旧请求结果不得回写；失败保留输入，明确未生成报告。
- CLI元数据进度只在127.0.0.1:8767开放；只展示工具名、步骤序号、状态和时间，不展示原始命令、输出、提示词、密钥或内部推理。中断后可恢复到Codeg可见的Antigravity独立任务会话，不重复启动另一CLI。主代理每5分钟查询一次。

## Task 1: 可见 Antigravity 执行

- [x] 新建 `scripts/run_antigravity_visible.py`：JSON事件白名单过滤、CLI子进程、回合状态、本机只读 HTTP。
- [x] 测试敏感字段不会进入进度API；CLI回合结束不等于产品验收。
- [x] Antigravity 首先生成忽略目录的本地进度页 HTML；中断前使用该服务，中断恢复后使用可见的Codeg独立任务。

## Task 2: 交叉核对后台

- [x] 新建 `app/providers/material_crosscheck.py`：输入包、结构化输出、跨来源引用／数值／引用边界校验及部分报告标识。
- [x] 在 DeepSeek 兼容 transport 增加 `crosscheck_materials`，Qwen／custom继承；fake明确拒绝。
- [x] 新建 `app/api/material_crosscheck.py`：`POST /api/tools/materials/crosscheck`，复用材料 API 的权限／额度／使用量边界；校验先于调用。返回服务端回填的引文。
- [x] `GET /api/skills` 提供5个实际入口：材料交叉核对、材料审阅、合同审查、文书起草、法规查询。
- [x] 失败测试→实现→正反向 API／transport／所有权／配额测试，独立只读审查。真实千问仅合成材料、有限调用；DeepSeek不做额外真实调用。

## Task 3: Antigravity 前端

- [x] 最左侧新增紧凑“技能”入口；中心提供搜索／分类和真实任务按钮，保持简洁现有风格。
- [x] 新技能工作区支持2–3个命名文本输入或已有确认附件，关注点、当前模型、明确开始按钮、加载／失败／取消／过期隔离。
- [x] 结果逐项展示两侧原文、来源和段号、待核对问题与建议，支持复制及TXT下载，部分报告清晰标记。
- [x] 复用既有工具入口和未保存保护；不增加虚假技能、无效按钮或自动付费请求。
- [x] 前端438项、类型检查与生产构建；主代理37项headless浏览器、2026项后端回归及本地更新已通过，完成交接文档。

Git留档使用本轮功能提交和原有 `checkpoint/before-skills-crosscheck-20261027` 恢复点；具体提交号见实际Git日志与最终交付说明。
