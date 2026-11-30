import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// Proxy targets are env-overridable so the Playwright E2E suite can point the
// dev server at its dedicated minna-core instance (see e2e/README or
// playwright.config.ts webServer.env); defaults keep local dev unchanged.
const minnaCoreTarget = process.env.MINNA_CORE_PROXY_TARGET || 'http://127.0.0.1:18110'
const cvEngineTarget = process.env.CV_ENGINE_PROXY_TARGET || 'http://127.0.0.1:18080'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    proxy: {
      '/volc-test': { target: 'http://127.0.0.1:18101', ws: true },
      // minna-core business API (port 18110); production Caddy maps /api/v1/* here.
      '/business-api': {
        target: minnaCoreTarget,
        changeOrigin: true,
        rewrite: (p: string) => p.replace(/^\/business-api/, ''),
      },
      '/api': {
        target: cvEngineTarget,
        changeOrigin: true,
      },
      '/ws': {
        target: cvEngineTarget.replace(/^http/, 'ws'),
        ws: true,
      },
    },
  },
})
