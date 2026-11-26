import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Deployed under https://call-minna.hehaizhao.site/pilot/ ; local dev keeps "/".
const base = process.env.PILOT_BASE ?? "/";

export default defineConfig({
  base,
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/v1": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000"
    }
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test-setup.ts"
  }
});
