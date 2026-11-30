import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    proxy: {
      '/volc-test': { target: 'http://127.0.0.1:18101', ws: true },
      '/api': {
        target: 'http://127.0.0.1:18080',
        changeOrigin: true,
      },
      // Ask Dr Minna 家长端业务 API（minna-core :18110，Spec 02/04）。
      // MINNA_API_TARGET 允许并行开发者把代理指向自起实例，默认不动。
      '/minna-api': {
        target: process.env.MINNA_API_TARGET || 'http://127.0.0.1:18110',
        changeOrigin: true,
        rewrite: (p: string) => p.replace(/^\/minna-api/, ''),
      },
      '/ws': {
        target: 'ws://127.0.0.1:18080',
        ws: true,
      },
    },
  },
})
