import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// minna-core business API (:18110, Spec 06 parent plans/reports) —
// same-origin proxy so the dev frontend avoids CORS entirely. The target is
// env-overridable for parallel worktrees running a second core instance.
const minnaCoreTarget = process.env.MINNA_CORE_PROXY_TARGET ?? 'http://127.0.0.1:18110'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    proxy: {
      '/volc-test': { target: 'http://127.0.0.1:18101', ws: true },
      '/api': {
        target: 'http://127.0.0.1:18080',
        changeOrigin: true,
      },
      '/minna-api': {
        target: minnaCoreTarget,
        changeOrigin: true,
        rewrite: path => path.replace(/^\/minna-api/, ''),
      },
      '/ws': {
        target: 'ws://127.0.0.1:18080',
        ws: true,
      },
    },
  },
})
