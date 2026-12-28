import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    host: '127.0.0.1',
    proxy: {
      '^/gmail/accounts(/[0-9]+/schedule)?$': 'http://127.0.0.1:8000',
      '^/gmail/jobs[?]account_id=[0-9]+$': 'http://127.0.0.1:8000',
      '^/conversations(/[0-9]+)?([?].*)?$': 'http://127.0.0.1:8000',
      '^/chat$': 'http://127.0.0.1:8000',
      '^/auth/google/me$': 'http://127.0.0.1:8000',
    },
  },
})
