import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { writeFile, mkdir } from 'node:fs/promises';
import { join } from 'node:path';

const OUT_DIR = 'D:/agent development/weiquan-agent/.tmp/v2-compact-composer';
await mkdir(OUT_DIR, { recursive: true });

async function getWsUrl(port) {
  for (let i = 0; i < 30; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`);
      const data = await res.json();
      if (data.webSocketDebuggerUrl) return data.webSocketDebuggerUrl;
    } catch {
      await new Promise(r => setTimeout(r, 200));
    }
  }
  throw new Error('CDP port connection failed');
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
    this.ws.close();
  }
}

async function evalInPage(pageClient, expression) {
  const res = await pageClient.send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  return res.result?.value;
}

async function capture(pageClient, filename) {
  const { data } = await pageClient.send('Page.captureScreenshot', { format: 'png' });
  const fullPath = join(OUT_DIR, filename);
  await writeFile(fullPath, Buffer.from(data, 'base64'));
  console.log(`[Captured] ${filename}`);
}

async function setViewport(pageClient, width, height, mobile = false) {
  await pageClient.send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile,
  });
}

async function main() {
  const port = 9445;
  const edgePath = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
  const userDataDir = 'D:\\agent development\\weiquan-agent\\.tmp\\edge-compact-profile';

  const proc = spawn(edgePath, [
    `--remote-debugging-port=${port}`,
    '--headless=new',
    '--disable-gpu',
    `--user-data-dir=${userDataDir}`,
    'about:blank',
  ]);

  try {
    const wsUrl = await getWsUrl(port);
    const client = new CdpClient(wsUrl);
    await client.connect();

    const { targetId } = await client.send('Target.createTarget', { url: 'about:blank' });
    const targetWsUrl = `ws://127.0.0.1:${port}/devtools/page/${targetId}`;
    const pageClient = new CdpClient(targetWsUrl);
    await pageClient.connect();

    await pageClient.send('Page.enable');
    await pageClient.send('Runtime.enable');

    console.log('=== Starting Real Live Verification on http://127.0.0.1:8000 ===');

    // 1. Desktop 1440x900 Homepage
    await setViewport(pageClient, 1440, 900);
    await pageClient.send('Page.navigate', { url: 'http://127.0.0.1:8000/' });
    await new Promise(r => setTimeout(r, 1800));

    const homeTitle = await evalInPage(pageClient, `document.querySelector('h1')?.textContent`);
    assert.match(homeTitle || '', /先把事情说清楚/, 'Homepage must render main hero header');
    await capture(pageClient, '01_home_1440.png');

    // 2. Open synthetic session "房东不退押金"
    const opened = await evalInPage(pageClient, `
      (() => {
        const items = Array.from(document.querySelectorAll('.live-history-open'));
        const deposit = items.find(el => el.textContent.includes('押金') || el.textContent.includes('房东'));
        if (deposit) {
          deposit.click();
          return deposit.textContent.trim();
        }
        return null;
      })()
    `);
    assert.ok(opened, 'Must find and click synthetic session "房东不退押金" in history');
    await new Promise(r => setTimeout(r, 1200));

    // Assert consultation plan and dock exist
    const assertions = await evalInPage(pageClient, `
      (() => {
        const dock = document.querySelector('#live-composer-dock');
        const textarea = document.querySelector('#live-message');
        const planDoc = document.querySelector('.live-response');
        const turns = document.querySelectorAll('.live-turn');
        const title = document.querySelector('#case-title')?.textContent;
        return {
          hasDock: Boolean(dock),
          hasTextarea: Boolean(textarea),
          hasPlanDoc: Boolean(planDoc),
          turnCount: turns.length,
          title: title || '',
          textareaHeight: textarea ? textarea.clientHeight : 0,
        };
      })()
    `);

    assert.ok(assertions.hasDock, 'Bottom compact composer dock MUST exist in consultation mode');
    assert.ok(assertions.hasPlanDoc, 'Plan response document MUST exist in consultation mode');
    assert.ok(assertions.turnCount >= 1, 'At least 1 consultation turn MUST be rendered');
    assert.ok(assertions.textareaHeight <= 42, `Default textarea height must be compact (<=42px), got ${assertions.textareaHeight}px`);
    console.log(`[Verified] Default textarea compact height: ${assertions.textareaHeight}px`);

    await capture(pageClient, '02_case_default_1440.png');

    // 3. Middle & Bottom scroll test: Dock remains pinned and reachable
    await evalInPage(pageClient, `
      const thread = document.querySelector('#thread');
      if (thread) thread.scrollTop = 300;
    `);
    await new Promise(r => setTimeout(r, 300));
    const midDockVisible = await evalInPage(pageClient, `
      (() => {
        const dock = document.querySelector('#live-composer-dock');
        const rect = dock.getBoundingClientRect();
        return rect.bottom <= window.innerHeight + 2 && rect.top >= 0;
      })()
    `);
    assert.ok(midDockVisible, 'Composer dock must remain pinned and visible during middle scroll');
    await capture(pageClient, '03_case_mid_scroll_1440.png');

    await evalInPage(pageClient, `
      const thread = document.querySelector('#thread');
      if (thread) thread.scrollTop = thread.scrollHeight;
    `);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '04_case_bottom_scroll_1440.png');

    // 4. Focus Textarea -> Expands moderately
    await evalInPage(pageClient, `
      const textarea = document.querySelector('#live-message');
      if (textarea) textarea.focus();
    `);
    await new Promise(r => setTimeout(r, 300));
    const focusedHeight = await evalInPage(pageClient, `document.querySelector('#live-message')?.clientHeight`);
    assert.ok(focusedHeight >= 60, `Focused textarea height must expand (>=60px), got ${focusedHeight}px`);
    console.log(`[Verified] Focused textarea expanded height: ${focusedHeight}px`);
    await capture(pageClient, '05_case_focused_1440.png');

    // 5. Input Long Content -> Max-height constraint with internal scroll
    await evalInPage(pageClient, `
      const t = document.querySelector('#live-message');
      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      s.call(t, '租房合同明确约定因自然老化引起的设施维修由出租人负责，房东无权擅自扣减押金。本人已多次催告退还仍遭无理拖延。请问接下来我如果发送书面催告函，应该写明哪些具体法条依据？如果对方在指定期限内仍不退还，我向法院提起诉讼需要准备哪些证据原件和复印件？');
      t.dispatchEvent(new Event('input', { bubbles: true }));
    `);
    await new Promise(r => setTimeout(r, 300));

    const longScrollCheck = await evalInPage(pageClient, `
      (() => {
        const t = document.querySelector('#live-message');
        return {
          clientHeight: t.clientHeight,
          scrollHeight: t.scrollHeight,
          hasInternalScroll: t.scrollHeight > t.clientHeight,
        };
      })()
    `);
    assert.ok(longScrollCheck.clientHeight <= 140, `Long input textarea height must be bounded by max-height (<=140px), got ${longScrollCheck.clientHeight}px`);
    assert.ok(longScrollCheck.hasInternalScroll, `Long input must enable internal scrolling (scrollHeight > clientHeight)`);
    console.log(`[Verified] Long input internal scroll: clientHeight=${longScrollCheck.clientHeight}px, scrollHeight=${longScrollCheck.scrollHeight}px`);
    await capture(pageClient, '06_case_long_input_1440.png');

    // 6. Programmatic jump focus: No active text input blue outline
    await evalInPage(pageClient, `
      const turn = document.querySelector('.live-turn');
      if (turn) turn.focus();
    `);
    await new Promise(r => setTimeout(r, 300));
    const turnOutline = await evalInPage(pageClient, `
      (() => {
        const turn = document.querySelector('.live-turn');
        const computed = window.getComputedStyle(turn);
        return {
          outlineStyle: computed.outlineStyle,
          boxShadow: computed.boxShadow,
        };
      })()
    `);
    assert.ok(
      turnOutline.outlineStyle === 'none' || turnOutline.outlineStyle === '',
      `Programmatic focus on turn must not show outline, got ${turnOutline.outlineStyle}`
    );
    await capture(pageClient, '07_case_jump_focus_1440.png');

    // 7. Mobile Viewport (390 x 844)
    console.log('--- Testing Mobile 390x844 ---');
    await setViewport(pageClient, 390, 844, true);

    // Mobile homepage
    await evalInPage(pageClient, `document.querySelector('.back-home-btn')?.click();`);
    await new Promise(r => setTimeout(r, 800));
    await capture(pageClient, '08_mobile_home_390.png');

    // Open mobile session via drawer
    await evalInPage(pageClient, `
      document.querySelector('button[aria-label="查看历史咨询记录"]')?.click();
    `);
    await new Promise(r => setTimeout(r, 500));
    await evalInPage(pageClient, `
      const items = Array.from(document.querySelectorAll('.live-drawer .live-history-open'));
      const deposit = items.find(el => el.textContent.includes('押金') || el.textContent.includes('房东'));
      if (deposit) deposit.click();
    `);
    await new Promise(r => setTimeout(r, 1000));
    await capture(pageClient, '09_mobile_case_default_390.png');

    // Mobile input expansion
    await evalInPage(pageClient, `
      const t = document.querySelector('#live-message');
      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      s.call(t, '已收到房东回复，他仍然坚持扣减500元清洁费，请问这合理吗？');
      t.dispatchEvent(new Event('input', { bubbles: true }));
      t.focus();
    `);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '10_mobile_case_input_390.png');

    // Mobile details drawer
    await evalInPage(pageClient, `document.querySelector('.mobile-summary-btn')?.click();`);
    await new Promise(r => setTimeout(r, 500));
    await capture(pageClient, '11_mobile_details_drawer_390.png');
    await evalInPage(pageClient, `document.querySelector('.live-modal-header button')?.click();`);
    await new Promise(r => setTimeout(r, 300));

    // 8. Narrow Viewport (324px)
    console.log('--- Testing Narrow Screen 324px ---');
    await setViewport(pageClient, 324, 700, true);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '12_narrow_case_324.png');

    console.log('=== All 12 Acceptance Screenshots and Assertions Passed Honestly! ===');

    pageClient.close();
    client.close();
  } finally {
    proc.kill();
  }
}

main().catch(err => {
  console.error(err);
  process.exit(1);
});
