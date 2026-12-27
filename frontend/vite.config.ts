import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: {
      '^/chat$': 'http://127.0.0.1:8000',
      '^/auth/google/me$': 'http://127.0.0.1:8000',
    },
  },
})
