import assert from 'node:assert/strict';
import { after, before, beforeEach, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let http;
let clientModule;
let useCaseActionsModule;
let useConsultationModule;

const SESSION_UUID = '7a4b8202-72f9-4d1c-9756-9da7944ce3b5';
const SESSION_UUID_2 = '8b5c9313-83fa-4e2d-a867-0eb8055df4c6';
const TURN_UUID = '30c8bff0-d30e-4efb-9a2d-67dc42d48ff6';
const PLAN_TURN_UUID = '41d9c001-e41f-4f0c-b93e-78ed53e59007';

const validActionsResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  scenario_id: 'deposit_deduction',
  plan_turn_id: PLAN_TURN_UUID,
  unavailable_reason: null,
  actions: [
    {
      order: 1,
      text: '固定退租交接凭据与房屋原状照片',
      status: 'pending',
      notes: '',
      revision: 0,
      updated_at: null,
      completed_at: null,
    },
    {
      order: 2,
      text: '向房东发送书面催告退款函',
      status: 'in_progress',
      notes: '已于微信发送催告函，对方未回复',
      revision: 1,
      updated_at: '2026-10-24T10:00:00Z',
      completed_at: null,
    },
    {
      order: 3,
      text: '向调解委员会申请退费调解',
      status: 'done',
      notes: '调解成功，双方达成退还1500元协议',
      revision: 2,
      updated_at: '2026-10-24T11:00:00Z',
      completed_at: '2026-10-24T11:00:00Z',
    },
  ],
};

const unavailableActionsResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  scenario_id: 'deposit_deduction',
  plan_turn_id: null,
  unavailable_reason: '事实更正待重新计算，当前暂无可办理行动方案。',
  actions: [],
};

const validExportResponse = {
  session_id: SESSION_UUID,
  latest_turn_id: TURN_UUID,
  plan_turn_id: PLAN_TURN_UUID,
  filename: `weiquan-case-${SESSION_UUID}.md`,
  media_type: 'text/markdown',
  content: '# 维权案件摘要\n\n- 案件编号：' + SESSION_UUID + '\n- 当前适用方案已形成',
  generated_at: '2026-10-24T11:30:00Z',
};

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  http = await server.ssrLoadModule('/src/api/http.js');
  clientModule = await server.ssrLoadModule('/src/api/client.ts');
  useConsultationModule = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  useCaseActionsModule = await server.ssrLoadModule('/src/composables/useCaseActions.ts').catch(() => null);
});

after(async () => {
  await server?.close();
});

test('1. validateSessionActions accepts valid response and rejects invalid shapes', () => {
  assert.ok(http.validateSessionActions, 'http.validateSessionActions must be defined');
  const parsed = http.validateSessionActions({ ...validActionsResponse });
  assert.equal(parsed.session_id, SESSION_UUID);
  assert.equal(parsed.actions.length, 3);
  assert.equal(parsed.actions[0].status, 'pending');

  // Rejects invalid UUID
  assert.throws(() => http.validateSessionActions({ ...validActionsResponse, session_id: 'invalid-uuid' }));

  // Rejects invalid status in actions
  assert.throws(() => http.validateSessionActions({
    ...validActionsResponse,
    actions: [{ ...validActionsResponse.actions[0], status: 'finished' }],
  }));

  // Rejects negative revision
  assert.throws(() => http.validateSessionActions({
    ...validActionsResponse,
    actions: [{ ...validActionsResponse.actions[0], revision: -1 }],
  }));

  // Rejects notes exceeding 1000 characters
  assert.throws(() => http.validateSessionActions({
    ...validActionsResponse,
    actions: [{ ...validActionsResponse.actions[0], notes: 'x'.repeat(1001) }],
  }));

  // Accepts unavailable response without plan
  const unavail = http.validateSessionActions({ ...unavailableActionsResponse });
  assert.equal(unavail.plan_turn_id, null);
  assert.equal(unavail.actions.length, 0);
  assert.equal(unavail.unavailable_reason, '事实更正待重新计算，当前暂无可办理行动方案。');
});

test('2. updateSessionAction validates payload before network call', async () => {
  assert.ok(http.updateSessionAction, 'http.updateSessionAction must be defined');

  // Missing required UUIDs or order
  await assert.rejects(() => http.updateSessionAction(SESSION_UUID, {
    expected_latest_turn_id: 'invalid',
    plan_turn_id: PLAN_TURN_UUID,
    order: 1,
    expected_revision: 0,
    status: 'in_progress',
  }));

  // Missing both status and notes
  await assert.rejects(() => http.updateSessionAction(SESSION_UUID, {
    expected_latest_turn_id: TURN_UUID,
    plan_turn_id: PLAN_TURN_UUID,
    order: 1,
    expected_revision: 0,
  }));

  // Negative revision
  await assert.rejects(() => http.updateSessionAction(SESSION_UUID, {
    expected_latest_turn_id: TURN_UUID,
    plan_turn_id: PLAN_TURN_UUID,
    order: 1,
    expected_revision: -1,
    status: 'in_progress',
  }));
});

test('3. getSessionExport validates filename and prevents directory traversal', () => {
  assert.ok(http.validateSessionExport, 'http.validateSessionExport must be defined');
  const valid = http.validateSessionExport({ ...validExportResponse });
  assert.equal(valid.filename, `weiquan-case-${SESSION_UUID}.md`);

  // Path traversal in filename must be rejected
  assert.throws(() => http.validateSessionExport({
    ...validExportResponse,
    filename: '../../etc/passwd.md',
  }));
  assert.throws(() => http.validateSessionExport({
    ...validExportResponse,
    filename: 'foo/bar.md',
  }));
  assert.throws(() => http.validateSessionExport({
    ...validExportResponse,
    filename: 'foo\\\\bar.md',
  }));
  assert.throws(() => http.validateSessionExport({
    ...validExportResponse,
    filename: 'evil.exe',
  }));
});

test('4. 409 conflict returns ApiError with informative message', async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () => new Response(JSON.stringify({
      detail: { code: 'action_conflict', message: 'Action revision conflict' }
    }), { status: 409, headers: { 'Content-Type': 'application/json' } });

    await assert.rejects(
      () => http.updateSessionAction(SESSION_UUID, {
        expected_latest_turn_id: TURN_UUID,
        plan_turn_id: PLAN_TURN_UUID,
        order: 1,
        expected_revision: 0,
        status: 'in_progress',
      }),
      (err) => err.status === 409 && typeof err.userMessage === 'string' && err.userMessage.length > 0
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('5. Composable: 无方案不凭空生成 (no plan does not fabricate actions)', async () => {
  assert.ok(useCaseActionsModule?.createCaseActions, 'createCaseActions must be defined');
  const mockClient = {
    getSessionActions: async () => unavailableActionsResponse,
    updateSessionAction: async () => unavailableActionsResponse,
    getSessionExport: async () => validExportResponse,
  };

  const session = useConsultationModule.createConsultation({
    ...clientModule,
    ...mockClient,
  });
  session.identity.value = 'account';
  session.sessionId.value = SESSION_UUID;

  const actionsManager = useCaseActionsModule.createCaseActions(session, mockClient);
  await actionsManager.loadActions(SESSION_UUID);

  assert.equal(actionsManager.actionsData.value?.plan_turn_id, null);
  assert.equal(actionsManager.actionsData.value?.actions.length, 0);
  assert.equal(actionsManager.hasApplicablePlan.value, false);
  assert.equal(
    actionsManager.unavailableReason.value,
    '事实更正待重新计算，当前暂无可办理行动方案。'
  );
});

test('6. Composable: 409保留本地未保存编辑 (409 retains local unsaved edits)', async () => {
  const mockClient = {
    getSessionActions: async () => validActionsResponse,
    updateSessionAction: async () => {
      const err = new http.ApiError({
        code: 'action_conflict',
        status: 409,
        message: 'Conflict',
        userMessage: '记录已被修改或案情已更新，请刷新核对后重试。',
      });
      throw err;
    },
    getSessionExport: async () => validExportResponse,
  };

  const session = useConsultationModule.createConsultation({
    ...clientModule,
    ...mockClient,
  });
  session.identity.value = 'account';
  session.sessionId.value = SESSION_UUID;

  const actionsManager = useCaseActionsModule.createCaseActions(session, mockClient);
  await actionsManager.loadActions(SESSION_UUID);

  // User edits order 1
  actionsManager.editAction(1, { status: 'in_progress', notes: '已联系客服记录中' });
  assert.equal(actionsManager.localEdits[1]?.notes, '已联系客服记录中');
  assert.equal(actionsManager.localEdits[1]?.modified, true);

  // Attempt save -> fails with 409
  await assert.rejects(() => actionsManager.saveAction(1));

  // Edit must be retained! Not cleared or overwritten
  assert.equal(actionsManager.localEdits[1]?.notes, '已联系客服记录中');
  assert.equal(actionsManager.localEdits[1]?.status, 'in_progress');
  assert.equal(actionsManager.localEdits[1]?.modified, true);
  assert.ok(actionsManager.actionsError.value.includes('核对') || actionsManager.actionsError.value.includes('刷新'));
});

test('7. Composable: 退出/换案晚响应不回填 (late responses do not backfill on switch/logout)', async () => {
  let resolveSlowActions;
  const slowPromise = new Promise((resolve) => {
    resolveSlowActions = resolve;
  });

  const mockClient = {
    getSessionActions: async (id) => {
      if (id === SESSION_UUID) {
        await slowPromise;
        return validActionsResponse;
      }
      return { ...validActionsResponse, session_id: SESSION_UUID_2 };
    },
    updateSessionAction: async () => validActionsResponse,
    getSessionExport: async () => validExportResponse,
  };

  const session = useConsultationModule.createConsultation({
    ...clientModule,
    ...mockClient,
  });
  session.identity.value = 'account';
  session.sessionId.value = SESSION_UUID;

  const actionsManager = useCaseActionsModule.createCaseActions(session, mockClient);

  // Start slow load for SESSION_UUID
  const loadPromise = actionsManager.loadActions(SESSION_UUID);

  // Switch session to SESSION_UUID_2 immediately
  session.sessionId.value = SESSION_UUID_2;

  // Now resolve the slow request for SESSION_UUID
  resolveSlowActions();
  await loadPromise;

  // The late response for SESSION_UUID must NOT backfill actionsData!
  assert.notEqual(actionsManager.actionsData.value?.session_id, SESSION_UUID);
});

test('8. Composable: 操作不影响草稿和附件 (draft and attachments remain untouched)', async () => {
  const mockClient = {
    getSessionActions: async () => validActionsResponse,
    updateSessionAction: async () => validActionsResponse,
    getSessionExport: async () => validExportResponse,
  };

  const session = useConsultationModule.createConsultation({
    ...clientModule,
    ...mockClient,
  });
  session.identity.value = 'account';
  session.sessionId.value = SESSION_UUID;
  session.draft.value = '正在输入的咨询草稿文字...';
  session.attachments.value = [{
    id: 'a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d',
    status: 'confirmed',
    original_name: 'rent_contract.pdf',
    media_type: 'application/pdf',
    size_bytes: 1024,
    page_count: 1,
    extraction_method: 'direct_text',
    warnings: [],
    confirmed_text: '租赁合同',
  }];

  const actionsManager = useCaseActionsModule.createCaseActions(session, mockClient);

  // Load actions, edit, save
  await actionsManager.loadActions(SESSION_UUID);
  actionsManager.editAction(1, { status: 'in_progress', notes: '测试记录' });
  await actionsManager.saveAction(1);

  // Load export
  await actionsManager.loadExport(SESSION_UUID);

  // Verify draft and attachments were untouched throughout
  assert.equal(session.draft.value, '正在输入的咨询草稿文字...');
  assert.equal(session.attachments.value.length, 1);
  assert.equal(session.attachments.value[0].original_name, 'rent_contract.pdf');
});

test('9. Composable: 导出只在显式下载时触发，且文件名受安全约束', async () => {
  let downloadTriggered = false;
  let downloadedFilename = '';
  let downloadedContent = '';

  const mockDownloadAdapter = (blob, safeFilename) => {
    downloadTriggered = true;
    downloadedFilename = safeFilename;
    blob.text().then(text => { downloadedContent = text; });
  };

  const mockClient = {
    getSessionActions: async () => validActionsResponse,
    updateSessionAction: async () => validActionsResponse,
    getSessionExport: async () => ({
      ...validExportResponse,
      filename: '../../malicious-path.md', // Server returned unsafe path
    }),
  };

  const session = useConsultationModule.createConsultation({
    ...clientModule,
    ...mockClient,
  });
  session.identity.value = 'account';
  session.sessionId.value = SESSION_UUID;

  const actionsManager = useCaseActionsModule.createCaseActions(session, mockClient, {
    downloadAdapter: mockDownloadAdapter,
  });

  // Step 1: Loading export MUST NOT trigger download!
  await actionsManager.loadExport(SESSION_UUID);
  assert.equal(downloadTriggered, false, 'Download must NOT trigger automatically when loading export preview');
  assert.ok(actionsManager.exportData.value?.content.includes('维权案件摘要'));

  // Step 2: Explicitly trigger download
  actionsManager.downloadCurrentExport();
  assert.equal(downloadTriggered, true, 'Download must trigger when explicitly requested');
  // Malicious path in filename must have been sanitized to a safe filename
  assert.ok(!downloadedFilename.includes('/'));
  assert.ok(!downloadedFilename.includes('\\'));
  assert.ok(downloadedFilename.endsWith('.md'));
});

test('10. CaseDetails renders action and export text buttons only when canUseActions is true', async () => {
  const CaseDetailsComp = (await server.ssrLoadModule('/src/live/CaseDetails.vue')).default;

  // Case 1: canUseActions is false -> buttons must not be rendered
  const htmlWithout = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseActions: false,
      latestResponse: {
        case_facts: [{ label: '测试事实', value: '测试值' }],
      },
    })
  );
  assert.equal(htmlWithout.includes('行动记录'), false);
  assert.equal(htmlWithout.includes('导出摘要'), false);

  // Case 2: canUseActions is true -> buttons must be rendered
  const htmlWith = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseActions: true,
      actionsDisabled: false,
      latestResponse: {
        case_facts: [{ label: '测试事实', value: '测试值' }],
      },
    })
  );
  assert.ok(htmlWith.includes('行动记录'));
  assert.ok(htmlWith.includes('导出摘要'));
  assert.ok(htmlWith.includes('action-record-btn'));
  assert.ok(htmlWith.includes('export-summary-btn'));

  // Case 3: actionsDisabled is true -> buttons rendered with disabled attribute
  const htmlDisabled = await renderToString(
    createSSRApp(CaseDetailsComp, {
      canUseActions: true,
      actionsDisabled: true,
      latestResponse: {
        case_facts: [{ label: '测试事实', value: '测试值' }],
      },
    })
  );
  assert.match(htmlDisabled, /class="[^"]*action-record-btn[^"]*"[^>]*disabled/);
  assert.match(htmlDisabled, /class="[^"]*export-summary-btn[^"]*"[^>]*disabled/);
});

test('11. ActionsRecordModal renders disclaimer, steps, labels, and empty guidance', async () => {
  const ActionsModalComp = (await server.ssrLoadModule('/src/live/ActionsRecordModal.vue')).default;

  // Render with valid actions
  const htmlValid = await renderToString(
    createSSRApp(ActionsModalComp, {
      actionsData: validActionsResponse,
      loading: false,
      error: '',
      notice: '',
      busy: false,
      savingOrder: null,
      localEdits: {},
    })
  );
  assert.ok(htmlValid.includes('保存个人办理记录，不会替你执行操作或调用模型'));
  assert.ok(htmlValid.includes('aria-label="第1步进度"'));
  assert.ok(htmlValid.includes('aria-label="第1步办理结果"'));
  assert.ok(htmlValid.includes('aria-label="保存第1步记录"'));
  assert.ok(htmlValid.includes('固定退租交接凭据与房屋原状照片'));

  // Render with unavailable actions
  const htmlUnavail = await renderToString(
    createSSRApp(ActionsModalComp, {
      actionsData: unavailableActionsResponse,
      loading: false,
      error: '',
      notice: '',
      busy: false,
      savingOrder: null,
      localEdits: {},
    })
  );
  assert.ok(htmlUnavail.includes('事实更正待重新计算，当前暂无可办理行动方案。'));
  assert.ok(htmlUnavail.includes('返回对话继续沟通'));
  assert.equal(htmlUnavail.includes('第1步进度'), false);
});

test('12. ExportSummaryModal renders pure text preview and disclaimer, no v-html', async () => {
  const ExportModalComp = (await server.ssrLoadModule('/src/live/ExportSummaryModal.vue')).default;

  const html = await renderToString(
    createSSRApp(ExportModalComp, {
      exportData: validExportResponse,
      loading: false,
      error: '',
      busy: false,
    })
  );
  assert.ok(html.includes('仅摘要与材料目录，不含原件和未发送材料'));
  assert.ok(html.includes('下载Markdown'));
  assert.ok(html.includes(`weiquan-case-${SESSION_UUID}.md`));
  // Pure text textarea
  assert.ok(html.includes('export-preview-textarea'));
  assert.ok(html.includes('aria-label="案件摘要纯文本预览"'));
});

test('13. ActionsRecordModal distinguishes error from empty plan, and renders retry button on error without showing empty box', async () => {
  const ActionsModalComp = (await server.ssrLoadModule('/src/live/ActionsRecordModal.vue')).default;

  // When error is present, must show error and retry button, but MUST NOT show "当前暂无可编辑的行动方案"
  const htmlError = await renderToString(
    createSSRApp(ActionsModalComp, {
      actionsData: null,
      loading: false,
      error: '网络异常，加载行动记录失败',
      notice: '',
      busy: false,
      savingOrder: null,
      localEdits: {},
    })
  );
  assert.ok(htmlError.includes('网络异常，加载行动记录失败'));
  assert.ok(htmlError.includes('重试加载'));
  assert.equal(htmlError.includes('当前暂无可编辑的行动方案'), false, 'Error state must not falsely display "no plan" box');

  // When loading is active without data, must show loading and MUST NOT show "当前暂无可编辑的行动方案"
  const htmlLoading = await renderToString(
    createSSRApp(ActionsModalComp, {
      actionsData: null,
      loading: true,
      error: '',
      notice: '',
      busy: false,
      savingOrder: null,
      localEdits: {},
    })
  );
  assert.ok(htmlLoading.includes('正在加载当前行动建议与办理记录'));
  assert.equal(htmlLoading.includes('当前暂无可编辑的行动方案'), false, 'Loading state must not falsely display "no plan" box');
});

test('14. ExportSummaryModal layout has non-wrapping meta-labels and download button in footer', async () => {
  const ExportModalComp = (await server.ssrLoadModule('/src/live/ExportSummaryModal.vue')).default;

  const html = await renderToString(
    createSSRApp(ExportModalComp, {
      exportData: validExportResponse,
      loading: false,
      error: '',
      busy: false,
    })
  );
  // Contains .meta-label with file name
  assert.ok(html.includes('meta-label') && html.includes('文件名称：'));
  assert.ok(html.includes('class="meta-val filename-val"'));
  assert.ok(html.includes('export-modal-footer'));
  assert.ok(html.includes('下载Markdown'));
  assert.ok(html.includes('关闭'));
});
