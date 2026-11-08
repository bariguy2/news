import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'


export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // Cookie-bearing operator/activity requests stay same-origin in development.
  server: { proxy: Object.fromEntries(['/api/operator', '/api/activity'].map((path) => [path, {
    target: loadEnv(mode, process.cwd(), '').VITE_API_BASE || 'http://localhost:8000', changeOrigin: true,
    configure: (proxy) => proxy.on('proxyReq', (outgoing, incoming) => {
      outgoing.setHeader('x-news-proxy-peer', incoming.socket.remoteAddress || 'unknown')
    }),
  }])) },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['src/**/*.test.{js,jsx}'],
    setupFiles: './src/test/setup.js',
  },
}))
