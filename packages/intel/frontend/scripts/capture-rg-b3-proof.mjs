import { mkdir, writeFile, rm } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const EDGE_PATH = process.env.EDGE_PATH || 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(SCRIPT_DIR, '..', '..');
const OUTPUT_DIR = path.join(ROOT, 'artifacts', 'rg_b3_proof');
const PROFILE_DIR = path.join(OUTPUT_DIR, 'edge-profile-cdp');
const BASE_URL = process.env.RG_B3_BASE_URL || 'http://127.0.0.1:3003/proof/rg-b3';
const DEBUG_PORT = Number(process.env.RG_B3_DEBUG_PORT || '9222');

const SHOTS = [
  {
    mode: 'markers',
    file: 'marker-proof.png',
    waitForText: 'Markers visible.',
    description: 'Timeline markers visible on the preview player.',
  },
  {
    mode: 'replay',
    file: 'replay-proof.png',
    waitForText: 'Replay control applied:',
    description: 'Replay 5s control invoked and rewound the current time.',
  },
  {
    mode: 'variant',
    file: 'variant-proof.png',
    waitForText: 'Variant switched to High Impact.',
    description: 'Long-form variant toggle switched to the High Impact sibling.',
  },
];

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`HTTP ${response.status} for ${url}`);
  }
  return response.json();
}

class CdpSession {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.events = [];

    this.openPromise = new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });

    this.ws.addEventListener('message', (event) => {
      const payload = JSON.parse(event.data.toString());
      if (payload.id) {
        const pending = this.pending.get(payload.id);
        if (!pending) {
          return;
        }
        this.pending.delete(payload.id);
        if (payload.error) {
          pending.reject(new Error(payload.error.message || 'CDP error'));
          return;
        }
        pending.resolve(payload.result);
        return;
      }
      this.events.push(payload);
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
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    try {
      return await fetchJson(`http://127.0.0.1:${DEBUG_PORT}/json/list`);
    } catch {
      await sleep(250);
    }
  }
  throw new Error('Timed out waiting for Edge DevTools endpoint');
}

async function waitForText(session, expected) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    const result = await session.send('Runtime.evaluate', {
      expression: `
        (() => ({
          note: document.querySelector('[data-testid="proof-note"]')?.textContent || '',
          variant: document.querySelector('[data-testid="active-variant"]')?.textContent || ''
        }))()
      `,
      returnByValue: true,
    });
    const value = result?.result?.value || { note: '', variant: '' };
    if ((value.note || '').includes(expected)) {
      return value;
    }
    await sleep(250);
  }
  throw new Error(`Timed out waiting for proof note containing "${expected}"`);
}

async function captureShot(session, shot) {
  await session.send('Page.navigate', { url: `${BASE_URL}?mode=${shot.mode}` });
  await sleep(1000);
  await waitForText(session, shot.waitForText);
  await sleep(500);
  const screenshot = await session.send('Page.captureScreenshot', {
    format: 'png',
    captureBeyondViewport: true,
  });
  const outputPath = path.join(OUTPUT_DIR, shot.file);
  await writeFile(outputPath, Buffer.from(screenshot.data, 'base64'));
  const proofState = await session.send('Runtime.evaluate', {
    expression: `
      (() => ({
        note: document.querySelector('[data-testid="proof-note"]')?.textContent || '',
        variant: document.querySelector('[data-testid="active-variant"]')?.textContent || ''
      }))()
    `,
    returnByValue: true,
  });
  return {
    mode: shot.mode,
    file: outputPath,
    description: shot.description,
    proof_note: proofState?.result?.value?.note || '',
    active_variant: proofState?.result?.value?.variant || '',
  };
}

async function main() {
  console.log('Preparing output directory...');
  await mkdir(OUTPUT_DIR, { recursive: true });
  await rm(PROFILE_DIR, { recursive: true, force: true });
  await mkdir(PROFILE_DIR, { recursive: true });

  console.log('Launching Edge...');
  const edge = spawn(
    EDGE_PATH,
    [
      `--user-data-dir=${PROFILE_DIR}`,
      '--headless=new',
      '--disable-gpu',
      '--no-first-run',
      `--remote-debugging-port=${DEBUG_PORT}`,
      '--window-size=1440,2200',
      'about:blank',
    ],
    { stdio: 'ignore' },
  );

  try {
    console.log('Waiting for debugger...');
    const targets = await waitForDebugger();
    const pageTarget = targets.find((target) => target.type === 'page') || targets[0];
    if (!pageTarget?.webSocketDebuggerUrl) {
      throw new Error('Could not locate page target websocket');
    }

    console.log('Connecting to page target...');
    const session = new CdpSession(pageTarget.webSocketDebuggerUrl);
    await session.ready();
    await session.send('Page.enable');
    await session.send('Runtime.enable');
    await session.send('Emulation.setDeviceMetricsOverride', {
      width: 1440,
      height: 2200,
      deviceScaleFactor: 1,
      mobile: false,
    });

    const results = [];
    for (const shot of SHOTS) {
      console.log(`Capturing ${shot.mode}...`);
      results.push(await captureShot(session, shot));
    }

    console.log('Writing browser-proof.json...');
    await writeFile(
      path.join(OUTPUT_DIR, 'browser-proof.json'),
      JSON.stringify(
        {
          base_url: BASE_URL,
          captured_at: new Date().toISOString(),
          screenshots: results,
        },
        null,
        2,
      ),
      'utf8',
    );

    session.close();
  } finally {
    console.log('Stopping Edge...');
    edge.kill('SIGTERM');
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
