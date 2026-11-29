import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end smoke tests against a RUNNING stack (they do not start servers).
 *
 * Without Docker (defaults): Django on :8000, storefront on :3000, admin on :3001,
 * seeded with `SEED_PASSWORD=... manage.py seed_dev`. See web/e2e/README.md.
 * With Docker/Nginx: E2E_STORE_ORIGIN_TEMPLATE=http://{slug}.localhost
 *                    E2E_ADMIN_ORIGIN_TEMPLATE=http://{slug}.localhost
 */
export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
