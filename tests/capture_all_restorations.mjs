import { spawn } from 'node:child_process';
import { writeFile, mkdir } from 'node:fs/promises';
import { join } from 'node:path';

const OUT_DIR = 'D:/agent development/weiquan-agent/.tmp/v2-baseline-restoration';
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
  throw new Error('CDP port failed');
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
    awaitPromise: true
  });
  return res.result?.value;
}

async function capture(pageClient, filename) {
  const { data } = await pageClient.send('Page.captureScreenshot', { format: 'png' });
  await writeFile(join(OUT_DIR, filename), Buffer.from(data, 'base64'));
  console.log(`Saved ${filename}`);
}

async function setViewport(pageClient, width, height, mobile = false) {
  await pageClient.send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile
  });
}

async function main() {
  const port = 9444;
  const edgePath = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
  const userDataDir = 'D:\\agent development\\weiquan-agent\\.tmp\\edge-all-profile';

  const proc = spawn(edgePath, [
    `--remote-debugging-port=${port}`,
    '--headless=new',
    '--disable-gpu',
    `--user-data-dir=${userDataDir}`,
    'about:blank'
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

    console.log('--- Commencing 24-view High Precision Capture ---');

    // 1. 01_home_1440.png: Desktop Homepage
    await setViewport(pageClient, 1440, 900);
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173' });
    await new Promise(r => setTimeout(r, 1500));
    await capture(pageClient, '01_home_1440.png');

    // 2. 18_home_active_input_1440.png: Desktop Homepage with active draft input
    await evalInPage(pageClient, `
      const t = document.querySelector('#live-message');
      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      s.call(t, '租房合同到期后，房东以墙面有轻微划痕为由拒绝退还全部2000元押金');
      t.dispatchEvent(new Event('input', { bubbles: true }));
    `);
    await new Promise(r => setTimeout(r, 200));
    await capture(pageClient, '18_home_active_input_1440.png');

    // 3. 02_case_1440.png: Desktop Consultation 3-Column Plan
    // Open a ready consultation session from history
    await evalInPage(pageClient, `
      document.querySelector('button[aria-label="返回新建"]')?.click();
      const openBtn = document.querySelectorAll('.live-history-open')[4];
      if (openBtn) openBtn.click();
    `);
    await new Promise(r => setTimeout(r, 1000));
    await capture(pageClient, '02_case_1440.png');

    // 4. 23_evidence_checklist_checked_1440.png: Evidence checklist with item 0 checked
    await evalInPage(pageClient, `
      const box = document.querySelector('.evidence-row[role="checkbox"]');
      if (box && box.getAttribute('aria-checked') !== 'true') box.click();
    `);
    await new Promise(r => setTimeout(r, 200));
    await capture(pageClient, '23_evidence_checklist_checked_1440.png');

    // 5. 24_citations_expanded_1440.png: Legal citation details open
    await evalInPage(pageClient, `
      const details = document.querySelector('.plan-citation-item details, .live-citation');
      if (details) details.open = true;
    `);
    await new Promise(r => setTimeout(r, 200));
    await capture(pageClient, '24_citations_expanded_1440.png');

    // 6. 15_case_mid_scroll_1440.png: Middle scroll of conversation thread
    await evalInPage(pageClient, `
      const thread = document.querySelector('#thread');
      if (thread) thread.scrollTop = 350;
    `);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '15_case_mid_scroll_1440.png');

    // 7. 16_case_bottom_scroll_1440.png: Bottom scroll of conversation thread
    await evalInPage(pageClient, `
      const thread = document.querySelector('#thread');
      if (thread) thread.scrollTop = thread.scrollHeight;
    `);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '16_case_bottom_scroll_1440.png');

    // 8. 19_case_active_send_1440.png: Active input text in bottom dock
    await evalInPage(pageClient, `
      const t = document.querySelector('#live-composer textarea');
      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      s.call(t, '补充说明：合同中有明确约定正常磨损不扣押金');
      t.dispatchEvent(new Event('input', { bubbles: true }));
    `);
    await new Promise(r => setTimeout(r, 200));
    await capture(pageClient, '19_case_active_send_1440.png');

    // 9. 22_delete_modal_1440.png: Delete confirmation modal
    await evalInPage(pageClient, `
      const del = document.querySelector('.live-history-delete');
      if (del) del.click();
    `);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '22_delete_modal_1440.png');

    // Close delete modal
    await evalInPage(pageClient, `
      const cancel = document.querySelector('.live-dialog-actions button');
      if (cancel) cancel.click();
    `);
    await new Promise(r => setTimeout(r, 300));

    // 10-14. Specialized Consultation States (Overtime, Degraded, Guidance, Emergency, Progress)
    // Overtime Case
    await evalInPage(pageClient, `
      const items = Array.from(document.querySelectorAll('.live-history-open'));
      const ot = items.find(b => b.textContent.includes('加班费'));
      if (ot) ot.click();
    `);
    await new Promise(r => setTimeout(r, 800));
    await capture(pageClient, '04_case_overtime_1440.png');

    // Guidance / Fact collection Case
    await evalInPage(pageClient, `
      const items = Array.from(document.querySelectorAll('.live-history-open'));
      const fc = items.find(b => b.textContent.includes('游戏账号') || b.textContent.includes('需补充事实'));
      if (fc) fc.click();
    `);
    await new Promise(r => setTimeout(r, 800));
    await capture(pageClient, '05_case_guidance_1440.png');

    // Degraded Case
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=degraded' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '03_case_degraded_1440.png');

    // Emergency Case
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=emergency' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '06_case_emergency_1440.png');

    // Progress Case
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=progress' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '07_case_progress_1440.png');

    // --- MOBILE VIEWPORTS (390 x 844) ---
    console.log('--- Switching to Mobile (390x844) ---');
    await setViewport(pageClient, 390, 844, true);

    // 15. 08_home_390.png: Mobile Homepage
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173' });
    await new Promise(r => setTimeout(r, 1500));
    await capture(pageClient, '08_home_390.png');

    // 16. 21_mobile_history_drawer_390.png: Mobile History Drawer
    await evalInPage(pageClient, `
      document.querySelector('button[aria-label="查看历史咨询记录"]')?.click();
    `);
    await new Promise(r => setTimeout(r, 400));
    await capture(pageClient, '21_mobile_history_drawer_390.png');

    // 17. 09_case_390.png: Mobile Case View (click rent session)
    await evalInPage(pageClient, `
      const items = Array.from(document.querySelectorAll('.live-drawer .live-history-open'));
      const rent = items.find(b => b.textContent.includes('房东不退押金'));
      if (rent) rent.click();
    `);
    await new Promise(r => setTimeout(r, 1000));
    await capture(pageClient, '09_case_390.png');

    // 18. 20_mobile_summary_drawer_390.png: Mobile Details Drawer Sheet
    await evalInPage(pageClient, `
      document.querySelector('.mobile-summary-btn')?.click();
    `);
    await new Promise(r => setTimeout(r, 400));
    await capture(pageClient, '20_mobile_summary_drawer_390.png');

    // Close details drawer
    await evalInPage(pageClient, `
      document.querySelector('.live-modal-header button')?.click();
    `);
    await new Promise(r => setTimeout(r, 300));

    // 19. 17_case_long_input_390.png: Mobile Long Input in Dock
    await evalInPage(pageClient, `
      const t = document.querySelector('#live-composer textarea');
      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      s.call(t, '租房合同明确约定因自然老化引起的设施维修由出租人负责，房东无权扣减押金。本人已多次催告退还仍遭无理拖延。');
      t.dispatchEvent(new Event('input', { bubbles: true }));
    `);
    await new Promise(r => setTimeout(r, 200));
    await capture(pageClient, '17_case_long_input_390.png');

    // 20. 10_case_degraded_390.png: Mobile Degraded
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=degraded' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '10_case_degraded_390.png');

    // 21. 11_case_overtime_390.png: Mobile Overtime
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=overtime' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '11_case_overtime_390.png');

    // 22. 12_case_guidance_390.png: Mobile Guidance
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=guidance' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '12_case_guidance_390.png');

    // 23. 13_case_emergency_390.png: Mobile Emergency
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=emergency' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '13_case_emergency_390.png');

    // 24. 14_case_progress_390.png: Mobile Progress
    await pageClient.send('Page.navigate', { url: 'http://localhost:5173/static/?preview=1&screen=case&variant=progress' });
    await new Promise(r => setTimeout(r, 1200));
    await evalInPage(pageClient, `document.querySelector('.collapse-toggle-btn[aria-label="收起切换器"]')?.click();`);
    await new Promise(r => setTimeout(r, 300));
    await capture(pageClient, '14_case_progress_390.png');

    console.log('=== All 24 Views Successfully Captured! ===');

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
