import { defineConfig } from 'vitest/config'

// Unit tests cover the pure logic layer only (services / composables /
// utils). Pages stay covered by Playwright e2e (see playwright.config.ts).
export default defineConfig({
  test: {
    environment: 'happy-dom',
    include: ['tests/unit/**/*.test.ts'],
  },
})
