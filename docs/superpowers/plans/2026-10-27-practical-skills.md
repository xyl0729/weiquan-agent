# 四项实务技能 Implementation Plan

**Goal:** 在现有技能中心新增时间线、争议焦点、证据缺口与对方答复分析四个真实AI工作流。

**Architecture:** 四种独立结构化结果共用权限、材料清洗、引用校验和供应商传输；所有引文服务端回填。前端由Antigravity实现，后端主代理实现，原有案件记录只读。

**Tech Stack:** FastAPI/Pydantic、Vue/TypeScript，沿用现有依赖。

**Spec:** `docs/skills-expansion-design-2026-10-27.md`。用户已授权继续添加实用技能，按推荐的四项先做；图标方向以最新“保留原形仅换暖灰砖橙”要求为准。

## Global Constraints

- 不部署，不自动修改案件，不自动发送文书；恢复点为 `checkpoint/before-more-skills-icon-20261027`。
- 1–3份命名文本或归属已确认附件互斥，总12000字/500非空段落，关注点500字。
- 对方答复分析必须由用户指定对方回复来源，不由模型猜测发言人。每项真实引用，数值只来自该项原文，不推算法律期限或胜负。
- 沿用DeepSeek/千问/用户API、隐私/CSRF/配额/共享日调用预算和usage；不新增依赖。DeepSeek不做真实调用。
- 前端保持现有布局，身份/案件/模型/输入变化和卸载阻止旧结果回填；失败保留输入；隐藏模式仍纳入未保存保护。

## Task 1: 独立结构与验证

- [x] 先写 `tests/test_practical_skills.py` 验证四个结果结构、原文定位、错误类型/虚构数值/来源/对方身份与坏JSON。
- [x] 新建 `app/providers/practical_skills.py`：四种任务结果模型、输入包、任务提示、数值/引用校验、服务端原文装配。
- [x] 在provider协议、DeepSeek兼容实现与fake增加`analyze_skill`；Qwen/custom继承，一次有界JSON调用，失败携带实测usage。

## Task 2: 真实接口与预算

- [x] 新建 `app/api/practical_skills.py`，`POST /api/skills/analyze` 支持四种skill_id；复用附件归属、共享材料预算与额度逻辑。
- [x] 扩展技能目录至9项，追加四项，既有5项保留，统一前后端ID。
- [x] API验证先于预算/调用；确认附件、权限、隐私、CSRF、错误预算释放、BYOK隔离测试。

## Task 3: Antigravity工作区

- [x] 新增公共技能工作区，四种输入/结果各自有明确用途；支持1–3文本和已确认附件，对方答复来源单选。
- [x] 接技能目录搜索、分类、未保存保护和全局模型；复制/TXT、错误反馈和代际保护完整。
- [x] Node行为测试、类型检查、构建，主代理最终独立浏览器验收桌面和窄屏，保留旧交叉核对/材料/文书回归。

## Task 4: 交付

- [x] 原图标形状不变仅暖灰/砖橙局部配色，favicon同步；不改全局主题。
- [x] 后端回归、只读审查、必要的合成Qwen真实请求，更新本地隔离构建。
- [x] 更新交接文档，Git留档，不部署线上。
