import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
// Element Plus 按需引入（组件 + 样式跟着用到的组件走，不整包 330KB）
//   · unplugin-vue-components：模板里写 <el-empty> 就自动 import 对应组件与它的 CSS
//   · unplugin-auto-import：脚本里用 ElMessage / ElMessageBox 这类"函数式"API 时同样自动按需引入
// dts: false —— 本项目是纯 JS，不生成 components.d.ts / auto-imports.d.ts 这类声明文件
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

// 养护管理 SaaS 前端：开发期通过代理对接本地后端（FastAPI :8000）
// 默认落地页是三维大屏（/globe），后台管理页面保持原有布局。
export default defineConfig({
  // 部署在子路径（如 https://域名/maintain/）时用构建变量覆盖：VITE_BASE=/maintain/
  // 根路径部署保持默认 '/'（见 deploy/images/README.md）
  base: process.env.VITE_BASE || '/',
  plugins: [
    vue(),
    // Element Plus 按需引入（原有 plugins 配置保留，只追加）
    AutoImport({ resolvers: [ElementPlusResolver()], dts: false }),
    Components({ resolvers: [ElementPlusResolver()], dts: false }),
  ],
  resolve: {
    alias: {
      // 三维引擎（Streets GL）源码内部统一用 ~/... 引用自己的根目录，
      // 这里把 ~ 指向引擎目录：~/app/App → src/globe3d/app/App，~/lib/... → src/globe3d/lib/...
      // 注意：本前端自己的代码请用相对路径，不要用 ~
      '~': fileURLToPath(new URL('./src/globe3d', import.meta.url)),
    },
  },
  worker: {
    // 瓦片解析 Worker 以 ES module 形式加载
    // （见 src/globe3d/app/world/worker/MapWorker.ts 的 new Worker(..., {type:'module'})）
    format: 'es',
  },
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
      // 后端静态目录（卡塔尔 CCTV/PTZ 的 No-Auth 快照 /static/qa-cctv/*.jpg）：
      // 不代理的话 dev 下会被 Vite 的 SPA 回退成 index.html（实测 200 但 content-type 是
      // text/html，<img> 直接裂图）。生产同源部署时本就是后端提供，这里只影响 dev。
      '/static': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
