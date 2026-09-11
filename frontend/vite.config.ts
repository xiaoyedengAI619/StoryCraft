import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'
import { fileURLToPath, URL } from 'node:url'
import { visualizer } from 'rollup-plugin-visualizer'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [
    vue(),
    AutoImport({
      resolvers: [ElementPlusResolver()],
      imports: ['vue', 'vue-router', 'pinia'],
      dts: 'src/auto-imports.d.ts',
    }),
    Components({
      resolvers: [ElementPlusResolver()],
      dts: 'src/components.d.ts',
    }),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'StoryCraft - AI 小说创作平台',
        short_name: 'StoryCraft',
        description: 'AI 驱动的智能小说创作平台',
        theme_color: '#0D0F1A',
        background_color: '#111827',
        display: 'standalone',
        icons: [
          { src: 'icon-192.svg', sizes: '192x192', type: 'image/svg+xml' },
          { src: 'icon-512.svg', sizes: '512x512', type: 'image/svg+xml' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,svg,woff2}'],
        maximumFileSizeToCacheInBytes: 3e6,
      },
    }),
    // bundle 分析（仅 analyze 模式启用）
    process.env.ANALYZE ? visualizer({
      filename: 'dist/stats.html',
      open: true,
      gzipSize: true,
      brotliSize: true,
    }) : null,
  ].filter(Boolean),
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-ui': ['element-plus', '@element-plus/icons-vue'],
          // 注意：'vendor-charts': ['echarts'] 已移除。
          // echarts 仅被 4 个未被任何页面引用的图表组件使用，随着这些死组件
          // 一并清理，echarts / vue-echarts 已从依赖中删除。
          // 若将来要接入图表，请同时恢复依赖与本分包项。
          'vendor-d3': ['d3'],
          'vendor-markdown': ['marked'],
          'vendor-vue': ['vue', 'vue-router', 'pinia'],
          'vendor-sentry': ['@sentry/vue'],
        },
      },
    },
  },
})
