import { defineConfig, devices } from "@playwright/test";

const port = Number(process.env.PLAYWRIGHT_PORT ?? 3100);
// E2E_BASE_URL points at an already-running deployment (e.g. a Vercel
// preview, for the deploy-time canary smoke check) — in that case we must
// not also spawn a local `next dev` server (see webServer below).
const remoteBaseURL = process.env.E2E_BASE_URL;
const baseURL = remoteBaseURL ?? process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  // Next.js may compile several protected routes on the first parallel run.
  // Keep cold-start compilation separate from the UX assertions themselves.
  timeout: 120_000,
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? "dot" : "list",
  use: {
    baseURL,
    storageState: process.env.E2E_AUTH_STATE || undefined,
    trace: process.env.E2E_TRACE === "on" ? "on" : "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  webServer: remoteBaseURL
    ? undefined
    : {
        command: `pnpm exec next dev -p ${port}`,
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
      },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
