import fs from 'node:fs/promises';
import path from 'node:path';
import { chromium } from 'playwright';

const baseUrl = process.argv[2] || 'http://127.0.0.1:3003';
const outputDir = path.resolve(process.argv[3] || '../artifacts/launch_ready_proof');

await fs.mkdir(outputDir, { recursive: true });

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1200 },
  recordVideo: {
    dir: outputDir,
    size: { width: 1440, height: 1200 },
  },
});
const page = await context.newPage();

async function waitForQueryState(expectedText) {
  await page.waitForFunction(
    (text) => {
      const input = document.querySelector('#demo-query-input');
      return input instanceof HTMLInputElement && input.value.toLowerCase() === String(text).toLowerCase();
    },
    expectedText,
    { timeout: 5000 },
  );
  await page.waitForTimeout(2500);
}

async function captureQueryState(query, fileName) {
  await page.fill('#demo-query-input', query);
  await page.keyboard.press('Enter');
  await waitForQueryState(query);
  await page.waitForTimeout(1200);
  await page.screenshot({ path: path.join(outputDir, fileName), fullPage: true });
}

async function capturePlaybackPage(title, src, fileName) {
  await page.setContent(`
    <html>
      <body style="margin:0;background:#020617;color:white;font-family:Arial,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;">
        <div style="width:900px;padding:32px;">
          <div style="font-size:14px;letter-spacing:0.24em;text-transform:uppercase;color:#7dd3fc;">Playback Proof</div>
          <h1 style="margin:12px 0 24px;font-size:36px;">${title}</h1>
          <video id="proof-video" src="${src}" controls autoplay muted playsinline style="width:100%;border:1px solid rgba(255,255,255,0.12);border-radius:24px;background:black;"></video>
        </div>
      </body>
    </html>
  `);
  const video = page.locator('#proof-video');
  await video.evaluate((element) => element.play().catch(() => undefined));
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(outputDir, fileName), fullPage: true });
}

try {
  await page.goto(`${baseUrl}/demo`, { waitUntil: 'networkidle' });
  await page.waitForSelector('#demo-query-input', { timeout: 15000 });

  await captureQueryState('all goals', 'demo-query-all-goals.png');
  await captureQueryState('best saves', 'demo-query-best-saves.png');
  await captureQueryState('dribbles', 'demo-query-dribbles.png');
  await capturePlaybackPage('Short Clip Playback', `${baseUrl}/api/clips/demo_90min/cand_006__rp_006.mp4`, 'demo-short-clip-playback.png');
  await capturePlaybackPage('Long-Form Playback', `${baseUrl}/api/clips/demo_90min/demo_long_form_recap.mp4`, 'demo-long-form-playback.png');
  await capturePlaybackPage('Extended Context Playback', `${baseUrl}/api/clips/demo_90min/goal_context_evt_000.mp4`, 'demo-extended-context.png');
} finally {
  const recordedVideo = page.video();
  await page.close();
  await context.close();
  if (recordedVideo) {
    const recordedPath = await recordedVideo.path();
    await fs.copyFile(recordedPath, path.join(outputDir, 'launch-proof-session.webm'));
  }
  await browser.close();
}
