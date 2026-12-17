import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// In development the API runs on Django's own port and Vite passes /api through to it.
// The scorer is read from its source, so a change to it shows up without a build.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
      '@openoptimize/scorer': path.resolve(import.meta.dirname, '../packages/scorer/src/index.ts'),
    },
  },
  server: { port: 5173, proxy: { '/api': { target: process.env.OPENOPTIMIZE_API ?? 'http://127.0.0.1:8000', changeOrigin: false } } },
  worker: { format: 'es' },
})
