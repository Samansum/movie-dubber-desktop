import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'

export default defineConfig({
  plugins: [vue()],
  root: path.resolve(import.meta.dirname, 'frontend'),
  base: './',
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, 'frontend/src')
    }
  },
  server: {
    port: 5173,
    strictPort: true
  },
  build: {
    outDir: path.resolve(import.meta.dirname, 'dist/renderer'),
    emptyOutDir: true
  }
})
