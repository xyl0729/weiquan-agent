# v2 接续验收记录 · 2026-09-29

## 当前结论

接续会话 242 / 243。保留现有 feat/v2-vue-frontend 分支和全部未提交修改。前端返工已落盘，类型检查、构建和本轮回归通过；**尚未完成 1440×900 / 390×844 的逐页截图验收，不应标记 3a 已通过，也未进入 3b。**

## 本轮修改

- app/rendering/communication.py：正文只包含事项、已有事实和处理请求；不再把规则判断、第三人称分析塞入发给对方的信。判断仍保留在方案中，未修改 grounding 校验。
- app/agent/guidance.py：未知主题不再写成“与‘你描述的这件事’相关”；保留一般/紧急指导的区别。
- app/agent/routing.py 和三个场景 YAML：用户提示与限制说明去除 Playbook 等内部用词。
- frontend/src/preview/fixtures/ 下六份 JSON：同步文案，保持现有场景、摘要、事实和接口字段；communication_text 与 communication_guide.message 保持一致。
- CaseView.vue：进度预览顶部改为“生成中”，不再套用就绪状态。
- AssistantTurn.vue：方案锚点使用 turn_id（缺失时用 Vue useId），避免同主题多轮方案产生重复 DOM id。
- tests/test_rendering.py、test_guidance.py、test_routing.py：增加文案回归检查。
- frontend/tests/preview.test.mjs：通过真实 Vue SSR 渲染测试生成状态及同主题多轮目录锚点；不新增依赖。

## 验证证据

- 后端定向：82 passed。
- 全量：960 passed, 12 skipped, 3 warnings；日志 .tmp/v2-resume-pytest-final.log。
- 12 个跳过项均依赖未配置的 TEST_POSTGRES_URL；警告来自现有 Starlette / websockets 依赖。
- Windows 环境首轮出现 Git Bash /tmp 缺失导致的 1 个测试失败。检查 Git etc/fstab 和 cygpath 确认 usertemp 映射到已经消失的 Codeg 临时目录；仅重建该空目录，并在测试进程 PATH 中添加 Git bin 后通过，未修改断言或系统配置。
- 前端：node --test tests/preview.test.mjs → 2 passed；两个测试均先复现失败再修复。
- npm run typecheck 和 npm run build → 通过，无构建警告。
- 前端安全禁用项搜索无命中；组件禁用文案搜索无命中。接口 playbook_id 是结构字段，rendered_text 中未展示的原始文本不等同于组件可见文案，不能宣称整个 src 字面搜索零命中。

## 浏览器检查（当前实际视口 586×920）

已打开首页、多轮方案、降级、时效、一般建议、紧急指导和进度预览。
- 多轮追问只显示文字、少量建议和引用，不再重复完整方案。
- 一般建议显示 next_question；DOM 检查无横向滚动、无重复 id。
- 紧急指导首先显示安全提醒和 110 链接，证据/沟通默认折叠；没有点击电话链接。
- 加班时效显示格式化法条名称；点击证据后准备数量从 0/5 变成 1/5。
- 生成页修复后再次读取页面，顶部确认为“生成中”。
- 降级页控制台无 error。

这些检查不等同于指定尺寸的截图验收。当前截图工具只返回截图元信息，未获得可核对图像；尚无 1440 / 390 两种视口的视觉证据。

## 下一步及边界

1. 完成七个预览页面在 1440×900 和 390×844 下的实际截图和视觉检查；确认桌面首页一屏、移动端折行、长正文溢出和抽屉交互。
2. 将截图给用户确认，再进入 3b。保持用户希望的 Antigravity 实现、主会话验收的工作方式，若需委派应附明确文件范围。
3. 3b 接口接入时，案件资料必须从真实事实构建，不能沿用目前设计稿硬编码的“已离职”“已拍照”等演示值；进度页“离开后保存”须匹配真实 SSE / 后端任务生命周期。
4. 真实 DeepSeek 冒烟、A6 法条接入、重新生成语义和部署均未执行。未经确认不部署，不读取 .env，不提交或推送。

本地预览：http://127.0.0.1:5173/static/?screen=home
