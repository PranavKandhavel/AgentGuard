import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Only this computer can open the dashboard (same idea as the API's 127.0.0.1).
    host: '127.0.0.1',
    port: 5173,
    // The PROXY: the browser only ever talks to localhost:5173. Vite passes
    // every /api/... request on to AgentGuard, so for the browser it is all
    // one origin and CORS never comes up. "/api/approvals" -> ":8000/approvals".
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
