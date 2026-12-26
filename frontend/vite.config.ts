import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: Vite proxies API + WebSocket to the FastAPI server on :8000 so the
// browser sees a single origin (cookies just work). Production: either the
// backend serves frontend/dist itself, or set VITE_API_BASE_URL / VITE_WS_URL
// when the frontend is hosted separately (e.g. Cloudflare Pages).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
    },
  },
});
