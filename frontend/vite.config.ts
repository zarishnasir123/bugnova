import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const basePath = env.VITE_WEB_BASE_PATH?.trim() || '/'
  if (!/^\/(?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]*$/.test(basePath)) {
    throw new Error('VITE_WEB_BASE_PATH must be an absolute path, such as / or /bugnova/')
  }
  const base = basePath.endsWith('/') ? basePath : basePath + '/'
  const apiProxy = { target: env.BUGNOVA_API_TARGET || 'http://127.0.0.1:8000', changeOrigin: true }
  const proxy = {
    '/api/': apiProxy,
    [base + 'api/']: { ...apiProxy, rewrite: (path: string) => path.slice(base.length - 1) },
  }
  return {
    base,
    plugins: [react(), tailwindcss()],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: { host: '127.0.0.1', proxy },
    preview: { host: '127.0.0.1', proxy },
    build: {
      assetsDir: 'static/assets',
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (!id.includes('/node_modules/')) return
            if (/\/(react|react-dom|react-is|scheduler)\//.test(id)) return 'react-runtime'
            if (id.includes('/node_modules/recharts/')) return 'charts'
            if (id.includes('/node_modules/victory-vendor/') || id.includes('/node_modules/d3-')) return 'chart-math'
            if (id.includes('/node_modules/@dnd-kit/')) return 'board'
            if (/\/(zod|react-hook-form|@hookform)\//.test(id)) return 'forms'
          },
        },
      },
    },
  }
})
