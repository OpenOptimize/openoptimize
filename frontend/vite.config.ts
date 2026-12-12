import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// In development the API runs on Django's own port and Vite passes /api through to it.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  server: { port: 5173, proxy: { '/api': { target: process.env.OPENOPTIMIZE_API ?? 'http://127.0.0.1:8000', changeOrigin: false } } },
  worker: { format: 'es' },
})
