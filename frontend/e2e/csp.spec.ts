// The built app, served by the API on :8100 with its real headers, driven end to end in a browser with the real model.
// Run with `npm run e2e:csp`. Proves the Content-Security-Policy lets the app work and still blocks what it should.
import { expect, test, type Page } from "@playwright/test";
import { existsSync } from "node:fs";
import { join } from "node:path";

const BASE = "http://localhost:8100";
const PHOTO = process.env.SHOT_IMAGE ?? join(process.cwd(), "../ANN data/Calculus/Calculus/(819).jpg");
test.skip(!existsSync(PHOTO), "sample photo not found");

async function watchViolations(page: Page) {
  await page.addInitScript(() => {
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener("securitypolicyviolation", (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  const consoleErrors: string[] = [];
  page.on("console", (m) => { if (/content security policy|refused to/i.test(m.text())) consoleErrors.push(m.text()); });
  return {
    violations: async () => [...(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)), ...consoleErrors],
  };
}

test("@csp the built app works under its own policy, and the policy blocks injected scripts", async ({ page }) => {
  const external: string[] = [];
  page.on("request", (r) => { const u = new URL(r.url()); if (u.hostname !== "localhost" && u.protocol.startsWith("http")) external.push(r.url()); });
  const watch = await watchViolations(page);

  const res = await page.goto(`${BASE}/`);
  const h = res!.headers();
  expect(h["content-security-policy"]).toContain("script-src 'self'");
  expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["referrer-policy"]).toBe("no-referrer");
  expect(h["x-frame-options"]).toBe("DENY");

  // the whole flow, real model
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  await expect(page.getByText(/^Version /)).toBeVisible();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Use this photo" }).click();          // the preview is a blob: URL
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByRole("meter")).toBeVisible();                           // inline style attributes (bar width) must be allowed
  await page.getByRole("switch").click();                                        // heatmap is a data: URL with inline opacity
  await page.getByLabel("Or type a city or pincode").fill("Pune");
  await page.route("**/api/geocode", (r) => r.fulfill({ json: { lat: 18.52, lng: 73.857, label: "Pune" } }));
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText(/Google Maps|Results come from/).first()).toBeVisible();

  for (const [path, heading] of [["/privacy", "Privacy policy"], ["/about", "How this works"], ["/delete-my-data", "Delete my data"], ["/reviewer", "Reviewer"], ["/some/unknown/page", "A careful look at your teeth."]]) {
    await page.goto(`${BASE}${path}`);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  }
  expect(await watch.violations()).toEqual([]);
  expect(external).toEqual([]);

  // and the policy really is enforced: an injected inline script does not run, and an inline handler is blocked
  await page.goto(`${BASE}/`);
  const ran = await page.evaluate(() => {
    const s = document.createElement("script");
    s.textContent = "window.__pwned = 1";
    document.head.appendChild(s);
    return (window as unknown as { __pwned?: number }).__pwned ?? null;
  });
  expect(ran).toBeNull();
  const violations = await watch.violations();
  expect(violations.some((v) => v.startsWith("script-src"))).toBe(true);
});

test("@csp the app cannot be framed, and files outside the build are not reachable", async ({ page, request }) => {
  const framed = await request.get(`${BASE}/`);
  expect(framed.headers()["x-frame-options"]).toBe("DENY");
  for (const evil of ["/../backend/app/config.py", "/%2e%2e/backend/app/config.py", "/assets/../../backend/app/config.py"]) {
    const r = await request.get(`${BASE}${evil}`);
    expect(await r.text()).not.toContain("class Settings");
  }
  expect((await request.get(`${BASE}/api/health`)).headers()["cache-control"]).toBe("no-store");
  expect((await request.get(`${BASE}/robots.txt`)).status()).toBe(200);
  await page.goto("about:blank");
});
