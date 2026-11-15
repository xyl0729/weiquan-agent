import os

file_path = os.path.join(os.path.dirname(__file__), 'frontend', 'tests', 'practical-skills.test.mjs')
with open(file_path, 'r', encoding='utf-8') as f:
    content = f.read()

# Replace the last test with the updated version
test_start = "test('App.vue switchTool & confirmAction:"
idx = content.find(test_start)
if idx != -1:
    content = content[:idx].rstrip()

new_test = '''
test('App.vue switchTool & confirmAction: practical skill switch asks confirmation, cancel preserves, confirm switches retaining input, new case resets all', async () => {
  let appInstance;
  const app = createSSRApp({
    ...App,
    setup(props, ctx) {
      appInstance = App.setup(props, ctx);
      return appInstance;
    },
  });

  const practicalProps = reactive({
    skillId: 'timeline',
    generation: 1,
    identity: 'account',
    userId: 'u-1',
    sessionId: '11111111-1111-4111-8111-111111111111',
    selectedProviderId: 'qwen',
  });
  let toolInstance;
  const toolApp = createSSRApp({
    setup() {
      toolInstance = PracticalSkillTool.setup(practicalProps, { emit: () => {}, expose: () => {} });
      return () => null;
    },
  });
  await renderToString(toolApp);

  // Initial SSR render to invoke setup
  await renderToString(app);

  // Wire real component setup callbacks to App workspace ref
  appInstance.toolsWorkspaceRef.value = {
    isDirty: () => toolInstance.isDirty.value,
    resetActiveTool: () => toolInstance.reset(),
    resetAllTools: () => toolInstance.reset(),
    getActiveToolRawSources: () => toolInstance.getRawSources(),
  };

  // Set dirty state in practical skill
  appInstance.currentView.value = 'tools';
  appInstance.activeTool.value = 'timeline';
  toolInstance.cards.value[0].text = '买卖合同违约证据文本';
  toolInstance.focusText.value = '违约金梳理';
  toolInstance.result.value = { ...baseResult };
  assert.equal(toolInstance.isDirty.value, true);

  // 1. switchTool to another practical skill -> must trigger confirmation dialog, not silently bypass
  appInstance.switchTool('issues');
  assert.equal(appInstance.confirmation.value?.kind, 'leave-tool');
  assert.equal(appInstance.confirmation.value?.targetTool, 'issues');
  assert.equal(appInstance.confirmation.value?.targetView, 'tools');
  assert.equal(appInstance.activeTool.value, 'timeline', 'activeTool must not change before confirmation');

  // Verify leave-tool modal copy for practical skill switch
  const modalApp = createSSRApp({
    ...App,
    setup(props, ctx) {
      const inst = App.setup(props, ctx);
      inst.currentView.value = 'tools';
      inst.activeTool.value = 'timeline';
      inst.confirmation.value = {
        kind: 'leave-tool',
        targetTool: 'issues',
        targetView: 'tools',
      };
      return inst;
    },
  });
  const dialogHtml = await renderToString(modalApp);
  assert.match(
    dialogHtml,
    /材料和关注点会保留，当前未保存的分析结果将清除，请先保存或下载/,
    'Modal copy for practical skill switch must explain inputs are preserved and results cleared'
  );

  // Verify leave-tool modal copy for other tools switch
  const otherModalApp = createSSRApp({
    ...App,
    setup(props, ctx) {
      const inst = App.setup(props, ctx);
      inst.currentView.value = 'tools';
      inst.activeTool.value = 'materials';
      inst.confirmation.value = {
        kind: 'leave-tool',
        targetTool: 'documents',
        targetView: 'tools',
      };
      return inst;
    },
  });
  const otherDialogHtml = await renderToString(otherModalApp);
  assert.match(
    otherDialogHtml,
    /当前工具中有未保存的输入内容或审阅结果，离开后这些内容将被清空/,
    'Modal copy for other tools switch must retain general clearing notice'
  );

  // 2. Cancellation: leaves state completely unmodified
  appInstance.confirmation.value = null;
  assert.equal(appInstance.activeTool.value, 'timeline');
  assert.equal(toolInstance.cards.value[0].text, '买卖合同违约证据文本');
  assert.equal(toolInstance.focusText.value, '违约金梳理');
  assert.notEqual(toolInstance.result.value, null);

  // 3. Confirmation: confirmAction skips resetActiveTool, switches activeTool, invalidates old result while retaining inputs
  appInstance.switchTool('issues');
  assert.equal(appInstance.confirmation.value?.kind, 'leave-tool');

  await appInstance.confirmAction();
  assert.equal(appInstance.confirmation.value, null);
  assert.equal(appInstance.activeTool.value, 'issues');

  // Reflect active tool switch on PracticalSkillTool props (as template binding does)
  practicalProps.skillId = appInstance.activeTool.value;
  assert.equal(toolInstance.cards.value[0].text, '买卖合同违约证据文本', 'User input cards must be preserved');
  assert.equal(toolInstance.focusText.value, '违约金梳理', 'User input focus must be preserved');
  assert.equal(toolInstance.result.value, null, 'Unsaved result must be cleared by skillId watcher');

  // 4. Switch to non-practical tool (e.g. materials or consultation) -> resets active tool
  toolInstance.cards.value[0].text = '新录入材料';
  appInstance.switchTool('materials');
  assert.equal(appInstance.confirmation.value?.kind, 'leave-tool');
  await appInstance.confirmAction();
  assert.equal(appInstance.activeTool.value, 'materials');
  assert.equal(toolInstance.cards.value[0].text, '', 'Non-practical switch must reset practical skill inputs');

  // 5. Cross-case newCase -> resets all tools
  toolInstance.cards.value[0].text = '案件中临时材料';
  toolInstance.focusText.value = '案件中关注点';
  appInstance.performNewCase();
  assert.equal(toolInstance.cards.value[0].text, '', 'newCase must clear all tool inputs');
  assert.equal(toolInstance.focusText.value, '', 'newCase must clear all tool focus');
  assert.equal(toolInstance.isDirty.value, false);
});
'''

content = content + '\n' + new_test + '\n'
with open(file_path, 'w', encoding='utf-8') as f:
    f.write(content)

print('Updated practical-skills.test.mjs successfully!')
