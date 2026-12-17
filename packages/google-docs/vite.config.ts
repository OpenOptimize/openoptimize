import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The scorer is read from its source, so a change to it shows up without a build.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@openoptimize/scorer': path.resolve(import.meta.dirname, '../scorer/src/index.ts') },
  },
  server: { port: 5174 },
  build: {
    outDir: '.build',
    emptyOutDir: true,
    assetsInlineLimit: 100_000,
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        format: 'iife',
        entryFileNames: 'sidebar.js',
        assetFileNames: 'sidebar.[ext]',
      },
    },
  },
})
