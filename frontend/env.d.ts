/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}

declare module 'element-plus/dist/locale/zh-cn.mjs' {
  const zhCn: Record<string, any>
  export default zhCn
}

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string
  readonly VITE_SENTRY_DSN: string
  readonly VITE_ENABLE_ANALYTICS: string
  readonly VITE_FLAG_PIPELINE_DEBUG: string
  readonly VITE_FLAG_ENTITY_GRAPH: string
  readonly VITE_FLAG_DIAGNOSTICS: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
