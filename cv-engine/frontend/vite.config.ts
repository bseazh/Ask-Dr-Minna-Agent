import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    proxy: {
      '/volc-test': { target: 'http://127.0.0.1:18101', ws: true },
      // minna-core business API (port 18110); production Caddy maps /api/v1/* here.
      '/business-api': {
        target: 'http://127.0.0.1:18110',
        changeOrigin: true,
        rewrite: (p: string) => p.replace(/^\/business-api/, ''),
      },
      '/api': {
        target: 'http://127.0.0.1:18080',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:18080',
        ws: true,
      },
    },
  },
})
