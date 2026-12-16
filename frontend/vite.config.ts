import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// `--mode demo` builds one self-contained HTML file that runs on saved answers, with no server.
export default defineConfig(({ mode }) => ({
  plugins: mode === "demo" ? [react(), viteSingleFile()] : [react()],
  build: { outDir: mode === "demo" ? "dist-demo" : "dist" },
  server: { proxy: { "/api": "http://localhost:8000" } },
}));
