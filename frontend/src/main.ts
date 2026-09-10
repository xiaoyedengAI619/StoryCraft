import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import * as Sentry from '@sentry/vue'
import router from './router'
import App from './App.vue'
import './assets/styles/variables.css'
import './assets/styles/dark.css'
import './assets/styles/element-overrides.css'
import './assets/styles/accessibility.css'

const app = createApp(App)

// 全局注册 Element Plus 图标
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

// Sentry 错误监控（DSN 为空时跳过，开发环境不启用）
const sentryDsn = import.meta.env.VITE_SENTRY_DSN
if (sentryDsn && import.meta.env.PROD) {
  Sentry.init({
    app,
    dsn: sentryDsn,
    environment: import.meta.env.MODE,
    tracesSampleRate: 0.2,
    integrations: [
      Sentry.browserTracingIntegration({ router }),
    ],
  })
}

// Vue 全局错误处理器 — 捕获未处理异常
app.config.errorHandler = (err, _instance, info) => {
  console.error('[Vue 错误]', err, info)
  if (sentryDsn && import.meta.env.PROD) {
    Sentry.captureException(err, { contexts: { vue: { info } } })
  }
}

// 捕获未处理的 Promise 异常
window.addEventListener('unhandledrejection', (event) => {
  console.error('[未处理 Promise]', event.reason)
  if (sentryDsn && import.meta.env.PROD) {
    Sentry.captureException(event.reason)
  }
})

app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn } as any)

app.mount('#app')
