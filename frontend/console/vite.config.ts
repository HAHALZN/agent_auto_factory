import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/builder': {
        target: process.env.BUILDER_PROXY_TARGET ?? 'http://builder-api:8000',
        rewrite: (path) => path.replace(/^\/builder/, ''),
      },
      '/runtime': {
        target: process.env.RUNTIME_PROXY_TARGET ?? 'http://runtime-api:8000',
        rewrite: (path) => path.replace(/^\/runtime/, ''),
      },
      '/tasks': {
        target: process.env.TASK_PROXY_TARGET ?? 'http://task-api:8000',
        rewrite: (path) => path.replace(/^\/tasks/, ''),
      },
    },
  },
  test: {
    environment: 'jsdom',
    exclude: ['tests/e2e/**', 'node_modules/**', 'dist/**'],
  },
})
