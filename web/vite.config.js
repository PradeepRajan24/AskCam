import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server forwards these to the Python server on 8080, which also serves the built page.
const api = ['agents', 'cameras', 'notify', 'dashboard', 'keys', 'mcp', 'runs', 'videos', 'video', 'zones', 'monitors', 'alerts', 'searches', 'seen', 'moment', 'ask', 'similar', 'clips', 'footage', 'frame']

export default defineConfig({
  plugins: [react()],
  server: { proxy: Object.fromEntries(api.map((path) => [`^/${path}(/|\\?|$)`, { target: 'http://127.0.0.1:8080', changeOrigin: true }])) },
})
