# 维权咨询助手 v2 前端生产级 UI/UX 深度审查与设计提案

- **审查与设计负责方**：Google Antigravity（前端设计唯一责任方）
- **日期**：2026-10-23
- **项目仓库路径**：`D:\agent development\weiquan-agent`
- **当前 Git 分支**：`feat/v2-vue-frontend`
- **参考基线文档**：
  - [v2 验收备忘 2026-10-13](file:///D:/agent%20development/weiquan-agent/docs/v2-acceptance-2026-10-13.md)
  - [v2 完整交付计划与范围核对](file:///D:/agent%20development/weiquan-agent/docs/v2-completion-plan.md)
  - [Vue v2 真实流程接入契约](file:///D:/agent%20development/weiquan-agent/docs/v2-live-ui-contract.md)
  - [v2 本地演示启动指南](file:///D:/agent%20development/weiquan-agent/docs/v2-local-demo.md)
- **阶段边界声明**：本阶段为纯只读审查与设计提案编写，**未修改任何前端实现代码**，未调用外部付费大模型，未访问任何生产服务器，未触碰 `.env`、密钥凭据及配置文件，未执行 `git reset / stash / commit / push`，未创建任何 worktree。

---

## 一、真实审查环境核查与证据陈述

### 1.1 服务与端口现状核验
- **127.0.0.1:8000 服务核验**：通过本地网络状态探测，当前端口 8000（以及常见端口 3000、5173、8080）均**未处于监听状态**。
- **安全启动声明与主代理告知**：
  > [!IMPORTANT]
  > **致主代理**：当前本地演示服务（`127.0.0.1:8000`）处于离线状态。遵照既定约束，前端设计代理绝不停止任何未知系统进程，亦不擅自重置或清空已有的演示数据库（`.tmp/v2-ui-demo/app.db`）。如需在浏览器中进行实时联调与像素级动态校准，请主代理参考 [docs/v2-local-demo.md](file:///D:/agent%20development/weiquan-agent/docs/v2-local-demo.md) 安全启动受控的本地伪服务：
  > ```powershell
  > cd 'D:\agent development\weiquan-agent'
  > .venv\Scripts\python.exe scripts/serve_v2_demo.py
  > ```

### 1.2 前端测试与工程健康度真实证据
- **前端 Node 自动化测试套件**：在 `frontend/` 目录下实际运行 `node --test tests/*.test.mjs`，执行结果为 **152 项全部通过，0 失败，0 跳过**（耗时 4893ms）。
- **历史旧计数说明**：已确认旧文档中记录的“1387 pytest / 152 Node”属于前轮阶段验收快照，本轮审查完全基于当前代码树中真实运行得到的 152 项 Node 测试以及静态代码深度扫描结果。
- **真实实现证据链**：
  - 核心业务视图：[frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue)
  - 答复与方案渲染：[frontend/src/live/ResponseDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/ResponseDocument.vue)、[frontend/src/components/business/PlanDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/PlanDocument.vue)
  - 材料审查组件：[frontend/src/live/AttachmentReview.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/AttachmentReview.vue)
  - 账户与隐私模态：[frontend/src/live/AuthDialog.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/AuthDialog.vue)、[frontend/src/live/PrivacyDialog.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/PrivacyDialog.vue)
  - 案件资料面板：[frontend/src/live/CaseDetails.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/CaseDetails.vue)
  - 样式与视觉规范：[frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)、[frontend/src/styles/tokens.css](file:///D:/agent%20development/weiquan-agent/frontend/src/styles/tokens.css)

---

## 二、三种设计演进方案深度对比与推荐

在恪守用户认可的**白底墨蓝（Ink Blue & Canvas White）**严谨法律科技基调前提下，提供以下 3 个有实质取舍的演进方案：

| 维度 | 方案 A：生产级保守精修方案（推荐） | 方案 B：沉浸式单流案卷方案 | 方案 C：分步式向导卡片方案 |
|---|---|---|---|
| **核心定位** | 保留既有三栏与组件骨架，专注于可上线程度的缺陷清零、窄屏极限自适应与交互升维 | 打破三栏独立分割，将工作台化为一份动态生长的单流“维权案卷” | 将法律咨询严格拆分为固定向导步进（事实收集→证据核对→方案出具） |
| **视觉风格** | 纯净白底墨蓝（`#1d3d63`）、朱砂印章色（`#b5412f`）点缀、高对比排版 | 沉浸式宽幅文书流，事实以侧边 Callout 联动 | 步骤向导指示器，每次只展示单一步骤卡片 |
| **结构改动** | **极小**：完全复用 `live/` 下现有组件树与 CSS 语义令牌 | **中等偏大**：重构中间对话流与右栏资料面板的网格嵌套 | **巨大**：将自由连续对话改为有限状态机向导卡片 |
| **已有测试影响** | **零破坏**：100% 保持既有 DOM 锚点、data-* 属性与 152 项测试断言兼容 | **高风险**：需重构多项 E2E 截图测试与 DOM 结构断言 | **严重冲突**：完全破坏现有 `turns` 连续对话回显机制 |
| **极端窄屏表现** | **极佳**：通过弹性网格与抽屉 Sheet 彻底解决 324px/390px 挤压 | **一般**：宽幅案卷在移动端降级为普通单列，失去特色 | **良好**：步进卡片在移动端阅读负担轻，但回看历史困难 |
| **上线综合风险** | **极低（确定性最高）** | **中高** | **极高** |

### 方案推荐结论
> [!TIP]
> **强烈推荐采纳【方案 A：生产级保守精修方案】**。  
> 原因：用户的既有成果与白底墨蓝风格曾获高度认可，且已有 152 项前端 Node 测试与数十项集成用例形成坚实的质量防护网。方案 A 遵循“外科手术式精修”理念，不颠覆现有架构，直接针对影响上线交付的 7 大真实体验缺陷进行专项闭环，兼顾合规性、可访问性（A11y）与移动端极致体验。

---

## 三、现场审查缺陷证据与具体设计改法

通过逐行审查源代码与实际交互逻辑，发现以下 7 项阻碍达到“生产级可上线”标准的真实缺陷：

### 缺陷 1：连续对话中上传材料导致固定底栏（Composer Dock）纵向撑满屏幕
- **代码实证**：
  在 [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue#L448-L460) 中，连续对话模式下，底栏使用了固定吸底的 `#live-composer-dock`。然而，待核对材料列表直接渲染在 dock 内部：
  ```html
  <div id="live-composer-dock" class="live-case-composer-dock docked-composer-area">
    <div class="composer-dock-inner">
      <section v-if="attachments.length" class="live-materials docked-materials">
        <h2>发送前核对材料</h2>
        <AttachmentReview ... />
  ```
  在 [frontend/src/live/AttachmentReview.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/AttachmentReview.vue) 中，每份待核对材料均包含 `<details class="live-extraction" open>`（高度上限 260px）以及 `<textarea rows="8">`（高度 120px+）。如果用户上传 2~3 份材料，Dock 区域高度将暴增至 600px~900px。因为主视口设为 `height: 100dvh; overflow: hidden;`，吸底的 Dock（`flex-shrink: 0`）会把上方的核心对话内容 `.live-case-thread` 压缩到无法阅读。
- **具体涉及文件**：
  - [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue)
  - [frontend/src/live/AttachmentReview.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/AttachmentReview.vue)
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
- **生产级设计改法**：
  1. **Dock 内部轻量化折叠**：在连续对话底栏中，待核对材料不直接展开大文本框，而是展示紧凑型“材料状态徽章条”（`docked-materials-bar`），单行高度控制在 36px 以内，显示格式为：`[材料图标] 合同.pdf · 待核对 [立即核对按钮]`。
  2. **弹出式材料核对面板**：点击“立即核对”时，唤起既有的全功能 `Modal` 弹窗（或底部上滑 Sheet）开展逐页 OCR 与全文编辑。核对完毕点击“确认使用”后关闭弹窗，底栏徽章变为绿色的“已确认”，彻底杜绝固定底栏高度失控。

---

### 缺陷 2：访客（Guest）草稿输入完成后缺乏一键授权试用路径
- **代码实证**：
  在 [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue#L131-L150) 中，访客在主输入框完成打字后，计算属性 `blockReason` 给出：“请先阅读隐私保护声明并开始试用。”，导致发送按钮被禁用（`:disabled="Boolean(blockReason)"`）。
  然而，能够触发开启试用的按钮 `<button @click="openPolicy('trial')">` 仅位于页面最顶端的 `live-identity-strip`。在移动设备或滚动后的桌面视口中，顶部条往往已滚出视线或被软键盘顶开。用户在输入框底部看到发送按钮置灰，下方仅有一行冷冰冰的提示文本，找不到点击入口，极易造成新用户流失。
- **具体涉及文件**：
  - [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue)
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
- **生产级设计改法**：
  1. **内联可点击试用引导**：在输入框下方的操作区或 `live-composer-hint` 提示槽中，当 `identity === 'guest'` 且检测到输入时，将静态文案升级为内联动作：“未开始试用？[阅读隐私保护声明并开始试用]”。
  2. **发送按钮智能响应**：在访客未授权但已输入草稿的情况下，发送按钮不置为完全不可交互的死灰色，而是呈现“同意协议并发送”或点击时主动唤起 `openPolicy('trial')` 弹窗；在弹窗完成勾选并提交后，焦点自动回到发送操作并执行提交，消除体验断层。

---

### 缺陷 3：多轮追问下历史轮次的大方案卡片全量展开，导致认知过载
- **代码实证**：
  在 [frontend/src/live/ResponseDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/ResponseDocument.vue#L140-L150) 中，虽已向组件传入 `answered: boolean` 属性，但该属性目前仅用于将旧的追问列表置灰（`.live-questions.is-answered` 并展示“跳至最新回复 ↓”）。
  而方案卡片核心 [frontend/src/components/business/PlanDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/PlanDocument.vue) 在所有历史轮次中均被**全量渲染**（包括长篇总结、TOC 目录、诉前沟通函、法条列表等）。如果用户进行了 3 轮追问，整个页面将堆叠 3 份长达数千像素、样式完全相同的巨大方案书，用户无法第一时间辨识哪一份才是当前最新判定的有效方案。
- **具体涉及文件**：
  - [frontend/src/live/ResponseDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/ResponseDocument.vue)
  - [frontend/src/components/business/PlanDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/PlanDocument.vue)
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
- **生产级设计改法**：
  1. **历史方案卡片快照折叠化**：在 `ResponseDocument.vue` 中，当 `answered === true` 时，为 `PlanDocument` 添加折叠容器包装或传入 `compact-mode`。
  2. **紧凑摘要展示**：历史轮次方案默认仅展示：“历史方案快照（第 X 轮）· [裁决结论标签]”，右侧附带“展开完整历史方案”按钮；唯独**最新一轮**方案保持全景展开，形成强烈的层级主次视觉梯度。

---

### 缺陷 4：324px 极窄视口下移动端 Case Header 网格布局拥挤与文字截断
- **代码实证**：
  在 [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css#L1350-L1390) 的移动端媒体查询中：
  ```css
  @media (max-width: 640px) {
    .case-header-left {
      display: grid;
      grid-template-columns: auto auto auto 1fr;
      grid-template-rows: auto auto;
      column-gap: 6px;
      row-gap: 3px;
    }
    .case-header-left .case-title {
      grid-column: 2 / -1;
      grid-row: 1;
    }
    .case-header-left .case-topic-tag {
      grid-row: 2;
      max-width: 120px;
    }
    .case-header-left .case-stage-badge {
      grid-row: 2;
      max-width: 120px;
    }
  }
  ```
  在 324px（如部分折叠屏外屏或极窄 Android 设备）视口下，可用总宽仅 324px，扣除内边距后仅 308px。第二行当同时存在 `case-topic-tag`（如“租房押金扣款纠纷”，设上限 120px）与 `case-stage-badge`（如“优先确保安全”，设上限 120px）时，总宽已达 246px，加上右侧操作区，极易产生溢出折行或挤压震荡；且返回主页按钮（28px）与标题之间间距紧迫。
- **具体涉及文件**：
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
- **生产级设计改法**：
  1. **针对 `<=360px` 启用单列弹性流优化**：
     当屏幕宽度 `<=360px` 时，将 Case Header 重构为高度紧凑的弹性两行：
     - 第一行：返回图标（宽 28px） + 案件标题（`flex: 1; min-width: 0; text-overflow: ellipsis;`） + 案件资料按钮（收敛为纯图标按钮，带有完整 `aria-label="查看案件资料"`）；
     - 第二行：仅展示单个最核心的阶段徽章（`case-stage-badge`），纠纷主题标签在极窄屏下与标题平级收敛，避免双标签挤爆第二行。

---

### 缺陷 5：可访问性（A11y）中键盘 `:focus-visible` 焦点环被部分重置样式无意覆盖
- **代码实证**：
  在 [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css#L55-L64) 中：
  ```css
  [tabindex="-1"]:focus,
  [tabindex="-1"]:focus:not(:focus-visible),
  .live-turn:focus,
  .turn-group:focus,
  .live-main:focus,
  .live-case-thread:focus,
  #live-composer:focus {
    outline: none;
    box-shadow: none;
  }
  ```
  虽然此规则本意是消除程序化 `.focus()` 引起的突兀蓝框，但由于全局缺少对关键可交互按钮（如 `.live-button`, `.live-text-button`, `.back-home-btn`, `.scenario-toggle-btn`）显式赋予高对比度 `:focus-visible` 的声明，导致键盘 Tab 键漫游时，部分聚焦状态在视觉上完全隐形，不满足 WCAG 2.1 AA（2.4.7 Focus Visible）标准。
- **具体涉及文件**：
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
  - [frontend/src/styles/tokens.css](file:///D:/agent%20development/weiquan-agent/frontend/src/styles/tokens.css)
- **生产级设计改法**：
  严格利用 `tokens.css` 中已有的语义令牌 `--focus-ring: 0 0 0 2px var(--white), 0 0 0 4px var(--ink-500);`：
  ```css
  /* 生产级全局无障碍键盘焦点规范 */
  button:focus-visible,
  a:focus-visible,
  input:focus-visible,
  textarea:focus-visible,
  [tabindex="0"]:focus-visible,
  summary:focus-visible {
    outline: 2px solid var(--color-primary) !important;
    outline-offset: 2px !important;
  }
  ```
  确保深浅背景下键盘导航焦点均拥有清晰无误的 2px 墨蓝高对比度环，且不影响纯鼠标点击的干净视觉。

---

### 缺陷 6：网络异常/服务熔断后的“核对锁定”（Recovery Lock）缺乏一键解除与安全重试交互
- **代码实证**：
  在 [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue#L133-L135) 与 [L320-L330](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue#L320-L330) 中：
  当 SSE 出现网络中断或超时时，`recoveryNeeded.value = true;`。发送按钮计算属性给出：`请先核对历史记录，确认没有重复提交后再继续。`，发送功能完全被硬性锁死。
  用户在上方看到的引导是“核对历史记录”按钮。如果用户查验历史发现该轮并未真正落库，想要重新发送当前输入框中的草稿时，前端没有任何“已核实无重复，立即发送”的直接解锁按钮，用户陷入“草稿还在但无法提交”的操作闭环困境。
- **具体涉及文件**：
  - [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue)
- **生产级设计改法**：
  在 `.live-recovery` 的按钮组中增加“解除锁定并尝试重新发送”操作：
  保留既有的“核对历史记录”作为首要安全推荐；同时在右侧提供辅助按钮：“确认未重复，重新提交”，点击后将 `recoveryNeeded.value = false` 并平稳再次调用 `send()`，兼顾并发防重与网络偶发抖动下的容灾自愈。

---

### 缺陷 7：移动端部分高频操作触摸热区（Touch Target）不足 44px
- **代码实证**：
  在 [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css) 中，以下小尺寸组件高度偏低：
  - `.live-history-delete`：高度仅 30px，内边距 `4px 8px`；
  - `.live-case-composer-dock .live-upload-btn`：高度仅 28px，内边距 `2px 6px`；
  - `.live-jump-latest-btn`：高度约 26px，内边距 `4px 10px`；
  - `.live-feedback-close`：内边距仅 `4px`。
  在触屏移动端（特别是 324px 窄屏），用户手指极难精准触击，易发生误触或无效点击。
- **具体涉及文件**：
  - [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css)
- **生产级设计改法**：
  采用 CSS 隐式触摸热区扩展技术，在保持桌面视觉严谨小巧的同时，在触屏断点下通过 `::after` 伪元素扩展不可见的 44×44px 触击区域：
  ```css
  @media (pointer: coarse) {
    .live-upload-btn,
    .live-history-delete,
    .live-jump-latest-btn,
    .live-feedback-close {
      position: relative;
    }
    .live-upload-btn::after,
    .live-history-delete::after,
    .live-jump-latest-btn::after,
    .live-feedback-close::after {
      content: '';
      position: absolute;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      min-width: 44px;
      min-height: 44px;
    }
  }
  ```

---

## 四、八大重点设计维度的生产级规范

### 4.1 首页输入与引导规范
1. **视觉层次序列**：`BrandMark` 品牌区 → 核心主标（“先把事情说清楚”）与承诺导语 → 核心输入框（第一焦点，DOM 顺序在场景之前） → 9 个常见纠纷快捷情境胶囊（移动端支持 4 项主流折叠与 9 项展开）。
2. **场景填入机制**：点击情境胶囊，将真实口语化示例填充至草稿框；若已有草稿，使用轻量 Toast 提示“已有草稿，未覆盖”，绝不静默覆盖用户心血。
3. **输入字数与格式**：实时展示 `Unicode` 字符数与上限比（如 `45 / 3000`），严格遵循后端 `runtime-config` 动态返回的限制值；字数超长时以琥珀色高亮提示，禁发但保留全部超长草稿供用户手动精简，绝不静默截断。

### 4.2 连续对话与资料联动规范
1. **三栏响应式断点**：
   - `>= 1200px`：三栏全展（左侧历史 264px + 中间对话流受控 760px + 右侧案件资料 340px）；
   - `901px ~ 1199px`：双栏（左侧历史 264px + 中间对话流自适应），右侧资料收折至顶栏抽屉；
   - `<= 900px`：单栏（中间对话流），左侧历史与右侧资料统一收折为顶部 Header 左右抽屉。
2. **动态案件资料（Case Details）权威性**：
   - 资料面板所有事实（`dynamicFacts`）、法定期限（`activeTimeLimit`）、材料份数等严格由当前活动轮次驱动，在 `unverified` 或 `emergency` 阶段严格遵循语义上下文隔离，绝不越界回填过往旧案数据。

### 4.3 移动端 324px / 390px 深度适配规范
1. **390px（标准主流移动端）**：
   - Header 双行流：第 1 行返回 + 标题 + 资料抽屉；第 2 行领域标签 + 阶段胶囊。
   - 底栏 Dock：高度约 72px，输入框 1 行自适应伸展至最多 3 行，内边距兼容 iOS `env(safe-area-inset-bottom)`。
2. **324px（极端窄屏与折叠屏）**：
   - 消除左右任何可能产生横向滚动条的硬编码 `min-width`；
   - 边距收敛至 8px，按钮内边距调整为 `4px 8px`；
   - 标题超长自动优雅省略，资料按钮收为带文字描述的无障碍矢量图标；
   - 彻底阻断 `overflow-x`，通过自动化视口脚本保障 324px 下 0 像素横向位移。

### 4.4 账户、试用与隐私保护流程规范
1. **合规知情同意前置**：
   - 访客首次体验试用必须由用户主动勾选未预勾选的政策同意框；
   - 弹窗展示纯文本版本化隐私政策全文（支持内部滚动与键盘访问）。
2. **安全凭据绝不泄露**：
   - 注册与修改密码限制 8~128 位长度校验；
   - 邮箱验证码为 6 位数字；重置密码 URL 中的 `#token` 由前端内存瞬间消费并即时清除浏览器历史栈，绝不在界面上直接回显 Token 或敏感凭据。

### 4.5 证据材料上传与逐页核对确认规范
1. **格式与配额严控**：仅允许 `.pdf,.png,.jpg,.jpeg`，单轮咨询最多 3 份。
2. **核对必须显式闭环**：
   - 上传后服务端 OCR 识别提取，进入 `review_required` 状态；
   - 必须通过逐页查看与编辑确认，点击“确认并使用这些文字”后方可变更为 `confirmed`；
   - 只要有任一材料处于待核对状态，主咨询禁止发送，避免把未经验证的 OCR 乱码送入法律推理引擎。

### 4.6 错误、超时、降级、重试与加载状态规范
1. **加载状态真实性**：
   - 抛弃一切前端模拟的伪定时器，严格监听 SSE 的 `StageEvent` 真实推进进度步骤条（“分析事实” → “检索法条” → “生成方案”）；
   - 忙碌期间禁用重复点击和冲突交互。
2. **降级与重新生成契约**：
   - 当后端大模型超时或熔断返回 `degraded: true` 时，界面诚实展示带有 `FileClock` 图标的降级提醒卡片（“自动生成暂未完成，先展示规则整理的方案”）；
   - 仅在最新一轮降级回复中开放“重新生成本轮回复”按钮，调用专有的 `regenerateTurn` 接口原位替换，不伪装为新一轮对话，不虚增轮次。
3. **网络故障兜底**：
   - 发生网络中断时，用户在 `textarea` 中的草稿 100% 留存，不丢失用户刚刚输入的文字；
   - 错误消息通过规范的 `userMessage` 语义转译，严禁在前端向用户抛出原生 Python Traceback、500 堆栈或模型内部 JSON。

### 4.7 键盘可达性与 WCAG 可访问性（A11y）规范
1. **跳过导航链接**：保留顶部隐藏的 `live-skip`，Tab 键首位聚焦，直接跳转至正文输入框。
2. **输入快捷键与防误触**：
   - `Enter` 触发发送，`Shift + Enter` 插入换行；
   - 严格启用 `composerKeyboard.ts` 的 `createCompositionTracker`，侦听 `compositionstart / compositionend`，中文拼音选词敲击 Enter 时坚决不误发。
3. **模态弹窗焦点陷阱**：
   - 唤起 Dialog 时将视线与焦点锁在弹窗内（Tab 循环），按 `ESC` 键安全退出，关闭后焦点精准恢复到打开前的按钮上。

### 4.8 严禁工程调试细节泄露与保持设计克制
1. **无 Emoji 纯净规范**：
   - 严格杜绝在生产页面中混杂 ⚠️、🚨、❌、✅、🎉 等平台渲染不一致且不够严肃的彩色 Emoji 表情；
   - 统一采用系统自带设计系统中的专业矢量 SVG 图标（如 `Lucide` 提供的 `ArrowLeft`, `FileText`, `RefreshCw`, `FileClock`, `Info`, `Phone`, `AlertCircle`）。
2. **内部工程调试信息零泄露**：
   - 严格隐藏模型内部调用参数：严禁出现 `DeepSeek-V3`、`tokens: 1542`、`request_id: f81d4fae`、`cost: $0.002`、`provider: fake` 等工程调试数据；
   - 用户可见的透明度说明统合在 `GenerationDisclosure.vue` 中，只展示“本轮有大模型参与”或“本地演示·未调用真实大模型”以及生成声明。

---

## 五、涉及文件与代码改造指引（本阶段仅设计，不修改实现）

| 文件路径 | 现状证据 | 拟实施的精准改造点 |
|---|---|---|
| [frontend/src/live/App.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/App.vue) | 1. Dock 内部直接渲染待核对材料全文本<br>2. 访客未授权试用时发送被阻断但底部无跳转按钮<br>3. `recoveryNeeded` 锁死时无重新发送入口 | 1. 将待核对材料在 Dock 中收敛为轻量条，点击触发 Modal 弹窗审查<br>2. 在输入框 hint 与发送区增加一键唤起 `openPolicy('trial')` 的交互直达链<br>3. 在 `live-recovery` 操作组增设“确认未重复，重新提交”解禁按钮 |
| [frontend/src/live/ResponseDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/live/ResponseDocument.vue) | 历史轮次的 `PlanDocument` 始终 100% 展开，多轮追问下大量冗余文档造成视觉混乱 | 依据 `answered` 状态对历史方案增加紧凑快照卡片视图，默认折叠，保留“展开完整历史方案”折叠开关 |
| [frontend/src/live/live.css](file:///D:/agent%20development/weiquan-agent/frontend/src/live/live.css) | 1. `<=640px` 下 Grid 双标签可能挤压溢出<br>2. 全局 `:focus-visible` 焦点环缺失<br>3. 移动端部分小按钮点击热区不足 44px | 1. 针对 `<=360px` 细化单列弹性布局，收敛双标签，资料按钮改纯图标<br>2. 注入全局高对比度 `--focus-ring` 键盘焦点可见性规则<br>3. 在 coarse 指针媒体查询下为所有微小按钮扩展 44px 透明触控伪元素 |
| [frontend/src/components/business/PlanDocument.vue](file:///D:/agent%20development/weiquan-agent/frontend/src/components/business/PlanDocument.vue) | 卡片在多轮历史中视觉权重过高 | 接收 `compact` 属性，支持纯文本摘要折叠与一键跳转最新案卷指示器 |

---

## 六、新后端契约需求评估

当前后端 FastAPI 体系（`app.vue_main:app`）已有契约极其完备，**无需为了前端界面设计做破坏性修改**。建议在后续迭代中提供以下 2 项向前兼容的轻量优化支持：

1. **材料识别摘要字段（Optional Attachment Summary）**：
   - 现契约：`POST /api/attachments/{id}/confirm` 需回传全量 `confirmed_text`。
   - 建议优化：在 `AttachmentReview` 响应模型中，建议可选提供 `preview_summary?: string`（OCR 核心要素缩略），便于移动端在不展开数千字原文时，让用户快速一眼扫过文件名和主要金额。
2. **网络超时错误码明确细分（Explicit SSE Timeout Code）**：
   - 现契约：流断开或网关超时多体现为通用连接失败。
   - 建议优化：当服务端网关超时引发断流时，向前端推送明确的事件头 `{ event: "error", code: "TIMEOUT_FALLBACK_AVAILABLE" }`，以便前端区分究竟是“用户断网”还是“后端触发降级生成”，从而提供更精准的重试提示。

---

## 七、可量化验收标准与回归矩阵

在下一阶段主代理授权实施前端代码修改后，必须通过以下 8 项严格验收标准方可判定为“达到上线交付程度”：

1. **零白屏与零报错控制台**：在 Chromium 最新版下访问首页与咨询页，Console 报错（`pageerror`）为 0，静态资源加载 200 OK。
2. **移动端双视口无横向溢出**：
   - 在 **390 × 844px**（iPhone 13/14/15/16 标准视口）下：Header 双行信息完整、阶段徽章无换行破损、底栏 Dock 输入高度正常，`document.documentElement.scrollWidth === window.innerWidth`（水平无溢出）。
   - 在 **324 × 700px**（极窄折叠屏外屏视口）下：标题与返回按钮不重叠、资料按钮正常响应、场景胶囊无内容被截断出视口。
3. **Dock 高度可控性验证**：在连续对话中上传 3 份多页材料，底栏 Dock 视口占用高度**不得超过 100px**，所有详细 OCR 文字核对全部在弹窗内完成。
4. **访客一键试用转化率验证**：访客在未登录状态下，输入文字后可直接在输入框区域点击协议并完成 Captcha 验证，验证通过后焦点自动聚焦并支持一次性发送成功。
5. **多轮历史层级降噪验证**：在完成 3 轮追问的会长会话中，页面仅突出展示最新 1 份完整方案，过往 2 份历史方案收缩为清晰的历史快照卡片，视觉跳动降噪率达 70% 以上。
6. **全键盘可访问性（WCAG 2.1 AA）**：仅使用 `Tab`、`Shift+Tab`、`Enter`、`Space`、`ESC` 能够顺畅完成从首页场景选择、输入、材料弹窗核对、政策勾选、发送到退出登录的完整闭环，聚焦目标均有高对比度焦点环。
7. **触控热区达标率**：移动端所有可点击元素实际热区均达到 `>= 44 × 44px`。
8. **自动化测试 100% 保持通过**：现有的 152 项前端 Node 测试与全量后端用例保持全部通过，未破坏任何既有契约。

---

## 八、下一步执行优先级清单

向主代理与用户汇报的优先推进顺序如下：

1. **P0（最高优先级·上线阻断项）**：
   - 改造连续对话底栏 `live-case-composer-dock`，将附件审查抽离至弹窗，消除底栏膨胀遮挡核心对话的致命缺陷；
   - 修复访客输入后发送按钮置灰却无内联试用唤起链接的操作断层；
   - 在网络失败后为 `live-recovery` 增加直接重试解禁按钮。
2. **P1（重要体验项·窄屏与层级优化）**：
   - 精修 `live.css` 中 `<=360px` 与 `324px` 极窄断点下的 Case Header 布局；
   - 对 `ResponseDocument.vue` 中多轮历史的 `PlanDocument` 引入快照卡片收敛机制；
   - 全局注入无障碍 `:focus-visible` 2px 墨蓝焦点环。
3. **P2（精益求精项·触控与细节抛光）**：
   - 为移动端微小按钮注入 `::after` 44px 隐式触控热区；
   - 验证真机软键盘弹起时底栏 safe-area 贴合度。

---
*提案设计文件完成，由前端设计唯一负责人 Google Antigravity 归档至：*  
`D:\agent development\weiquan-agent\docs\v2-production-ui-design-2026-10-23.md`
