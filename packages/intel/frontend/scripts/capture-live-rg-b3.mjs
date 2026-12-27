import { mkdir, writeFile, rm } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(SCRIPT_DIR, '..', '..');
const OUTPUT_DIR = path.join(ROOT, 'artifacts', 'rg_b3_live_ui');
const PROFILE_DIR = path.join(OUTPUT_DIR, 'edge-profile');
const EDGE_PATH = process.env.EDGE_PATH || 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const DEBUG_PORT = Number(process.env.RG_B3_DEBUG_PORT || '9333');
const BASE = process.env.RG_B3_LIVE_BASE || 'http://127.0.0.1:3005';
const JOB_ID = process.env.RG_B3_JOB_ID || 'job_06db7b6b';

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} ${url}`);
  return res.json();
}

class CdpSession {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.openPromise = new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
    this.ws.addEventListener('message', (event) => {
      const payload = JSON.parse(event.data.toString());
      if (!payload.id) return;
      const pending = this.pending.get(payload.id);
      if (!pending) return;
      this.pending.delete(payload.id);
      if (payload.error) {
        pending.reject(new Error(payload.error.message || 'CDP error'));
      } else {
        pending.resolve(payload.result);
      }
    });
  }

  async ready() {
    await this.openPromise;
  }

  send(method, params = {}) {
    const id = this.nextId++;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
    });
  }

  close() {
    this.ws.close();
  }
}

async function waitForDebugger() {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    try {
      return await fetchJson(`http://127.0.0.1:${DEBUG_PORT}/json/list`);
    } catch {
      await sleep(250);
    }
  }
  throw new Error('Timed out waiting for debugger');
}

async function waitForCondition(session, expression, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const result = await session.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
    });
    if (result?.result?.value) {
      return result.result.value;
    }
    await sleep(500);
  }
  throw new Error(`Timed out waiting for condition: ${expression}`);
}

async function screenshot(session, file, clip = null) {
  if (clip) {
    await session.send('Page.captureScreenshot', {
      format: 'png',
      captureBeyondViewport: true,
      clip,
    }).then((res) => writeFile(path.join(OUTPUT_DIR, file), Buffer.from(res.data, 'base64')));
    return;
  }
  const res = await session.send('Page.captureScreenshot', {
    format: 'png',
    captureBeyondViewport: true,
  });
  await writeFile(path.join(OUTPUT_DIR, file), Buffer.from(res.data, 'base64'));
}

async function getElementClip(session, selector) {
  const result = await session.send('Runtime.evaluate', {
    expression: `
      (() => {
        const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { x: Math.max(0, r.x), y: Math.max(0, r.y), width: Math.max(1, r.width), height: Math.max(1, r.height), scale: 1 };
      })()
    `,
    returnByValue: true,
  });
  return result?.result?.value || null;
}

async function navigate(session, url) {
  await session.send('Page.navigate', { url });
  await sleep(2000);
}

async function main() {
  await mkdir(OUTPUT_DIR, { recursive: true });
  const connectOnly = process.env.RG_B3_CONNECT_ONLY === 'true';
  let edge = null;
  if (!connectOnly) {
    await rm(PROFILE_DIR, { recursive: true, force: true });
    await mkdir(PROFILE_DIR, { recursive: true });

    edge = spawn(
      EDGE_PATH,
      [
        `--user-data-dir=${PROFILE_DIR}`,
        '--headless=new',
        '--disable-gpu',
        '--no-first-run',
        '--window-size=1600,2200',
        `--remote-debugging-port=${DEBUG_PORT}`,
        'about:blank',
      ],
      { stdio: 'ignore' },
    );
  }

  try {
    const targets = await waitForDebugger();
    const pageTarget = targets.find((t) => t.type === 'page') || targets[0];
    const session = new CdpSession(pageTarget.webSocketDebuggerUrl);
    await session.ready();
    await session.send('Page.enable');
    await session.send('Runtime.enable');
    await session.send('Emulation.setDeviceMetricsOverride', {
      width: 1600,
      height: 2200,
      deviceScaleFactor: 1,
      mobile: false,
    });

    const shots = [];

    await navigate(session, `${BASE}/jobs/${JOB_ID}/review`);
    await waitForCondition(session, `document.body.innerText.includes('Credits Left') && document.body.innerText.includes('Ready for Export')`);
    shots.push({ file: 'review-before-credits.png', url: `${BASE}/jobs/${JOB_ID}/review`, purpose: 'before credits on live review page' });
    await screenshot(session, 'review-before-credits.png');

    await waitForCondition(session, `document.querySelector('video') && document.querySelector('[aria-label="replay 5s"]')`);
    await session.send('Runtime.evaluate', {
      expression: `
        (() => {
          const video = document.querySelector('video');
          if (video) {
            video.currentTime = 8;
            video.dispatchEvent(new Event('timeupdate'));
          }
          return true;
        })()
      `,
      returnByValue: true,
    });
    await sleep(400);
    await screenshot(session, 'review-markers-overlay.png');
    shots.push({ file: 'review-markers-overlay.png', url: `${BASE}/jobs/${JOB_ID}/review`, purpose: 'timeline markers and trust overlay on live review page' });
    await session.send('Runtime.evaluate', {
      expression: `document.querySelector('[aria-label="replay 5s"]')?.click(); true;`,
      returnByValue: true,
    });
    await sleep(500);
    await screenshot(session, 'review-replay-clicked.png');
    shots.push({ file: 'review-replay-clicked.png', url: `${BASE}/jobs/${JOB_ID}/review`, purpose: 'replay 5s control visible and clicked on live review page' });

    await navigate(session, `${BASE}/jobs/${JOB_ID}/exports`);
    await waitForCondition(session, `document.body.innerText.toLowerCase().includes('top export candidates')`);
    shots.push({ file: 'exports-before-download.png', url: `${BASE}/jobs/${JOB_ID}/exports`, purpose: 'before short export/download on live exports page' });
    await screenshot(session, 'exports-before-download.png');

    await session.send('Runtime.evaluate', {
      expression: `
        (() => {
          const btn = document.querySelector('button[title="Download"]');
          if (btn) btn.click();
          return Boolean(btn);
        })()
      `,
      returnByValue: true,
    });
    await sleep(2500);
    shots.push({ file: 'exports-after-download.png', url: `${BASE}/jobs/${JOB_ID}/exports`, purpose: 'after short export/download on live exports page' });
    await screenshot(session, 'exports-after-download.png');

    await navigate(session, `${BASE}/`);
    await waitForCondition(session, `document.body.innerText.includes('Free') && document.body.innerText.includes('Creator') && document.body.innerText.includes('Pro')`);
    await session.send('Runtime.evaluate', {
      expression: `
        (() => {
          const pricingNode = [...document.querySelectorAll('*')].find((el) => el.textContent?.includes('20 credits (one-time)') && el.textContent?.includes('100 credits / month') && el.textContent?.includes('300 credits / month'));
          if (pricingNode) pricingNode.scrollIntoView({ behavior: 'instant', block: 'center' });
          return Boolean(pricingNode);
        })()
      `,
      returnByValue: true,
    });
    await sleep(1000);
    shots.push({ file: 'pricing-live.png', url: `${BASE}/`, purpose: 'live pricing section' });
    await screenshot(session, 'pricing-live.png');

    await writeFile(path.join(OUTPUT_DIR, 'live-shots.json'), JSON.stringify(shots, null, 2), 'utf8');
    session.close();
  } finally {
    if (edge) {
      edge.kill('SIGTERM');
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
