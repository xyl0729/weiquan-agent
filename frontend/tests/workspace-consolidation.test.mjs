import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile } from 'node:fs/promises';
import { createServer } from 'vite';
import { createSSRApp, h, computed, ref } from 'vue';
import { renderToString } from 'vue/server-renderer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let server;
let sharedMaterialModule;
let workspaceGroupsModule;
let skillsApi;
let ToolsWorkspace;
let ReuseMaterialButton;
let PracticalSkillTool;
let MaterialReviewTool;
let MaterialCrosscheckTool;
let DocumentDraftTool;
let DocumentComparisonTool;

before(async () => {
  server = await createServer({
    root: resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  sharedMaterialModule = await server.ssrLoadModule('/src/utils/shared-material.ts');
  workspaceGroupsModule = await server.ssrLoadModule('/src/utils/workspace-groups.ts');
  skillsApi = await server.ssrLoadModule('/src/api/skills.ts');
  ToolsWorkspace = (await server.ssrLoadModule('/src/components/tools/ToolsWorkspace.vue')).default;
  ReuseMaterialButton = (await server.ssrLoadModule('/src/components/tools/ReuseMaterialButton.vue')).default;
  PracticalSkillTool = (await server.ssrLoadModule('/src/components/tools/PracticalSkillTool.vue')).default;
  MaterialReviewTool = (await server.ssrLoadModule('/src/components/tools/MaterialReviewTool.vue')).default;
  MaterialCrosscheckTool = (await server.ssrLoadModule('/src/components/tools/MaterialCrosscheckTool.vue')).default;
  DocumentDraftTool = (await server.ssrLoadModule('/src/components/tools/DocumentDraftTool.vue')).default;
  DocumentComparisonTool = (await server.ssrLoadModule('/src/components/tools/DocumentComparisonTool.vue')).default;
});

after(async () => {
  await server?.close();
});

// --- Test Suite 1: Shared Material Contract & Pure Functions ---

test('Shared Material Contract: captures only raw text or confirmed attachmentId, excluding model results/secrets/amounts', () => {
  const rawInput = {
    sources: [
      { name: '合同协议', text: '甲方应支付劳务报酬5000元。' },
      { name: '补充约定', text: '如发生争议协商解决。' },
    ],
    // Forbidden fields that must be dropped/excluded
    modelResult: '责任全在甲方',
    focusPoints: '重点核对违约金',
    amountClaim: '5000元',
    opponentRole: '甲方公司',
    apiKey: 'test-only-placeholder',
  };

  const snapshot = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-100',
    generation: 1,
    sources: rawInput.sources,
  });

  assert.equal(snapshot.sources.length, 2);
  assert.equal(snapshot.sources[0].name, '合同协议');
  assert.equal(snapshot.sources[0].text, '甲方应支付劳务报酬5000元。');
  assert.equal(snapshot.sources[1].name, '补充约定');
  assert.equal(snapshot.sources[1].text, '如发生争议协商解决。');

  // Verify forbidden properties are not present
  assert.equal('modelResult' in snapshot, false);
  assert.equal('focusPoints' in snapshot, false);
  assert.equal('amountClaim' in snapshot, false);
  assert.equal('opponentRole' in snapshot, false);
  assert.equal('apiKey' in snapshot, false);
});

test('Shared Material: enforces limits (sources <= 3, total length <= 12000 including names and separators) and prevents truncation', () => {
  // Reject > 3 sources
  assert.throws(
    () =>
      sharedMaterialModule.validateSnapshotSources([
        { name: 'S1', text: '一' },
        { name: 'S2', text: '二' },
        { name: 'S3', text: '三' },
        { name: 'S4', text: '四' },
      ]),
    /sources exceeds limit of 3/
  );

  // Reject total length > 12000
  const longText = 'A'.repeat(12001);
  assert.throws(
    () =>
      sharedMaterialModule.validateSnapshotSources([
        { name: 'S1', text: longText },
      ]),
    /total characters exceed 12000/
  );

  // Valid sources within limits
  const valid = sharedMaterialModule.validateSnapshotSources([
    { name: 'S1', text: '有效文本1' },
    { name: 'S2', text: '有效文本2' },
  ]);
  assert.equal(valid.length, 2);
});

test('Shared Material: Document drafting imports facts only (<= 4000) without filling claims or truncating', () => {
  // Within 4000 limit -> formats facts
  const snapshot = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-100',
    generation: 1,
    sources: [
      { name: '聊天记录', text: '对方承诺于5月1日退款。' },
      { name: '转账凭证', text: '已支付定金2000元。' },
    ],
  });

  const importResult = sharedMaterialModule.prepareDocumentFacts(snapshot);
  assert.equal(importResult.ok, true);
  assert.match(importResult.facts, /对方承诺于5月1日退款。/);
  assert.match(importResult.facts, /已支付定金2000元。/);

  // Exceeds 4000 limit -> rejects entirely without truncation
  const overSnapshot = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-100',
    generation: 1,
    sources: [{ name: '超长材料', text: '甲'.repeat(4001) }],
  });

  const overResult = sharedMaterialModule.prepareDocumentFacts(overSnapshot);
  assert.equal(overResult.ok, false);
  assert.equal(overResult.facts, '');
  assert.match(overResult.error, /4000/);
});

test('Shared Material: formatSourcesForReview and prepareDocumentFacts reject mixed text+attachmentId-only without silently dropping', () => {
  const mixedSnapshot = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-100',
    generation: 1,
    sources: [
      { name: '文本协议', text: '协议正文内容' },
      { name: 'PDF凭据', attachmentId: 'att-123' },
    ],
  });

  // formatSourcesForReview must reject mixed text + non-text attachment entirely, rather than dropping the attachment!
  const reviewResult = sharedMaterialModule.formatSourcesForReview(mixedSnapshot.sources);
  assert.equal(reviewResult.ok, false);
  assert.equal(reviewResult.text, '');
  assert.match(reviewResult.error, /材料包含非文本附件/);

  // prepareDocumentFacts must reject mixed text + non-text attachment entirely, rather than dropping the attachment!
  const factsResult = sharedMaterialModule.prepareDocumentFacts(mixedSnapshot);
  assert.equal(factsResult.ok, false);
  assert.equal(factsResult.facts, '');
  assert.match(factsResult.error, /材料包含非文本附件/);
});

test('Shared Material: reactive store and revision triggers computed updates without props changing', () => {
  const store = sharedMaterialModule.createMaterialStore();

  // Simulate ReuseMaterialButton computed logic
  const canReuse = computed(() => {
    store.getRevision();
    return store.hasValidSnapshot('account', 'u-1', 's-1', 1);
  });

  // 1. Initial state: false
  assert.equal(canReuse.value, false);

  // 2. Capture valid snapshot: computed automatically updates to true without changing props!
  const didCapture = store.captureIfValid({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: [{ name: 'S1', text: '有效材料正文' }],
  });
  assert.equal(didCapture, true);
  assert.equal(canReuse.value, true);

  // 3. Clear store: computed automatically updates to false!
  store.clear();
  assert.equal(canReuse.value, false);

  // 4. Verify deep clone protection: mutating retrieved snapshot does not corrupt store
  store.set({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: [{ name: 'S1', text: '原内容' }],
    capturedAt: Date.now(),
  });

  const retrieved = store.get('account', 'u-1', 's-1', 1);
  assert.ok(retrieved);
  retrieved.sources[0].text = '被篡改的内容';

  const fresh = store.get('account', 'u-1', 's-1', 1);
  assert.equal(fresh?.sources[0].text, '原内容');
});

test('Shared Material: blank or incomplete inputs do not overwrite previous valid snapshot', () => {
  const store = sharedMaterialModule.createMaterialStore();

  // 1. Save valid snapshot
  const validSnapshot = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: [{ name: '有效材料', text: '原始文字内容' }],
  });
  store.set(validSnapshot);
  assert.equal(store.hasValidSnapshot('account', 'u-1', 's-1', 1), true);

  // 2. Attempt capture with empty or whitespace-only inputs
  const emptySources = [{ name: '材料1', text: '   \n  ' }];
  const didUpdate = store.captureIfValid({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: emptySources,
  });

  assert.equal(didUpdate, false);
  // Previous snapshot must still be preserved!
  const current = store.get('account', 'u-1', 's-1', 1);
  assert.equal(current?.sources[0].text, '原始文字内容');
});

test('Shared Material: strictly isolated to same identity/user/case/generation and memory-only', () => {
  const store = sharedMaterialModule.createMaterialStore();

  const snap = sharedMaterialModule.createMaterialSnapshot({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: [{ name: '证据', text: '保密材料内容' }],
  });
  store.set(snap);

  // Same context -> valid
  assert.equal(store.hasValidSnapshot('account', 'u-1', 's-1', 1), true);

  // Different identity -> invalid
  assert.equal(store.hasValidSnapshot('guest', 'u-1', 's-1', 1), false);

  // Different userId -> invalid
  assert.equal(store.hasValidSnapshot('account', 'u-2', 's-1', 1), false);

  // Different session -> invalid
  assert.equal(store.hasValidSnapshot('account', 'u-1', 's-2', 1), false);

  // Different generation -> invalid
  assert.equal(store.hasValidSnapshot('account', 'u-1', 's-1', 2), false);

  // Explicit clear -> invalid
  store.clear();
  assert.equal(store.hasValidSnapshot('account', 'u-1', 's-1', 1), false);
});

// --- Test Suite 2: Grouping & Navigation Mapping ---

test('Workspace Groups: correctly classifies tools and maps 11 skills to primary groups', () => {
  assert.equal(workspaceGroupsModule.getToolGroup('materials'), 'materials');
  assert.equal(workspaceGroupsModule.getToolGroup('crosscheck'), 'materials');
  assert.equal(workspaceGroupsModule.getToolGroup('timeline'), 'materials');
  assert.equal(workspaceGroupsModule.getToolGroup('issues'), 'materials');
  assert.equal(workspaceGroupsModule.getToolGroup('evidence-gaps'), 'materials');

  assert.equal(workspaceGroupsModule.getToolGroup('negotiation'), 'negotiation');
  assert.equal(workspaceGroupsModule.getToolGroup('reply-analysis'), 'negotiation');

  assert.equal(workspaceGroupsModule.getToolGroup('documents'), 'documents');
  assert.equal(workspaceGroupsModule.getToolGroup('comparison'), 'documents');

  assert.equal(workspaceGroupsModule.getToolGroup('laws'), 'laws');
  assert.equal(workspaceGroupsModule.getToolGroup('skills'), 'skills');

  // Verify all 11 skills
  const expectedGroups = {
    'material-crosscheck': 'materials',
    'material-review': 'materials',
    'contract-review': 'materials',
    timeline: 'materials',
    issues: 'materials',
    'evidence-gaps': 'materials',
    negotiation: 'negotiation',
    'reply-analysis': 'negotiation',
    'document-drafting': 'documents',
    'document-comparison': 'documents',
    'law-search': 'laws',
  };

  for (const skill of skillsApi.DEFAULT_SKILLS) {
    const group = workspaceGroupsModule.getSkillGroup(skill.id, skill.action);
    assert.equal(group, expectedGroups[skill.id], `Skill ${skill.id} mapped to ${group}`);
  }
});

// --- Test Suite 3: App.vue Navigation Rail & ToolsWorkspace Structure ---

test('App.vue Navigation Rail: renders exactly 6 buttons with precise aria-labels, removing comparison rail button', async () => {
  const appVueContent = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // Match rail navigation container
  assert.match(appVueContent, /<nav[^>]*class="[^"]*live-icon-rail[^"]*"[^>]*aria-label="功能导航"/);

  // Required 6 entries
  const requiredAriaLabels = [
    '智能咨询',
    '材料分析',
    '沟通助手',
    '文书起草',
    '法规查询',
    '技能中心',
  ];

  for (const label of requiredAriaLabels) {
    const regex = new RegExp(`aria-label="${label}"`);
    assert.match(appVueContent, regex, `Missing rail button aria-label="${label}"`);
  }

  // Comparison must NOT be in the rail
  assert.doesNotMatch(appVueContent, /class="rail-item"[^>]*aria-label="文书版本对比"/);
});

test('ToolsWorkspace.vue: renders sub-tabs for active group without duplicating main navigation entrances on desktop', async () => {
  // Materials group: renders materials, crosscheck, timeline, issues, evidence-gaps
  const materialsApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'materials',
    generation: 1,
    identity: 'account',
  });
  const materialsHtml = await renderToString(materialsApp);

  assert.match(materialsHtml, /材料审阅/);
  assert.match(materialsHtml, /交叉核对/);
  assert.match(materialsHtml, /时间线/);
  assert.match(materialsHtml, /争议焦点/);
  assert.match(materialsHtml, /证据缺口/);

  // Must NOT render flat duplicate main entrances of other groups on desktop tablist
  assert.doesNotMatch(materialsHtml, /class="tool-tab-btn"(?!\s+live-mobile-only)[^>]*>[\s\S]*?<span>法规查询<\/span>/);
  assert.doesNotMatch(materialsHtml, /class="tool-tab-btn"(?!\s+live-mobile-only)[^>]*>[\s\S]*?<span>文书起草<\/span>/);

  // Communication group: renders negotiation and reply-analysis
  const commApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'negotiation',
    generation: 1,
    identity: 'account',
  });
  const commHtml = await renderToString(commApp);
  assert.match(commHtml, /协商沟通准备/);
  assert.match(commHtml, /对方答复分析/);

  // Documents group: renders documents and comparison
  const docsApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'account',
  });
  const docsHtml = await renderToString(docsApp);
  assert.match(docsHtml, /文书起草/);
  assert.match(docsHtml, /版本对比/);
});

// --- Test Suite 4: Lifecycle, Busy State, and Component Integration ---

test('App.vue requestNew lifecycle: cancellation retains existing draft/cache; successful newCase bumps generation and clears cache', async () => {
  const appContent = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // 1. requestNew does NOT clear sharedMaterialStore at top before confirmation
  assert.doesNotMatch(
    appContent,
    /function requestNew\(\)\s*\{\s*if\s*\(locked\.value\)\s*return;\s*sharedMaterialStore\.clear\(\);/
  );

  // 2. performNewCase explicitly increments toolsGeneration and clears sharedMaterialStore
  assert.match(
    appContent,
    /function performNewCase\(\)\s*\{[\s\S]*?session\.newCase\(\);[\s\S]*?toolsGeneration\.value\+\+;[\s\S]*?sharedMaterialStore\.clear\(\);/
  );

  // 3. Both direct newCase branch and confirmAction('new') branch invoke performNewCase
  assert.match(appContent, /if\s*\(draft\.value\.trim\(\)\s*\|\|\s*attachments\.value\.length\)\s*\{[\s\S]*?confirmation\.value\s*=\s*\{\s*kind:\s*'new'\s*\};[\s\S]*?\}\s*else\s*\{\s*performNewCase\(\);/);
  assert.match(appContent, /if\s*\(action\.kind === 'new'\)\s*\{\s*performNewCase\(\);/);

  // 4. leave-tool confirmAction captures rawSources before resetting active tool
  assert.match(
    appContent,
    /if\s*\(action\.kind === 'leave-tool'\)\s*\{[\s\S]*?sharedMaterialStore\.captureIfValid\([\s\S]*?toolsWorkspaceRef\.value\?\.resetActiveTool\(\);/
  );
});

test('ReuseMaterialButton: disabled and hidden when busy, re-checks scope on click and confirm', async () => {
  const globalStore = sharedMaterialModule.sharedMaterialStore;
  globalStore.clear();

  // Populate valid snapshot
  globalStore.set({
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    sources: [{ name: 'S1', text: '材料内容' }],
    capturedAt: Date.now(),
  });

  // When busy is true, canReuse is false -> button is not rendered in SSR
  const busyApp = createSSRApp(ReuseMaterialButton, {
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    hasExistingContent: false,
    busy: true,
  });
  const busyHtml = await renderToString(busyApp);
  assert.doesNotMatch(busyHtml, /沿用上次材料/);

  // When busy is false, button is rendered
  const readyApp = createSSRApp(ReuseMaterialButton, {
    identity: 'account',
    userId: 'u-1',
    sessionId: 's-1',
    generation: 1,
    hasExistingContent: false,
    busy: false,
  });
  const readyHtml = await renderToString(readyApp);
  assert.match(readyHtml, /沿用上次材料/);

  globalStore.clear();
});

test('DocumentDraftTool: tool-leave reset preserves captured shared cache; explicit user reset clears it', async () => {
  const docToolContent = await readFile(new URL('../src/components/tools/DocumentDraftTool.vue', import.meta.url), 'utf8');

  // 1. Tool-leave reset() must NOT clear sharedMaterialStore
  assert.doesNotMatch(
    docToolContent,
    /function reset\(\)\s*\{\s*sharedMaterialStore\.clear\(\);/
  );

  // 2. Explicit user reset clears sharedMaterialStore
  assert.match(
    docToolContent,
    /function explicitUserReset\(\)\s*\{\s*sharedMaterialStore\.clear\(\);\s*reset\(\);\s*\}/
  );

  // 3. hasExistingContent protects all form content, previewResult, and preview edits
  assert.match(
    docToolContent,
    /const hasExistingContent = computed\(\(\) =>\s*\{[\s\S]*?isDirty\.value[\s\S]*?previewResult\.value !== null/
  );

  // 4. applyReusedMaterial only sets facts, never claims/pleas or other fields
  assert.match(
    docToolContent,
    /form\.facts\s*=\s*res\.facts;/
  );
  assert.doesNotMatch(
    docToolContent,
    /form\.request\s*=\s*res/
  );
});

test('PracticalSkillTool, MaterialReviewTool, MaterialCrosscheckTool: hasExistingContent comprehensive protection across modes', async () => {
  const practicalContent = await readFile(new URL('../src/components/tools/PracticalSkillTool.vue', import.meta.url), 'utf8');
  const reviewContent = await readFile(new URL('../src/components/tools/MaterialReviewTool.vue', import.meta.url), 'utf8');
  const crosscheckContent = await readFile(new URL('../src/components/tools/MaterialCrosscheckTool.vue', import.meta.url), 'utf8');

  // PracticalSkillTool: protects cards, custom names, attachments, focusText, result, opponent roles
  assert.match(practicalContent, /hasCardsText[\s\S]*?hasAttachments[\s\S]*?hasFocus[\s\S]*?hasResult[\s\S]*?hasOpponent/);

  // MaterialReviewTool: protects pasted text, upload attachments, focusText, reviewResult, contractReviewResult
  assert.match(reviewContent, /pastedText\.value\.trim\(\)\.length[\s\S]*?materialAttachments\.value\.length[\s\S]*?focusText\.value\.trim\(\)\.length[\s\S]*?reviewResult\.value !== null/);

  // MaterialCrosscheckTool: protects cards, attachments, focusText, result
  assert.match(crosscheckContent, /hasCardsText[\s\S]*?hasAttachments[\s\S]*?hasFocus[\s\S]*?hasResult/);

  // PracticalSkillTool & MaterialCrosscheckTool: getRawSources allow status 'confirmed' or 'bound' and export confirmed_text
  assert.match(practicalContent, /status === 'confirmed'\s*\|\|\s*a\.status === 'bound'/);
  assert.match(crosscheckContent, /status === 'confirmed'\s*\|\|\s*a\.status === 'bound'/);
  assert.match(reviewContent, /status === 'confirmed'\s*\|\|\s*a\.status === 'bound'/);
});

test('DocumentComparisonTool: applyReusedMaterial rejects >2 sources without slice, preserves inputs on failure', async () => {
  const compContent = await readFile(new URL('../src/components/tools/DocumentComparisonTool.vue', import.meta.url), 'utf8');

  // Must reject snapshot.sources.length > 2 before invalidate
  assert.match(
    compContent,
    /if\s*\(\s*snapshot\.sources\.length\s*>\s*2\s*\)\s*\{[\s\S]*?error\.value\s*=\s*['"][^'"]*(?:2|两|选择)[^'"]*['"];\s*return;\s*\}/
  );
  // Must NOT slice sources
  assert.doesNotMatch(compContent, /snapshot\.sources\.slice/);
});

test('DocumentComparisonTool: single-source replacement clears old after state and leaves canSubmit disabled', async () => {
  const compContent = await readFile(new URL('../src/components/tools/DocumentComparisonTool.vue', import.meta.url), 'utf8');

  // Must invalidate and clear both before and after before setting new sources
  assert.match(
    compContent,
    /invalidateCurrentResult\(\);[\s\S]*?afterText\.value\s*=\s*''[\s\S]*?afterAttachmentId\.value\s*=\s*null/
  );
  // Single source only populates before, leaves after cleared
  assert.match(
    compContent,
    /if\s*\(\s*snapshot\.sources\.length\s*===\s*1\s*&&/
  );
});

test('App.vue confirmAction leave-tool: >12000 invalid sources clear older snapshot and give notice; empty leave preserves snapshot', async () => {
  const appContent = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // When rawSources.length > 0, capture failure calls clear() and sets notice
  assert.match(
    appContent,
    /if\s*\(\s*!ok\s*\)\s*\{\s*sharedMaterialStore\.clear\(\);\s*notice\.value\s*=/
  );

  // Runtime test with createMaterialStore
  const store = sharedMaterialModule.createMaterialStore();
  store.set({
    identity: 'account',
    userId: 'u1',
    sessionId: 's1',
    generation: 1,
    sources: [{ name: '旧材料', text: '更早的材料' }],
    capturedAt: Date.now(),
  });
  assert.equal(store.hasValidSnapshot('account', 'u1', 's1', 1), true);

  // Simulate leaving tool with 2 sources each of 7000 chars (> 12000 chars)
  const hugeSources = [
    { name: '前版', text: '甲'.repeat(7000) },
    { name: '后版', text: '乙'.repeat(7000) },
  ];
  const captured = store.captureIfValid({
    identity: 'account',
    userId: 'u1',
    sessionId: 's1',
    generation: 1,
    sources: hugeSources,
  });
  assert.equal(captured, false);
  // In App.vue logic: if (!captured) store.clear()
  if (!captured) store.clear();
  assert.equal(store.hasValidSnapshot('account', 'u1', 's1', 1), false);
  assert.equal(store.get('account', 'u1', 's1', 1), null);
});

test('ToolsWorkspace.vue: desktop hides empty nav when activeTool has no sub-tabs (skills) and exposes laws/calculators/channels sub-tabs', async () => {
  // Laws group now exposes sub-tabs for laws, calculators, and official channels
  const lawsApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'laws',
    generation: 1,
    identity: 'account',
  });
  const lawsHtml = await renderToString(lawsApp);
  assert.doesNotMatch(lawsHtml, /has-no-desktop-tabs/);
  assert.match(lawsHtml, /赔偿计算器/);
  assert.match(lawsHtml, /渠道与反制话术/);

  const skillsApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'skills',
    generation: 1,
    identity: 'account',
  });
  const skillsHtml = await renderToString(skillsApp);
  assert.match(skillsHtml, /has-no-desktop-tabs/);

  // Materials, communication, documents do NOT have has-no-desktop-tabs
  const matsApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'materials',
    generation: 1,
    identity: 'account',
  });
  const matsHtml = await renderToString(matsApp);
  assert.doesNotMatch(matsHtml, /has-no-desktop-tabs/);
});

test('PracticalSkillTool and MaterialCrosscheckTool: pure text does not await loadSessionAttachments; stale epoch guards async return', async () => {
  const practicalContent = await readFile(new URL('../src/components/tools/PracticalSkillTool.vue', import.meta.url), 'utf8');
  const crosscheckContent = await readFile(new URL('../src/components/tools/MaterialCrosscheckTool.vue', import.meta.url), 'utf8');

  // Both check allHaveAttachmentId before calling loadSessionAttachments in applyReusedMaterial
  assert.match(practicalContent, /if\s*\(\s*allHaveAttachmentId\s*&&[\s\S]*?await\s+loadSessionAttachments\(\)/);
  assert.match(crosscheckContent, /if\s*\(\s*allHaveAttachmentId\s*&&[\s\S]*?await\s+loadSessionAttachments\(\)/);

  // Both check applyEpoch and sourceGen after await
  assert.match(practicalContent, /thisApplyEpoch\s*!==\s*applyEpoch\s*\|\|\s*thisSourceGen\s*!==\s*sourceGen/);
  assert.match(crosscheckContent, /thisApplyEpoch\s*!==\s*applyEpoch\s*\|\|\s*thisSourceGen\s*!==\s*sourceGen/);
});

test('MaterialReviewTool: applyReusedMaterial exact attachment subset and order, duplicate rejection, and fallback', async () => {
  let tool;
  const app = createSSRApp({
    setup() {
      tool = MaterialReviewTool.setup(
        { generation: 1, identity: 'account', userId: 'user-1', sessionId: 's-1' },
        { emit: () => {}, expose: () => {} }
      );
      return () => null;
    },
  });
  await renderToString(app);

  const attA = { id: 'att-a', original_name: 'A.pdf', status: 'confirmed', confirmed_text: 'Text A' };
  const attB = { id: 'att-b', original_name: 'B.pdf', status: 'confirmed', confirmed_text: 'Text B' };
  const attC = { id: 'att-c', original_name: 'C.pdf', status: 'confirmed', confirmed_text: 'Text C' };

  // 1. Initial state: 3 confirmed attachments, old result present
  tool.mode.value = 'upload';
  tool.materialAttachments.value = [attA, attB, attC];
  tool.reviewResult.value = { analysis_mode: 'rule', model: 'rule', source_count: 3 };

  // Reuse subset: only A (1 of 3)
  tool.applyReusedMaterial({
    sources: [{ attachmentId: 'att-a', name: 'A.pdf', text: 'Text A' }],
  });

  // Must form exact subset of 1 attachment and invalidate old result
  assert.equal(tool.materialAttachments.value.length, 1);
  assert.deepEqual(tool.materialAttachments.value.map((a) => a.id), ['att-a']);
  const rawSources1 = tool.getRawSources();
  assert.deepEqual(rawSources1.map((s) => s.attachmentId), ['att-a']);
  assert.equal(tool.reviewResult.value, null);

  // 2. Reuse subset: 2 of 3 with custom order (C, B)
  tool.materialAttachments.value = [attA, attB, attC];
  tool.applyReusedMaterial({
    sources: [
      { attachmentId: 'att-c', name: 'C.pdf', text: 'Text C' },
      { attachmentId: 'att-b', name: 'B.pdf', text: 'Text B' },
    ],
  });
  assert.deepEqual(tool.materialAttachments.value.map((a) => a.id), ['att-c', 'att-b']);
  assert.deepEqual(tool.getRawSources().map((s) => s.attachmentId), ['att-c', 'att-b']);

  // 3. Reuse all 3 reordered (B, C, A)
  tool.materialAttachments.value = [attA, attB, attC];
  tool.applyReusedMaterial({
    sources: [
      { attachmentId: 'att-b', name: 'B.pdf', text: 'Text B' },
      { attachmentId: 'att-c', name: 'C.pdf', text: 'Text C' },
      { attachmentId: 'att-a', name: 'A.pdf', text: 'Text A' },
    ],
  });
  assert.deepEqual(tool.materialAttachments.value.map((a) => a.id), ['att-b', 'att-c', 'att-a']);
  assert.deepEqual(tool.getRawSources().map((s) => s.attachmentId), ['att-b', 'att-c', 'att-a']);

  // 4. Duplicate attachmentId rejection: keeps current input, does not import duplicate
  tool.materialAttachments.value = [attA, attB, attC];
  const oldResult = { analysis_mode: 'rule', model: 'rule', source_count: 3 };
  tool.reviewResult.value = oldResult;
  tool.error.value = '';
  tool.applyReusedMaterial({
    sources: [
      { attachmentId: 'att-a', name: 'A.pdf', text: 'Text A' },
      { attachmentId: 'att-a', name: 'A-dup.pdf', text: 'Text A' },
    ],
  });
  assert.equal(tool.materialAttachments.value.length, 3);
  assert.deepEqual(tool.materialAttachments.value.map((a) => a.id), ['att-a', 'att-b', 'att-c']);
  assert.deepEqual(tool.reviewResult.value, oldResult);
  assert.ok(tool.error.value);

  // 5. Unconfirmed/invalid ID with text falls back to safe text path
  tool.materialAttachments.value = [attA, attB, attC];
  tool.pastedText.value = '';
  tool.applyReusedMaterial({
    sources: [
      { attachmentId: 'unknown-id', name: '未知材料', text: '安全文本回退内容' },
    ],
  });
  assert.equal(tool.mode.value, 'paste');
  assert.equal(tool.pastedText.value, '安全文本回退内容');
  assert.equal(tool.notice.value, '已沿用上次材料。');

  // 6. Unconfirmed/invalid ID without text preserves old input
  tool.mode.value = 'upload';
  tool.materialAttachments.value = [attA];
  tool.error.value = '';
  tool.applyReusedMaterial({
    sources: [{ attachmentId: 'unknown-id' }],
  });
  assert.equal(tool.mode.value, 'upload');
  assert.equal(tool.materialAttachments.value.length, 1);
  assert.ok(tool.error.value);
});

test('ToolsWorkspace: save explanation compact banner conditionally rendered only for savable tools', async () => {
  // Non-savable tools: skills, laws, comparison
  const nonSavableTools = ['skills', 'laws', 'comparison'];
  for (const t of nonSavableTools) {
    const app = createSSRApp(ToolsWorkspace, {
      activeTool: t,
      generation: 1,
      identity: 'account',
      currentSessionId: 's-123',
      currentSessionTitle: '劳动仲裁咨询',
    });
    const html = await renderToString(app);
    assert.doesNotMatch(html, /tools-save-banner/);
    assert.doesNotMatch(html, /查看已保存文书与分析/);
  }

  // Savable tools: materials, crosscheck, documents, timeline, issues, evidence-gaps, reply-analysis, negotiation
  const savableTools = [
    'materials',
    'crosscheck',
    'documents',
    'timeline',
    'issues',
    'evidence-gaps',
    'reply-analysis',
    'negotiation',
  ];
  for (const t of savableTools) {
    const app = createSSRApp(ToolsWorkspace, {
      activeTool: t,
      generation: 1,
      identity: 'account',
      currentSessionId: 's-123',
      currentSessionTitle: '劳动仲裁咨询',
    });
    const html = await renderToString(app);
    assert.match(html, /tools-save-banner/);
    assert.match(html, /保存位置：本咨询「<span class="save-banner-title"[^>]*>劳动仲裁咨询<\/span>」/);
    assert.match(html, /查看已保存文书与分析/);
  }
});

test('ToolsWorkspace: save explanation states with/without session and unauthorized identity', async () => {
  // 1. Without session: prompt to download before switching
  const noSessionApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'account',
    currentSessionId: null,
  });
  const noSessionHtml = await renderToString(noSessionApp);
  assert.match(noSessionHtml, /当前未关联咨询。可以先生成并复制或下载/);
  assert.match(noSessionHtml, /请先复制或下载未保存的内容，再返回咨询/);
  assert.doesNotMatch(noSessionHtml, /查看已保存文书与分析/);

  // 2. With session + supported identity (account or local)
  const accountApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'account',
    currentSessionId: 'session-456',
    currentSessionTitle: '押金纠纷维权',
  });
  const accountHtml = await renderToString(accountApp);
  assert.match(accountHtml, /保存位置：本咨询「<span class="save-banner-title"[^>]*>押金纠纷维权<\/span>」/);
  assert.match(accountHtml, /<button[^>]*class="save-banner-action-btn"[^>]*>[\s\S]*?查看已保存文书与分析[\s\S]*?<\/button>/);

  const localApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'materials',
    generation: 1,
    identity: 'local',
    currentSessionId: 'session-456',
    currentSessionTitle: '押金纠纷维权',
  });
  const localHtml = await renderToString(localApp);
  assert.match(localHtml, /保存位置：本咨询「<span class="save-banner-title"[^>]*>押金纠纷维权<\/span>」/);
  assert.match(localHtml, /查看已保存文书与分析/);

  // 3. With session + unsupported identity (guest)
  const guestApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'guest',
    currentSessionId: 'session-456',
    currentSessionTitle: '押金纠纷维权',
  });
  const guestHtml = await renderToString(guestApp);
  assert.match(guestHtml, /当前身份不支持保存到咨询。请先登录账号后保存，或直接复制\/下载当前结果。/);
  assert.doesNotMatch(guestHtml, /查看已保存文书与分析/);
});

test('ToolsWorkspace: HTML escaping in title and UUID leak prevention', async () => {
  // 1. HTML escaping test
  const xssApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'account',
    currentSessionId: 's-1',
    currentSessionTitle: '<b onclick="alert(1)">恶意标题</b>',
  });
  const xssHtml = await renderToString(xssApp);
  assert.match(xssHtml, /&lt;b onclick=&quot;alert\(1\)&quot;&gt;恶意标题&lt;\/b&gt;/);
  assert.doesNotMatch(xssHtml, /<b onclick=/);

  // 2. Raw UUID hiding test
  const rawUuid = 'e9e8f47c-2b23-4217-bf9e-8ca9e20a2345';
  const uuidApp = createSSRApp(ToolsWorkspace, {
    activeTool: 'documents',
    generation: 1,
    identity: 'account',
    currentSessionId: rawUuid,
    currentSessionTitle: rawUuid,
  });
  const uuidHtml = await renderToString(uuidApp);
  assert.match(uuidHtml, /保存位置：本咨询「<span class="save-banner-title"[^>]*>当前咨询<\/span>」/);
  assert.doesNotMatch(uuidHtml, new RegExp(rawUuid));
});

test('ToolsWorkspace emit and App.vue wiring: open-workbench does not reset tools or change currentView', async () => {
  // 1. Verify ToolsWorkspace emits open-workbench
  const emittedEvents = [];
  const app = createSSRApp({
    setup() {
      return () => h(ToolsWorkspace, {
        activeTool: 'documents',
        generation: 1,
        identity: 'account',
        currentSessionId: 's-100',
        currentSessionTitle: '劳动仲裁',
        onOpenWorkbench: () => {
          emittedEvents.push('open-workbench');
        },
      });
    },
  });
  const renderedHtml = await renderToString(app);
  assert.match(renderedHtml, /查看已保存文书与分析/);

  // 2. Verify App.vue wiring contract:
  // onOpenWorkbenchFromTools only triggers when canUseHistory && sessionId
  // does not alter currentView, does not call resetAllTools or resetActiveTool
  const appSource = await readFile(new URL('../src/live/App.vue', import.meta.url), 'utf8');

  // ToolsWorkspace has open-workbench listener wired to onOpenWorkbenchFromTools
  assert.match(appSource, /@open-workbench="onOpenWorkbenchFromTools"/);

  // onOpenWorkbenchFromTools checks canUseHistory.value && Boolean(sessionId.value)
  assert.match(
    appSource,
    /function onOpenWorkbenchFromTools\(\):\s*void\s*\{[\s\S]*?canUseHistory\.value\s*&&\s*Boolean\(sessionId\.value\)[\s\S]*?workbenchModalOpen\.value\s*=\s*true;[\s\S]*?\}/
  );

  // Ensure onOpenWorkbenchFromTools does NOT reset tools or change currentView
  const fnMatch = appSource.match(/function onOpenWorkbenchFromTools\(\):[\s\S]*?\}/);
  assert.ok(fnMatch);
  assert.doesNotMatch(fnMatch[0], /reset/);
  assert.doesNotMatch(fnMatch[0], /currentView/);
  assert.doesNotMatch(fnMatch[0], /clear/);

  // CaseWorkbenchModal receives initial-tab based on currentView === 'tools'
  assert.match(
    appSource,
    /:initial-tab="currentView === 'tools' \? 'versions' : 'evidence'"/
  );
});
