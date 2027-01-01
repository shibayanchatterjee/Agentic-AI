import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // The engine serves the built editor, so that running it does not need Node.
  build: { outDir: "../src/agentflow/web", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8484" } },
});
