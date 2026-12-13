import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';
import { createSSRApp } from 'vue';
import { renderToString } from 'vue/server-renderer';

let server;
let workbenchApi;
let useCaseWorkbenchModule;
let CaseWorkbenchModal;

const originalFetch = globalThis.fetch;

before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: 'custom',
  });
  workbenchApi = await server.ssrLoadModule('/src/api/workbench.ts');
  useCaseWorkbenchModule = await server.ssrLoadModule('/src/composables/useCaseWorkbench.ts');
  CaseWorkbenchModal = (await server.ssrLoadModule('/src/live/CaseWorkbenchModal.vue')).default;
});

after(async () => {
  globalThis.fetch = originalFetch;
  await server?.close();
});

test('workbench validators: validateWorkbenchResponse validates full schema', () => {
  const validData = {
    session_id: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
    latest_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
    revision: 2,
    evidence: [
      {
        id: '41d9c002-e41f-4f0c-b93e-78ed53e59007',
        name: '微信聊天记录截图',
        purpose: '证明确认退款日期',
        status: 'collected',
        attachment_id: '41d9c003-e41f-4f0c-b93e-78ed53e59007',
        notes: '第3段明确承诺9月30日退还',
      },
    ],
    reminders: [
      {
        id: '41d9c004-e41f-4f0c-b93e-78ed53e59007',
        title: '催告期届满核对款项',
        date: '2026-10-31',
        done: false,
      },
    ],
    versions: [
      {
        id: '41d9c005-e41f-4f0c-b93e-78ed53e59007',
        title: '退款申请书初稿',
        body: '退款申请书正文内容',
        created_at: '2026-10-25T10:00:00Z',
        source_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007',
        kind: 'refund_request',
      },
    ],
    updated_at: '2026-10-25T10:00:00Z',
  };

  const parsed = workbenchApi.validateWorkbenchResponse(validData);
  assert.equal(parsed.session_id, '41d9c000-e41f-4f0c-b93e-78ed53e59007');
  assert.equal(parsed.revision, 2);
  assert.equal(parsed.evidence.length, 1);
  assert.equal(parsed.reminders.length, 1);
  assert.equal(parsed.versions.length, 1);
});

test('workbench validators: reject invalid evidence or reminders', () => {
  assert.throws(() => {
    workbenchApi.validateWorkbenchResponse({
      session_id: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      evidence: [{ id: '123' /* missing name, purpose, status */ }],
    });
  });

  assert.throws(() => {
    workbenchApi.validateWorkbenchResponse({
      session_id: '41d9c000-e41f-4f0c-b93e-78ed53e59007',
      evidence: [],
      reminders: [{ id: '41d9c004-e41f-4f0c-b93e-78ed53e59007', title: 'test', date: 'invalid-date' }],
    });
  });
});

test('version metadata is validated before displaying or sending saved usage conditions', async () => {
  const version = { id: '41d9c005-e41f-4f0c-b93e-78ed53e59007', title: '沟通消息', body: '请告知发送时间。',
    created_at: '2026-11-15T00:00:00Z', source_turn_id: '41d9c001-e41f-4f0c-b93e-78ed53e59007' };
  for (const metadata of [{ output_format: 'approved' }, { notice: 123 }, { missing_fields: [123] },
    { notice: '长'.repeat(8001) }, { missing_fields: Array(51).fill('待补') },
    { professional_approved: true }]) {
    assert.throws(() => workbenchApi.validateDocumentVersionItem({ ...version, metadata }));
    await assert.rejects(workbenchApi.createWorkbenchVersion('41d9c000-e41f-4f0c-b93e-78ed53e59007', {
      expected_latest_turn_id: version.source_turn_id, expected_revision: 0,
      title: version.title, body: version.body, metadata,
    }), /使用提示或输出格式无效/);
  }
  assert.equal(workbenchApi.validateDocumentVersionItem(version).metadata, undefined);
});

test('saved version preserves long usage notices through creation and workbench reload', async () => {
  const sessionId = '41d9c000-e41f-4f0c-b93e-78ed53e59007';
  const turnId = '41d9c001-e41f-4f0c-b93e-78ed53e59007';
  const previousFetch = globalThis.fetch;
  try {
    for (const length of [5000, 8000]) {
      const notice = `${'待'.repeat(length - 6)}原句末尾保留`;
      let storedVersion;
      globalThis.fetch = async (path, options) => {
        if (options.method === 'POST') {
          assert.equal(path, `/api/sessions/${sessionId}/workbench/versions`);
          const payload = JSON.parse(options.body);
          storedVersion = {
            id: '41d9c005-e41f-4f0c-b93e-78ed53e59007', title: payload.title, body: payload.body,
            metadata: payload.metadata, source_turn_id: turnId, created_at: '2026-11-15T00:00:00Z',
          };
          return new Response(JSON.stringify(storedVersion), { status: 200 });
        }
        assert.equal(options.method, 'GET');
        assert.equal(path, `/api/sessions/${sessionId}/workbench`);
        return new Response(JSON.stringify({ session_id: sessionId, latest_turn_id: turnId,
          revision: 1, evidence: [], reminders: [], versions: [storedVersion], updated_at: null }), { status: 200 });
      };
      const created = await workbenchApi.createWorkbenchVersion(sessionId, {
        expected_latest_turn_id: turnId, expected_revision: 0, title: '沟通消息', body: '请告知发送时间。',
        metadata: { output_format: 'communication', notice, missing_fields: ['发送时间'] },
      });
      assert.equal(created.metadata.notice, notice);
      const reloaded = await workbenchApi.getWorkbench(sessionId);
      assert.equal(reloaded.versions[0].metadata.notice, notice);
      assert.equal(workbenchApi.formatVersionUsageConditions(reloaded.versions[0].metadata),
        `使用说明：${notice}\n待补信息：发送时间`);
    }
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test('contract review validator and text formatter', () => {
  const validContractReview = {
    notice: '审查完成',
    sources: [
      {
        source_id: 'src-1',
        name: '租房合同文本',
        findings: [
          {
            paragraph: 5,
            quote: '甲方有权单方无条件扣除全部押金且无需说明理由。',
            issue: '涉嫌免除自身法定责任、加重消费者责任的不合理格式条款。',
            question: '双方在履约中是否存在口头或微信补充约定？',
            suggestion: '建议补充违约责任对称约定，依据民法典格式条款效力规定主张该条款无效。',
          },
        ],
      },
    ],
  };

  const parsed = workbenchApi.validateContractReviewResponse(validContractReview);
  assert.equal(parsed.sources.length, 1);
  assert.equal(parsed.sources[0].findings[0].paragraph, 5);

  const formatted = workbenchApi.formatContractReviewAsText(parsed);
  assert.ok(formatted.includes('合同风险审查意见'));
  assert.ok(formatted.includes('甲方有权单方无条件扣除全部押金'));
  assert.ok(formatted.includes('建议补充违约责任对称约定'));
  assert.ok(formatted.includes(validContractReview.notice));
});

test('computeLineDiff produces plain text structured differences without HTML', () => {
  const textA = '第一行\n第二行 原文\n第三行';
  const textB = '第一行\n第二行 修改\n第三行\n第四行 新增';

  const diff = useCaseWorkbenchModule.computeLineDiff(textA, textB);
  assert.ok(Array.isArray(diff));
  // No HTML tags injected
  for (const item of diff) {
    assert.equal(item.text.includes('<span'), false);
    assert.equal(item.text.includes('</span>'), false);
  }
  assert.ok(diff.some((d) => d.type === 'removed' && d.text.includes('原文')));
  assert.ok(diff.some((d) => d.type === 'added' && d.text.includes('修改')));
  assert.ok(diff.some((d) => d.type === 'added' && d.text.includes('新增')));
});

test('SSR rendering: workbench prerequisite follows actual session props', async () => {
  const {createConsultation}=await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const session=createConsultation({});
  session.identity.value='guest';
  const guestHtml=await renderToString(createSSRApp(CaseWorkbenchModal,{session,canUseWorkbench:false}));
  assert.ok(guestHtml.includes('需要登录账号'));
  assert.ok(!guestHtml.includes('证据名称'));
  session.identity.value='account';
  session.account.value={user:{id:'user-1'}};
  const html=await renderToString(createSSRApp(CaseWorkbenchModal,{session,canUseWorkbench:true}));
  assert.ok(html.includes('请先选择具体案件'));
});

test('CaseWorkbenchModal: initialTab defaults to evidence, and switches to versions when initialTab=versions', async () => {
  const { createConsultation } = await server.ssrLoadModule('/src/composables/useConsultation.ts');
  const session = createConsultation({});
  session.identity.value = 'account';
  session.account.value = { user: { id: 'user-1' } };
  session.sessionId.value = '41d9c000-e41f-4f0c-b93e-78ed53e59007';

  // 1. Default initialTab is 'evidence'
  const defaultHtml = await renderToString(createSSRApp(CaseWorkbenchModal, {
    session,
    canUseWorkbench: true,
  }));
  assert.ok(defaultHtml.includes('evidence-pane'), 'must render evidence pane by default');
  assert.ok(!defaultHtml.includes('versions-pane'), 'must not render versions pane when on evidence tab');

  // 2. Explicit initialTab: 'versions'
  const versionsHtml = await renderToString(createSSRApp(CaseWorkbenchModal, {
    session,
    canUseWorkbench: true,
    initialTab: 'versions',
  }));
  assert.ok(versionsHtml.includes('versions-pane'), 'must render versions pane when initialTab is versions');
  assert.ok(!versionsHtml.includes('evidence-pane'), 'must not render evidence pane when on versions tab');
});
