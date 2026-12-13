# 维权咨询助手 v2 前端视觉验收报告 (Phase 3a)

- **验收日期**：2026-09-29
- **验收环境**：Windows 11 / Node.js v24.14.0 / Python 3.11 Playwright (Microsoft Edge headless sandbox，未触碰用户个人浏览器数据)
- **前端开发服务**：`http://127.0.0.1:5173/static/` (Vite 8.3.1 dev server)
- **截图归档目录**：`D:\agent development\weiquan-agent\.tmp\v2-final-review\`
- **测试回归结论**：`node --test tests/preview.test.mjs` 全部通过（2/2），`npm run typecheck` 0 错误，`npm run build` 0 警告成功构建。

---

## 一、14 张截图视觉验收与溢出检测清单

共对 7 种预览页面在桌面端（1440×900）与移动端（390×844）两个标准视口进行截图与 DOM 几何度量，截图均已使用 PIL 读取尺寸与灰度分布验证非空，且通过 Playwright 运行检测脚本核查页面横向滚动、元素溢出与文字意外裁剪。

| 序号 | 页面 | 预览参数 | 视口设定 | 截图绝对路径 | 真实图像尺寸 | 横向滚动 | 视口外溢出 | 意外裁剪 | 桌面一屏 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| 1 | 首页 | `?screen=home` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\home-1440.png` | 1440×900 | 无 | 0 | 0 | 是 (900px) |
| 2 | 首页 (手机) | `?screen=home` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\home-390.png` | 390×844 | 无 | 0 | 0 | - |
| 3 | 多轮方案 | `?screen=case` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 4 | 多轮方案 (手机) | `?screen=case` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-390.png` | 390×844 | 无 | 0 | 0 | - |
| 5 | 降级方案 | `?screen=case&variant=degraded` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-degraded-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 6 | 降级方案 (手机) | `?screen=case&variant=degraded` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-degraded-390.png` | 390×844 | 无 | 0 | 0 | - |
| 7 | 加班时效 | `?screen=case&variant=overtime` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-overtime-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 8 | 加班时效 (手机) | `?screen=case&variant=overtime` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-overtime-390.png` | 390×844 | 无 | 0 | 0 | - |
| 9 | 一般指导 | `?screen=case&variant=guidance` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-guidance-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 10 | 一般指导 (手机) | `?screen=case&variant=guidance` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-guidance-390.png` | 390×844 | 无 | 0 | 0 | - |
| 11 | 紧急指导 | `?screen=case&variant=emergency` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-emergency-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 12 | 紧急指导 (手机) | `?screen=case&variant=emergency` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-emergency-390.png` | 390×844 | 无 | 0 | 0 | - |
| 13 | 生成进度 | `?screen=case&variant=progress` | 1440×900 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-progress-1440.png` | 1440×900 | 无 | 0 | 0 | - |
| 14 | 生成进度 (手机) | `?screen=case&variant=progress` | 390×844 | `D:\agent development\weiquan-agent\.tmp\v2-final-review\case-progress-390.png` | 390×844 | 无 | 0 | 0 | - |

---

## 二、前端返工 18 项逐条验收对照表

依据 [v2-frontend-rework-1.md](file:///D:/agent%20development/weiquan-agent/docs/v2-frontend-rework-1.md) 第 1 节提出的 18 项缺陷，进行逐条视觉与代码核查：

| 序号 | 返工项 | 规范要求 | 验收表现与证据 | 结果 |
| :---: | :--- | :--- | :--- | :---: |
| 1 | **卡片汤** | 方案类回复统一由单外边框容器 `PlanDocument` 包裹，内部用 1px 分割线分节；普通追问与文字回复不加卡片外框。 | `planDocCount=1`，内部无嵌套卡片（`hasNestedCards=false`）；追问回答轮次（Turn 3）为无框纯文本，证据清单与步骤卡片回归为纯文档分节。 | **通过** |
| 2 | **徽标汤** | 避免状态重复 4 次；整屏仅案件条顶部保留 1 处整案状态徽标（`#case-stage`），轮次头、结论区、历史列表均不使用胶囊徽标。 | 页面总徽标数 `totalBadges=1`，仅顶部案件条 1 处；轮次头使用纯文本；历史列表采用 6px 状态实心圆点（`historyDots=4`）。 | **通过** |
| 3 | **套话副标题** | 去除“按步骤渐进维权…”“对照清单核对…”“向对方明确主张…”等副标题套话；小节标题右侧只放数字指标（如“5 项”“已准备 0/5”“7 条”）。 | 页面全文扫描四大套话命中数为 0（`foundCanned=[]`）；证据与依据小节标题右侧展示“已准备 0/5”、“7 条”等纯数据。 | **通过** |
| 4 | **营销腔文案** | 严禁出现“核心推导不产生事实幻觉”“依据权威现行法条…”“保护个人隐私…”“正在为你生成维权方案…”等公关/营销语调。 | 全文正则扫描 `Sparkles|为你|系统将|幻觉|权威|测算|渐进|赋能|智能|一站式|专属|全方位|Playbook|NO\.|在卷|（CN）|已接入|已就绪（演示` 命中 0 次。 | **通过** |
| 5 | **装饰图标** | 图标仅保留功能性用法；彻底移除 `Sparkles` 等装饰图标，无“浅灰方块内嵌图标”样板间风格。 | 页面内 `svg.lucide-sparkles` 出现次数为 0；所有图标均对应折叠、拨号、复制或展开等明确交互。 | **通过** |
| 6 | **英文装饰** | 彻底移除无意义英文装饰编号（如“NO. 2026-0315-01”）。 | 页面文本不含任何“NO.”或案件英文编号装饰。 | **通过** |
| 7 | **品牌标志** | BrandMark 调整为纯朱砂实心方块，移除白色“+”十字；天平使用 2px 线条简化造型。 | `.brand-mark` 与 `.brand-stamp` 渲染正常，无白色十字图形（`stampHasPlus=false`），天平造型符合极简规范。 | **通过** |
| 8 | **追问回答轮次** | 多轮对话中的追问答复轮次不重复渲染整套 CitationList 与 ActionSteps 卡片；法条作为行内小标签展示且支持点击定位展开。 | Turn 3 中无独立 `citations-wrap` 与 `action-steps-wrap`；引用法条以 `<button class="legal-ref-chip">` 单独内嵌，且文本格式化为《住房租赁条例》第十条。 | **通过** |
| 9 | **右栏“当前结论”** | 历史或多轮会话中，“当前结论”始终获取最新有效方案结论，不可因最新轮次为追问而显示“生成中”或空白。 | CaseSummaryPanel 中结论显示为“当前扣减理由和合同依据不足”（`hasGenerating=false`），从 `latestPlanResponse` 正确溯源最新方案。 | **通过** |
| 10 | **证据清单** | 勾选时不使用中划线（`line-through`）；默认全部未勾选（准备 0/n）；不可在初始阶段全部划掉。 | `totalEvidenceRows=5, checkedRows=0, countBadge="已准备 0/5"`；点击勾选后仅指示器置黑并调淡文字颜色，无文字删除线。 | **通过** |
| 11 | **时效卡片** | `time_limit` 为 `null` 时仅展示 1 行弱提示，不占大卡片；有时效时展示 20 格离散刻度与剩余天数。 | 押金案（null）呈现单行时钟提示（`timelimit-null-row`）；加班案呈现 20 格分段离散刻度（`segmentsCount=20`）与剩余“167”天、起止日期。 | **通过** |
| 12 | **紧急指导布局** | 紧急危险场景下首屏重点展示人身安全警示与“拨打 110”按钮；沟通函与证据清单折叠在 `<details>` 下，保命优先。 | 红色醒目警示卡片置顶，内嵌 `a[href="tel:110"]` 按钮；后续证据与沟通函收纳于 `.emergency-followup-details` 折叠框中（`detailsIsOpen=false`）。 | **通过** |
| 13 | **一般指导下步追问** | 未核验一般指导场景中，正确展示 `guidance.next_question` 确认块，不遗漏关键澄清问题。 | 渲染 `.question-prompt-block`，清晰展现标签“还需确认”及问题“问题是否仍在持续，并可能继续扩大损失或影响安全？”。 | **通过** |
| 14 | **一般指导轮次标签** | 一般指导的轮次标题采用中性灰色文字“· 一般建议”，严禁使用绿色圆圈对勾徽标暗示“已核验”。 | 标题后缀展示为“· 一般建议”，无绿色对勾图标（`hasGreenCheck=false`），样式为弱灰低调说明。 | **通过** |
| 15 | **法条引用格式化** | 法条引用统一格式化为《法律法规名称》第X条，不可裸露输出英文句点格式（如“劳动争议调解仲裁法.第二十七条”）。 | `formatLegalRef` 正确转换为 `《劳动争议调解仲裁法》第二十七条`（`isProperBookQuote=true, hasRawEnglishDot=false`）。 | **通过** |
| 16 | **场景启动卡片文字截断** | 首页 9 个常见场景按钮在桌面 3 列排版下文字完整展示，无“负责人失...”等尴尬截断。 | 9 个 starter 按钮文字完整（`hasEllipsisInDOM=false`），容器高度与间距紧凑规整。 | **通过** |
| 17 | **移动端顶部栏与案件条** | 390 宽下顶部栏与案件条不得折成三行；标题单行省略，右侧收纳至“资料”按钮。 | 顶部导航单行 60px；案件条为规整双行结构（Line 1 领域+状态点 32px，Line 2 标题+44px资料按钮 36px），总高度 87px，未折成三行。 | **通过** |
| 18 | **CSS 粗体字重 Token** | `tokens.css` 中补齐 `--weight-bold: 600`，确保标题与强调文本在各浏览器中字重生效。 | 计算样式读取 `--weight-bold` 值为 `"600"`，各模块 `<h3>`、`<h4>` 字重正确呈现。 | **通过** |

---

## 三、视觉验收过程中的实际发现与修复核实

1. **桌面端 1440×900 首页“一屏无滚动”校验**：
   - **核验发现**：此前构建前旧产物在特定分辨率下曾出现 1017px 滚动；经检查，当前 `HomeView.vue` 内部采用 `overflow-y: auto` 与紧凑弹性布局，在 1440×900 标准视口下，`mainScrollHeight = 840px`，完全包含在 `900px - 60px (Header)` 视口内部，`document.documentElement.scrollHeight` 严格等于 900px，实现桌面首页一屏无需滚动。
2. **移动端 390×844 案件条与顶部布局**：
   - **核验发现**：在 390 宽度下，传统单行标题与状态徽标极易发生挤压导致第三行折行。当前实现采用两行分层设计（第一行返回+领域标签+状态小圆点；第二行案件标题单行截断+资料图标按钮），在所有 7 个变体中均保持 87px 固定高度，无任何水平溢出与折行错位。
3. **进度页（Progress）状态文案**：
   - **核验发现**：通过 `tests/preview.test.mjs` 和 Playwright 渲染验证，当处于生成进度预览时，顶部状态徽标与文本为“生成中”（`#case-stage` 不展示“方案已就绪”），生成步骤列表依次进行状态模拟，底部显示“通常需要 10–40 秒”提示。
4. **追问轮次锚点隔离**：
   - **核验发现**：`AssistantTurn` 组件结合 `turn_id` 或 `useId()` 生成唯一前缀（如 `plan-${turnId}-evidence`），避免在同一对话出现多个方案时出现 DOM 锚点重复冲突问题。

---

## 四、建议用户后续确认的设计点

1. **移动端案件资料抽屉交互（BaseSheet）**：
   - 当前在 390 宽度下点击“资料”按钮会弹出全量底部面板展示已确认事实与材料上传；后续正式接入真实数据后，建议确认是否需要支持下拉手势拖拽关闭。
2. **时效刻度条在不同期限范围下的视觉体验**：
   - 当前时效进度条为 20 个离散矩形色块（`scale-segment`），对于 1 年期仲裁时效（如剩余 167 天）视觉清晰；若遇超短时效（如 3 天）或超长时效（如 3 年诉讼时效），可由产品确认是否统一按 20 格离散比例展现。
3. **追问轮次中的法条标签点击行为**：
   - 当前点击追问答复中的法条小标签（如《住房租赁条例》第十条）会自动平滑滚动至首轮方案中对应的 `<details>` 条目并展开；在长多轮会话中若首轮距离较远，页面滚动幅度较大，可确认是否需要辅助小提示。
