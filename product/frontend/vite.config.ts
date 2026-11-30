import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
 const target = ['test', 'm08test'].includes(mode) ? 'http://127.0.0.1:8001' : 'http://127.0.0.1:8000'
 return {
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/v1': target,
      '/health': target,
    },
  },
 }
})
