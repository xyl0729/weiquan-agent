# 按用途成稿 Implementation Plan

**Goal:** 用途实际决定文书结构及模型写法，替代仅按事实/请求润色的体验。

**Architecture:** AI 请求与模型 packet 增加 document_use / counterparty，保留原模型输出与守卫。组装器分用途渲染。前端只在 AI 提交新字段，保存与历史恢复继续使用现有成稿快照。

**Tech Stack:** FastAPI/Pydantic、Vue/TypeScript、pytest、Node、Playwright。

**Spec:** ../specs/2026-10-30-purposeful-document-design.md

- [x] 新增后端红测：新字段约束、用途接入 packet、无诉求前置提示、三种用途结构、接收部门/投诉对象隔离及金额承诺负例。
- [x] 最小实现 app/tools/ai_documents.py / app/providers/document_drafting.py，保持旧请求兼容及免费模板原样，运行文书接口/守卫回归。
- [x] 委派 Antigravity 更新 DocumentDraftTool.vue / api/tools.ts 与必要测试：用途选择、投诉对象、请求验证、脏状态与陈旧结果隔离、保存/恢复。
- [x] 独立代码审查；使用临时数据库以真实千问分别生成三种用途以及口语退款；核对最终正文而非只看 HTTP。
- [x] 构建后隔离浏览器验证用途提交、编辑下载、保存回原咨询，失败保留输入。备份用户数据库，重启本地预览；不提交或部署。
