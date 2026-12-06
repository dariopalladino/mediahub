import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api to the FastAPI backend (mediactl serve, default :8000).
// In production the built assets can be served by any static host with /api
// reverse-proxied to the API.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.MEDIAHUB_API ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
