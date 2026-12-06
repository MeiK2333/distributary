import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    vueDevTools(),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    proxy: {
      // 开发时转发到本地 uvicorn；生产由反向代理处理
      '/api': 'http://127.0.0.1:8000',
      '/healthz': 'http://127.0.0.1:8000',
      // 附件下载短路由（带文件名才转发，/problems/:id/attachments 本身是 SPA 的 tab）
      '^/problems/[^/]+/attachments/.+': 'http://127.0.0.1:8000',
    },
  },
})
