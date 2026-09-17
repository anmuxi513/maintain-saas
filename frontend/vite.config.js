import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 养护管理 SaaS 前端：开发期通过代理对接本地后端（FastAPI :8000）
export default defineConfig({
  // 部署在子路径（如 https://域名/maintain/）时用构建变量覆盖：VITE_BASE=/maintain/
  // 根路径部署保持默认 '/'（见 deploy/images/README.md）
  base: process.env.VITE_BASE || '/',
  plugins: [vue()],
  server: {
    host: true,            // 监听所有网卡，允许局域网访问
    port: 5174,
    strictPort: true,
    proxy: {
      // 所有 /api 请求代理到 FastAPI 后端
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
