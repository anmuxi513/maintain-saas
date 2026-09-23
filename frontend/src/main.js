import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
// 本地化字体（Outfit 标题 / Work Sans 正文，设计系统推荐，无需 Google Fonts）
import '@fontsource/outfit/400.css'
import '@fontsource/outfit/500.css'
import '@fontsource/outfit/600.css'
import '@fontsource/outfit/700.css'
import '@fontsource/work-sans/400.css'
import '@fontsource/work-sans/500.css'
import '@fontsource/work-sans/600.css'
import './styles/tokens.css'
import './styles/base.css'
// 全局滚动条（全站唯一一套：透明轨道 + 悬浮胶囊滑块 + 悬停加深），放在 base.css 之后
import './styles/scrollbar.css'
// 主题叠加层（暗色 / 浅色）：只覆盖同名变量与写死颜色，详情见文件头注释
import './styles/theme.css'
// 暗色主题下的 2D 栅格地图轻度暗化（唯一一条 #canvas.globe-dim-2d 规则；
// 由 components/globe/globeAmbience.js 按「暗色 + 2D 俯视」加类，3D / 浅色下不生效）
import './styles/globe-2d-dim.css'
// 图表地基（ECharts 封装附属的 Element Plus 桥接）：把 <html data-theme> 同步成 EP 需要的
// html.dark（EP 深色变量表在 theme-chalk/dark/css-vars.css，已由该模块引入），
// 并导出跟随 components/globe/i18n.js locale（zh/en/ar）的 EP 语言包，供 <el-config-provider> 用
import { initElementThemeBridge } from './components/charts/themeBridge'

const app = createApp(App)

// 幂等：重复调用只生效一次（EP 主题 class 与语言包的桥接）
initElementThemeBridge()

app.use(createPinia()).use(router).mount('#app')
