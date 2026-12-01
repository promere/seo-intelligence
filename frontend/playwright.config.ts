import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  testMatch: "*.spec.ts",
  use: {
    baseURL: process.env.SEO_TEST_URL || "http://127.0.0.1:5173",
    channel: process.env.SEO_BROWSER_CHANNEL || undefined,
  },
});
