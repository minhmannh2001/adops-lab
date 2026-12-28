import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// `npm run dev` proxies /api to the API on the host; in compose, nginx does the same.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://localhost:8090' } },
})
