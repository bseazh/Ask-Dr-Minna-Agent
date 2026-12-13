import { defineConfig } from '@playwright/test'

// Dedicated E2E backend: a minna-core instance on 18118 backed by its own
// `minna_e2e` postgres database with the avatar concurrency cap pinned to 1 so
// the queue scenario can actually fill the room. The resident dev stack
// (18110/18080) is left untouched. MINNA_CORE_PROXY_TARGET is read by
// vite.config.ts; start the instance with:
//   BRAIN_INTERNAL_TOKEN=<brain token> MINNA_BRAIN_API_BASE=http://127.0.0.1:18100 \
//   MINNA_STORE_BACKEND=postgres MINNA_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/minna_e2e \
//   MINNA_MAX_CONCURRENT_AVATAR=1 \
//   uvicorn minna.api.app:app --host 127.0.0.1 --port 18118
export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  timeout: 90_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:5199',
    headless: true,
    locale: 'zh-CN',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    // WP5 device gate (O5): every spec gets an auto-granted fake microphone so
    // paths through /parent/call-prep pass the gate. The negative scenarios
    // (real refusal, real offline) launch their own contexts inside
    // wave16-prep-checks.spec.ts instead of using this default.
    permissions: ['microphone'],
    launchOptions: {
      args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
    },
  },
  webServer: {
    command: 'npm run dev -- --host 127.0.0.1 --port 5199 --strictPort',
    url: 'http://127.0.0.1:5199',
    reuseExistingServer: false,
    timeout: 60_000,
    env: {
      MINNA_CORE_PROXY_TARGET: process.env.MINNA_CORE_PROXY_TARGET || 'http://127.0.0.1:18118',
      CV_ENGINE_PROXY_TARGET: process.env.CV_ENGINE_PROXY_TARGET || 'http://127.0.0.1:18080',
    },
  },
})
