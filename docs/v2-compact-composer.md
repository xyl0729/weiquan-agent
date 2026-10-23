# 维权咨询助手 v2 · 阅读优先紧凑追问栏（Compact Composer）与交互优化报告

**报告日期**：2026-10-01  
**分支**：`feat/v2-vue-frontend`  
**执行者**：Google Antigravity  

---

## 1. 需求背景与核心改动

用户反馈咨询详情页底部固定的大输入框在阅读长方案和历史答复时过于突兀、挤占正文阅读空间。针对该体验问题，本次重构完成了以下核心优化：

1. **阅读优先紧凑追问栏（Default Low Height & Auto Expansion）**：
   - 在咨询工作区（`#live-composer-dock`）中，输入框默认保持紧凑低高度（`36px`，`rows="1"`），不侵占正文阅读视野。
   - 用户点击聚焦（`:focus-within`）或开始输入内容（`draft.length > 0`）时适度展开（`68px - 80px`）。
   - 当输入长文本或多段落超过高度上限（`max-height: 130px`）时，自动启用内部滚动（`overflow-y: auto`），绝不无限制撑大页面。

2. **单行集成工具栏与弱化辅助信息（Single-row Toolbar & Subtle Hints）**：
   - 底部工具栏布局为单行 Flex 结构：左侧为材料上传按钮（`#live-file-input` / `.live-upload-btn`），右侧为字数统计（`.live-count`）与发送按钮（`#case-send`）。
   - 字数统计（`11px` / `opacity: 0.85`）与换行提示（`live-composer-hint`）采用次级中性色弱化处理，保持视觉安静。

3. **正文独立滚动与底部常驻追问栏随时可达（Independent Thread Scroll & Sticky Dock）**：
   - 中间正文区域（`#thread`）拥有独立垂直滚动容器，不论方案长短或滚动到何处，底部的紧凑追问栏均常驻可见，无需翻滚到底部才能继续输入。

4. **移动端键盘与安全区适配（Mobile & Safe Area Compatibility）**：
   - 底部 Dock 采用 `padding-bottom: max(8px, env(safe-area-inset-bottom))`，全面适配 iOS / Android 底部手势栏与移动端键盘安全区。
   - 超窄屏（`<= 360px` / `324px`）下隐藏多余说明后缀，保持按钮触摸尺寸（`>= 32px`）。

5. **程序跳转焦点与键盘可访问性区分（Programmatic Focus vs :focus-visible）**：
   - 修复了程序调用 `jumpToTurn` 或点击“跳到最新答复”时非交互容器（`[tabindex="-1"]`、`.live-turn`、`#live-main`）出现类似文本输入框的大蓝框问题。
   - 对程序焦点（`:focus:not(:focus-visible)`）应用 `outline: none; box-shadow: none;`，同时保留键盘 Tab 导航时必要的 `:focus-visible` 无障碍高亮。

6. **紧凑真实 SSE 处理进度（Compact SSE Progress Bar）**：
   - `LiveProgress.vue` 紧凑呈现真实的 SSE 处理阶段（`PROGRESS_STEPS`），完成后自然过渡为答复正文。
   - 无虚假百分比数字，不作“离开页面后台必保存”等虚假承诺，文案真实诚恳。

---

## 2. 修改文件清单

| 文件 | 变更说明 |
| :--- | :--- |
| `frontend/src/live/App.vue` | 追问栏优化为 `rows="1"` 与动态聚焦展开类 `:class="{ 'compact-composer': true, 'is-expanded': isComposerFocused \|\| Boolean(draft.trim()) }"`；集成单行工具栏；绑定聚焦状态与真实快捷键逻辑。 |
| `frontend/src/live/live.css` | 紧凑追问栏样式（默认 36px、聚焦 68px、最大 130px 内部滚动）；单行工具栏布局；程序焦点轮廓样式净化（`[tabindex="-1"]:focus:not(:focus-visible)`）；移动端安全区及 324px 窄屏规则。 |
| `frontend/src/live/LiveProgress.vue` | 紧凑化阶段步骤指示器结构与真实状态展示。 |
| `frontend/tests/compact-composer.test.mjs` | 新增阅读优先紧凑追问栏、SSE 进度与交互断言回归测试套件。 |
| `scripts/serve_isolated_fake.py` | 隔离本地合成数据测试服务端（基于 `FakeProvider`，安全无外部依赖与无用户真实数据库）。 |
| `scripts/capture_compact_composer_acceptance.mjs` | 真实 Live 入口端到端 CDP 自动化验收与多视口高精度截图脚本。 |

---

## 3. 测试与构建验证

### 3.1 前端单元与组件回归测试
执行 `node --test --test-concurrency=1 tests/*.test.mjs`：
```text
✔ stream decodes split UTF-8, ignores heartbeats and returns validated result (412.1905ms)
✔ CRLF and multi-line SSE data are accepted (20.9386ms)
✔ account CSRF token is held only in memory and attached to POST (15.9498ms)
✔ trial stream uses the separate route and refuses attachments before a request (16.4232ms)
✔ pre-stream HTTP errors never display arbitrary backend text (1.0592ms)
✔ SSE errors are mapped safely and never automatically retried (0.6094ms)
✔ unexpected EOF, malformed JSON and invalid result are rejected (0.8821ms)
✔ out-of-order and invalid stages cannot misreport progress (13.4537ms)
✔ caller cancellation is preserved and not retried (0.6413ms)
✔ regeneration posts to the same turn endpoint without creating a consultation (0.6748ms)
✔ regeneration rejects a different returned turn identity (0.3009ms)
✔ LiveProgress renders compact SSE stages without fake percentages or background saving promises (426.7624ms)
✔ live.css defines compact reading-first composer with low default height, expansion, and internal scrolling (1.3092ms)
✔ App.vue consultation composer arranges upload and send on single compact toolbar row with subtle hints (0.7975ms)
✔ live plan restores the existing navigable document and interactive evidence checklist (747.4942ms)
...
ℹ tests 70
ℹ suites 1
ℹ pass 70
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 8562.3136
```

### 3.2 类型检查与静态构建
执行 `npm run typecheck` 与 `npm run build`：
```text
> weiquan-web@2.0.0 typecheck
> vue-tsc --noEmit

> weiquan-web@2.0.0 build
> vue-tsc --noEmit && vite build

vite v8.3.1 building client environment for production...
transforming...
✓ 1856 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                         0.67 kB │ gzip:  0.44 kB
dist/assets/index-BeMQzVJV.css          4.12 kB │ gzip:  1.68 kB
dist/assets/ToastRegion-zPaa9bBJ.css   22.07 kB │ gzip:  3.79 kB
dist/assets/App-BNw60FnK.css           29.91 kB │ gzip:  5.46 kB
dist/assets/PreviewApp-NCvre_Zm.css    32.35 kB │ gzip:  5.16 kB
dist/assets/ToastRegion-DpNVpr9x.js    27.06 kB │ gzip: 10.00 kB
dist/assets/index-Du30dxT8.js          79.71 kB │ gzip: 31.48 kB
dist/assets/App-C4SHp6_F.js            92.55 kB │ gzip: 30.35 kB
dist/assets/PreviewApp-m45LuFqB.js    116.99 kB │ gzip: 28.96 kB
✓ built in 569ms
```

---

## 4. 真实 Live 验收与多视口截图验证

使用独立 Headless Edge 浏览器访问真实 Live 入口 `http://127.0.0.1:8000/`，加载合成历史记录“房东不退押金”，对 12 项场景进行了真实 DOM 断言与截图：

| 序号 | 截图文件名 | 视口尺寸 | 验证内容与断言结果 |
| :--- | :--- | :--- | :--- |
| 1 | `01_home_1440.png` | 1440 × 900 | 首页主标题与 DOM 优先追问输入区正确展示。 |
| 2 | `02_case_default_1440.png` | 1440 × 900 | 打开“房东不退押金”方案，断言方案文档与常驻追问栏存在，默认高度验证为 `36px`（`<= 42px`）。 |
| 3 | `03_case_mid_scroll_1440.png` | 1440 × 900 | 正文中间滚动（`scrollTop = 300`），断言追问栏保持固定且触手可及。 |
| 4 | `04_case_bottom_scroll_1440.png` | 1440 × 900 | 正文滚到底部，追问栏布局稳定无遮挡。 |
| 5 | `05_case_focused_1440.png` | 1440 × 900 | 追问栏获得焦点，高度平滑展开至 `68px`（`>= 60px`）。 |
| 6 | `06_case_long_input_1440.png` | 1440 × 900 | 输入 >250 字长文本，高度受限于 `max-height`（`<= 140px`），内部滚动激活（`scrollHeight > clientHeight`）。 |
| 7 | `07_case_jump_focus_1440.png` | 1440 × 900 | 程序跳转聚焦，断言轮廓样式 `outlineStyle === 'none'`，无突兀大蓝框。 |
| 8 | `08_mobile_home_390.png` | 390 × 844 | 移动端首页双行 Header 与输入区适配。 |
| 9 | `09_mobile_case_default_390.png` | 390 × 844 | 移动端咨询详情页默认紧凑追问栏（高度 `34px`）。 |
| 10 | `10_mobile_case_input_390.png` | 390 × 844 | 移动端输入与聚焦适度展开。 |
| 11 | `11_mobile_details_drawer_390.png` | 390 × 844 | 移动端点击“资料”唤起案件资料 Sheet 抽屉。 |
| 12 | `12_narrow_case_324.png` | 324 × 700 | 324px 极窄屏无横向溢出，按钮与安全区完整可用。 |

所有截图均已如实保存于 `.tmp/v2-compact-composer/` 目录。
