import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import pkg from './package.json' with { type: 'json' }

// In development the API runs on Django's own port and Vite passes /api through to it.
// The scorer is read from its source, so a change to it shows up without a build.
// The app's own version, shown in the menu. The builder and scorer have versions of their own.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
      '@openoptimize/scorer': path.resolve(import.meta.dirname, '../packages/scorer/src/index.ts'),
    },
  },
  server: { port: 5173, proxy: { '/api': { target: process.env.OPENOPTIMIZE_API ?? 'http://127.0.0.1:8000', changeOrigin: false } } },
  worker: { format: 'es' },
})
