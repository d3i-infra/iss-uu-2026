import { defineConfig } from "vitest/config";

export default defineConfig({
  define: { __WINDOW_START__: JSON.stringify("2026-12-01 00:00:00") },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.ts"],
    passWithNoTests: true,
    setupFiles: ["./vitest.setup.ts"],
  },
});
