import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built into ../extractor/static so FastAPI serves the editor at "/". `npm run dev` proxies the API.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: { outDir: "../extractor/static", emptyOutDir: true, chunkSizeWarningLimit: 800 },
  server: { port: 5173, proxy: { "/v1": "http://127.0.0.1:8080", "/studio": "http://127.0.0.1:8080", "/ontoview": "http://127.0.0.1:8080" } },
});
