import { defineConfig } from "@playwright/test";
import { join } from "node:path";

// Hermetic by default: the smoke tests mock /api. `npm run shots` also starts the real API (see e2e/shots.spec.ts).
const real = !!process.env.REAL_API;
const demo = !!process.env.DEMO;          // run the demo against an already running app (DEMO_URL, default :8000), no servers started
const csp = !!process.env.CSP_E2E;        // serves the BUILT app from the API on :8100, to prove the page policy in a real browser
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  reporter: "list",
  use: { baseURL: demo ? (process.env.DEMO_URL ?? "http://localhost:8000") : "http://localhost:5199", reducedMotion: "reduce" },
  projects: [
    { name: "phone-360", use: { viewport: { width: 360, height: 780 }, hasTouch: true, isMobile: true } },
    { name: "desktop-1280", use: { viewport: { width: 1280, height: 900 } } },
  ],
  webServer: demo ? [] : [
    { command: "npm run dev -- --port 5199 --strictPort", url: "http://localhost:5199", reuseExistingServer: !process.env.CI, timeout: 60_000 },
    ...(csp ? [{
      command: "cd .. && python -m uvicorn backend.app.main:app --port 8100 --no-access-log",
      url: "http://localhost:8100/api/health", reuseExistingServer: false, timeout: 120_000,
      env: {
        SERVE_FRONTEND: "true", DATA_DIR: join(process.cwd(), "test-results/csp-data"), CLINIC_PROVIDER: "maps_link",
        REVIEWER_PASSWORD: "e2e-review-pw", SESSION_SECRET: "e2e-session-secret-e2e-session-secret", COOKIE_SECURE: "false",
      },
    }] : []),
    ...(real ? [{
      command: "cd .. && python -m uvicorn backend.app.main:app --port 8000 --no-access-log",
      url: "http://localhost:8000/api/health", reuseExistingServer: true, timeout: 120_000,
      env: {
        DATA_DIR: join(process.cwd(), "test-results/e2e-data"),
        REVIEWER_PASSWORD: "e2e-review-pw", SESSION_SECRET: "e2e-session-secret-e2e-session-secret", COOKIE_SECURE: "false", DELETE_RATE_LIMIT_PER_MIN: "100",
      },      // the real round trip writes here, never into the project data folder
    }] : []),
  ],
});
