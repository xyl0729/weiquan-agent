import assert from 'node:assert/strict';
import { test } from 'node:test';
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, rmSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
import { createServer } from 'vite';

const FRONTEND_DIR = fileURLToPath(new URL('..', import.meta.url));

function findBrowserPath() {
  const candidates = [
    process.env.CHROME_PATH,
    process.env.BROWSER_PATH,
    // Windows
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    // Linux (GitHub Actions ubuntu-latest & standard distros)
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/microsoft-edge',
    // macOS
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  ].filter(Boolean);
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  throw new Error('Neither Edge nor Chrome/Chromium was found');
}

async function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

async function getWsUrl(port) {
  for (let i = 0; i < 150; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`);
      const data = await res.json();
      if (data.webSocketDebuggerUrl) return data.webSocketDebuggerUrl;
    } catch {
      await new Promise(r => setTimeout(r, 200));
    }
  }
  throw new Error(`CDP connection to port ${port} timed out`);
}

class CdpClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 1;
    this.pending = new Map();
  }

  async connect() {
    return new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
      this.ws.onmessage = (event) => {
        const msg = JSON.parse(event.data);
        if (msg.id && this.pending.has(msg.id)) {
          const { resolve, reject } = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          if (msg.error) reject(new Error(msg.error.message));
          else resolve(msg.result);
        }
      };
    });
  }

  async send(method, params = {}) {
    const id = this.id++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    try {
      this.ws.close();
    } catch {
      // ignore
    }
  }
}

async function evalInPage(pageClient, expression) {
  const res = await pageClient.send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (res.exceptionDetails) {
    throw new Error(`Eval error: ${JSON.stringify(res.exceptionDetails)}`);
  }
  return res.result?.value;
}

test('Headless browser: verify real rendering of direct_answer and short followup markdown', async (t) => {
  const uid = `${process.pid}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const PROFILE_DIR = resolve(FRONTEND_DIR, `../.tmp/headless-profile-${uid}`);
  const CACHE_DIR = resolve(FRONTEND_DIR, `../.tmp/vite-headless-cache-${uid}`);

  mkdirSync(PROFILE_DIR, { recursive: true });
  mkdirSync(CACHE_DIR, { recursive: true });

  const CDP_PORT = await getFreePort();
  const browserPath = findBrowserPath();
  const browserProc = spawn(browserPath, [
    `--remote-debugging-port=${CDP_PORT}`,
    '--remote-debugging-address=127.0.0.1',
    '--headless=new',
    '--disable-gpu',
    '--disable-extensions',
    '--disable-background-networking',
    '--disable-sync',
    ...(process.platform === 'linux' ? ['--no-sandbox', '--disable-dev-shm-usage'] : []),
    '--no-first-run',
    '--no-default-browser-check',
    '--proxy-bypass-list=<-loopback>',
    `--user-data-dir=${PROFILE_DIR}`,
    'about:blank',
  ]);

  let viteServer;
  let browserClient;
  let pageClient;

  try {
    viteServer = await createServer({
      root: FRONTEND_DIR,
      cacheDir: CACHE_DIR,
      server: { port: 0, strictPort: false, host: '127.0.0.1' },
      appType: 'spa',
    });
    await viteServer.listen();
    const PORT = viteServer.httpServer.address().port;

    const browserWsUrl = await getWsUrl(CDP_PORT);
    browserClient = new CdpClient(browserWsUrl);
    await browserClient.connect();

    const listRes = await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`);
    const targets = await listRes.json();
    let pageTarget = targets.find(t => t.type === 'page');
    let pageWsUrl = pageTarget?.webSocketDebuggerUrl;

    if (!pageWsUrl) {
      const { targetId } = await browserClient.send('Target.createTarget', { url: 'about:blank' });
      pageWsUrl = `ws://127.0.0.1:${CDP_PORT}/devtools/page/${targetId}`;
    }

    pageClient = new CdpClient(pageWsUrl);
    await pageClient.connect();

    await pageClient.send('Page.enable');
    await pageClient.send('Runtime.enable');

    await pageClient.send('Page.navigate', { url: `http://127.0.0.1:${PORT}/static/` });

    // Wait until page settles at the app URL with #root mounted
    let settled = false;
    for (let i = 0; i < 30; i++) {
      await new Promise((r) => setTimeout(r, 300));
      try {
        const href = await evalInPage(pageClient, 'location.href');
        if (href && (href.startsWith(`http://127.0.0.1:${PORT}/static`) || href.startsWith(`http://localhost:${PORT}/static`))) {
          const hasRoot = await evalInPage(pageClient, 'Boolean(document.getElementById("root"))');
          if (hasRoot) {
            settled = true;
            break;
          }
        }
      } catch {}
    }
    assert.equal(settled, true, 'Page failed to settle at target URL');

    // Give main.ts 500ms to complete mounting before we attach test container
    await new Promise((r) => setTimeout(r, 500));

    const testResponse = {
      session_id: 'test-sess',
      turn_id: 'test-turn-1',
      audit_id: 'audit-1',
      followup_round: 0,
      can_ask_more: true,
      status: 'need_more_facts',
      turn_kind: 'unverified_guidance',
      coverage: {
        mode: 'unverified_guidance',
        topic_id: 'pet_dispute',
        topic_label: '宠物买卖与健康纠纷',
        notice: '这是普通处理指引。'
      },
      guidance: {
        direct_answer: [
          '**关于宠物健康纠纷的处理思路**',
          '',
          '宠物购买后短时间内发病，消费者主张权利通常需要重点固定购买时的健康承诺以及就诊凭证。',
          '若商家存在故意隐瞒患病的情况，可能构成民事欺诈。',
          '',
          '1. **核对买卖合同与健康协议**：确认购买时间、疫苗记录及约定的质保期。',
          '2. **固定就医及支付凭证**：病历记录、用药发票与检验报告务必原件留存。',
          '3. **书面要求商家给付方案**：可通过微信或短信要求全额退款或承担诊疗费用。',
          '',
          '恶意代码注入测试：<img onerror="window.__xss_direct=1" src="invalid-img.jpg" />'
        ].join('\n'),
        evidence_now: ['购买凭证', '宠物病历'],
        actions: ['联系商家', '向消协投诉'],
        communication_guide: null,
        limitations: ['本建议为一般参考']
      },
      reply: {
        text: [
          '**短追问补充意见**',
          '',
          '收到商家答复后，如对方完全拒绝沟通：',
          '',
          '1. 立即向12315或当地市监局热线登记投诉；',
          '2. 整理转账记录与全部聊天记录备用。',
          '',
          '短追问恶意代码测试：<img onerror="window.__xss_reply=1" src="invalid-img.jpg" />'
        ].join('\n'),
        suggested_actions: ['向12315热线投诉']
      },
      questions: [],
      limitations: [],
      citations: [],
      attachments: [],
      degraded: false
    };

    // Mount ResponseDocument directly with real-world test responses (both direct_answer and reply.text)
    const mountScript = `
      (async () => {
        const { createApp, h, ResponseDocument } = await import('/static/tests/fixtures/headless-mount.js');
        const testResponse = ${JSON.stringify(testResponse)};

        const root = document.getElementById('root');
        if (root) root.style.display = 'none';

        let mountPoint = document.getElementById('test-mount-point');
        if (!mountPoint) {
          mountPoint = document.createElement('div');
          mountPoint.id = 'test-mount-point';
          document.body.appendChild(mountPoint);
        }

        const app = createApp({
          render() {
            return h(ResponseDocument, { response: testResponse });
          }
        });
        app.mount('#test-mount-point');
        return { mounted: true };
      })()
    `;

    const mountResult = await evalInPage(pageClient, mountScript);
    assert.equal(mountResult?.mounted, true);

    // Wait for Vue reactivity and DOM paint
    await new Promise((r) => setTimeout(r, 600));

    // Test 1: Desktop Viewport (1280 x 800)
    await pageClient.send('Emulation.setDeviceMetricsOverride', {
      width: 1280,
      height: 800,
      deviceScaleFactor: 1,
      mobile: false,
    });

    const desktopChecks = await evalInPage(pageClient, `
      (() => {
        const root = document.getElementById('test-mount-point');
        if (!root) throw new Error('test-mount-point missing');
        const strongs = Array.from(root.querySelectorAll('strong')).map(s => s.textContent.trim());
        const ols = root.querySelectorAll('ol');
        const lis = Array.from(root.querySelectorAll('li')).map(l => l.textContent.trim());
        const imgs = root.querySelectorAll('img');
        const xssDirect = window.__xss_direct;
        const xssReply = window.__xss_reply;
        const rawText = root.textContent || '';
        const bodyScrollWidth = document.documentElement.scrollWidth;

        // Check if raw ** asterisks leaked into text
        const hasRawAsterisks = rawText.includes('**关于宠物') || rawText.includes('**核对买卖合同') || rawText.includes('**短追问');

        return {
          strongs,
          olCount: ols.length,
          lis,
          imgCount: imgs.length,
          xssDirect,
          xssReply,
          hasRawAsterisks,
          bodyScrollWidth,
        };
      })()
    `);

    // Bold checks
    assert.ok(
      desktopChecks.strongs.some((s) => s.includes('关于宠物健康纠纷的处理思路')),
      `Expected bold title in strong tags, got strongs: ${JSON.stringify(desktopChecks.strongs)}`
    );
    assert.ok(
      desktopChecks.strongs.some((s) => s.includes('短追问补充意见')),
      `Expected bold in followup answer, got strongs: ${JSON.stringify(desktopChecks.strongs)}`
    );
    assert.equal(desktopChecks.hasRawAsterisks, false, 'Raw markdown asterisks ** should not appear in rendered text');

    // List checks
    assert.ok(desktopChecks.olCount >= 1, `Expected at least one <ol> list, got ${desktopChecks.olCount}`);
    assert.ok(
      desktopChecks.lis.some((l) => l.includes('核对买卖合同与健康协议')),
      `Expected list item with contract check, got lis: ${JSON.stringify(desktopChecks.lis)}`
    );
    assert.ok(
      desktopChecks.lis.some((l) => l.includes('向12315或当地市监局热线登记投诉')),
      `Expected followup list item, got lis: ${JSON.stringify(desktopChecks.lis)}`
    );

    // Security checks (no script execution, no img elements created for malicious input)
    assert.equal(desktopChecks.xssDirect, undefined, 'direct_answer XSS script must NOT execute');
    assert.equal(desktopChecks.xssReply, undefined, 'reply.text XSS script must NOT execute');
    assert.equal(desktopChecks.imgCount, 0, 'Malicious <img onerror...> should be escaped text, not DOM <img> elements');

    // Test 2: Mobile Viewport (390 x 844)
    await pageClient.send('Emulation.setDeviceMetricsOverride', {
      width: 390,
      height: 844,
      deviceScaleFactor: 2,
      mobile: true,
    });

    await new Promise((r) => setTimeout(r, 200));

    const mobileChecks = await evalInPage(pageClient, `
      (() => {
        const root = document.getElementById('test-mount-point');
        if (!root) throw new Error('test-mount-point missing on mobile');
        const scrollWidth = document.documentElement.scrollWidth;
        const clientWidth = document.documentElement.clientWidth;
        const isOverflowing = scrollWidth > clientWidth + 1;
        const directTextEl = root.querySelector('.live-direct-text');
        const directWidth = directTextEl ? directTextEl.getBoundingClientRect().width : 0;
        return {
          scrollWidth,
          clientWidth,
          isOverflowing,
          directWidth
        };
      })()
    `);

    assert.equal(mobileChecks.isOverflowing, false, `Mobile 390px should not overflow horizontally (scrollWidth: ${mobileChecks.scrollWidth}, clientWidth: ${mobileChecks.clientWidth})`);
    assert.ok(mobileChecks.directWidth > 0 && mobileChecks.directWidth <= 390, `Direct text width should fit within 390px, got ${mobileChecks.directWidth}`);

  } finally {
    if (pageClient) pageClient.close();
    if (browserClient) browserClient.close();
    if (browserProc) {
      try { browserProc.kill(); } catch {}
    }
    if (viteServer) {
      await viteServer.close();
    }
    try { rmSync(PROFILE_DIR, { recursive: true, force: true }); } catch {}
    try { rmSync(CACHE_DIR, { recursive: true, force: true }); } catch {}
  }
});
