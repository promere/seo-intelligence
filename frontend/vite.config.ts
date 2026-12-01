import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [{ name: "chart-renderer", test: /node_modules[\\/]zrender[\\/]/ }],
        },
      },
    },
  },
  server: {
    proxy: Object.fromEntries(["/api", "/healthz"].map(path => [
      path, process.env.VITE_PROXY_TARGET || "http://localhost:8000",
    ])),
  },
});
