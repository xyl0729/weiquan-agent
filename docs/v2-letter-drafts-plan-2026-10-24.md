# 协商文书草稿实现计划

> For agentic workers: use executing-plans; frontend is explicitly delegated to Google Antigravity through codeg-mcp. Root owns backend and independent acceptance.

**Goal:** 把现有协商文字变成可保存、核对、预览、复制和下载的个人草稿，避免新案情误用旧稿。

**Architecture:** 原方案保持只读，按owner/session/plan保存一份独立用户草稿，CAS防覆盖；新方案单独起稿，保存过的历史草稿可只读查看。纯文本下载不调用模型，也不发送给第三方。

**Tech Stack:** FastAPI/Pydantic，SQLite schema6、PostgreSQL迁移`20261024_0010`，Vue3/TypeScript，Node与Playwright。

## 设计选择与范围

比较了仅浏览器暂存（刷新容易丢失）、覆盖原协商方案（混淆用户编辑与分析结论）、独立持久化草稿。本批选择第三种，符合案件管理的连续使用方式。用户已授权自主补齐实用功能并要求先Git，保留白底墨蓝与可拖动宽度；不再请求重复设计批准。

只做协商沟通草稿，不宣称是律师函/起诉状或自动程序文书。正文种子直接来自当前适用方案的communication_text，发送前核对事项来自communication_guide.required_before_send；不补写身份、日期或新法律结论。显示原文与个人编辑区别。保存不改变事实、原建议、轮次、留存时间或额度。

## 数据与接口

`case_letter_drafts`：owner_id/session_id/plan_turn_id复合主键，title(1..80)、body(1..12000)、revision>=1、updated_at；复合FK限制在同用户同案件方案，删除级联。SQLite IMMEDIATE与PG案件行锁内重新比较最新turn及草稿revision。schema5升级保持已有记录；PG head从0009升到0010。

GET `/api/sessions/{sid}/letter?plan_turn_id=可选UUID`：认证、所有权与留存期检查、no-store。默认选当前适用方案；指定历史时必须存在该案件保存过的草稿。返回：

```
{session_id,latest_turn_id,active_plan_turn_id:null|UUID,plan_turn_id:null|UUID,
 is_current:boolean,unavailable_reason:null|string,source_text:null|string,
 required_before_send:string[],draft:null|{title,body,revision,updated_at:null|ISO},
 saved_drafts:[{plan_turn_id,title,revision,updated_at:ISO,is_current:boolean}]}
```

当前方案未保存时draft为种子，title=协商沟通函，revision0，updated_at=null；历史草稿只读并明确标记未按新案情核对。无当前方案且未选择历史时draft=null，给出原因。saved_drafts只返回最近100份元数据，不混入别的案件或用户。历史正文只在用户选择后读取。

PATCH同一路径，CSRF与所有权检查：`{expected_latest_turn_id,plan_turn_id,expected_revision,title,body}`，所有字段必填且严格类型；标题去首尾空白，正文规范换行，拒绝空白全文、控制字符和疑似访问凭据。只允许当前适用方案，旧案情/修订409。返回相同GET结构。成功后不做影响保存成功状态的二次请求。

## 前端

案件资料面板新增紧凑“协商文书”入口，桌面和移动抽屉均可用，不能挤坏旧动作区。Modal编辑标题/正文，显示方案原文与核对事项；可切换最近保存草稿，历史只读并明确提示。显式保存，失败/409保留可见编辑；加载失败可重试，不误显示无文书。

纯文本预览，不使用v-html或富文本。复制/下载使用当前明确可见的编辑内容；未保存内容明确标识。下载生成安全UUID文件名`.txt`，加固定“协商草稿，发送前请核对”说明，历史稿加“历史草稿，尚未按新案情核对”；不包含待发材料、原文件或凭据。Blob URL释放，打开不自动下载。

关闭/切换所选草稿时有未保存编辑则在同弹窗明确选择继续编辑或放弃修改；放弃后恢复服务端值再关闭/切换。账户/案件/当前轮次/方案与请求序号隔离，同步清空敏感状态，迟到响应不可回填。GET默认与历史选择应区分请求序号；历史不能保存到当前方案。任何操作不碰咨询草稿/材料，不调用模型。

## 执行与验收

- [x] Git与schema5一致性备份，原dirty环境模板/本地脚本不动。
- [x] 后端先红测，覆盖种子/保存/重开/历史只读、事实更正与新方案、所有权/CSRF/过期/删除、输入限制、原子竞争与锁内最新轮次检查、schema5升级及PG迁移；全后端含真实隔离PG1558项通过。
- [x] 后端与迁移实现；Antigravity实现前端（仅frontend/src及自己的Node测试），根代理不以其报告代替验收。
- [x] 根代理Node隔离、类型/构建及真实HTTP桌面/390/324验证保存、重开、历史、关闭放弃、复制/下载、错误/冲突与草稿材料隔离；完整后端含真实隔离PG、完整浏览器回归。
- [x] 冻结源码/构建，秘密扫描后分模块本地提交，更新README/验收/回退说明，重启本地预览并核查；不推送、不部署、不请求付费模型。
