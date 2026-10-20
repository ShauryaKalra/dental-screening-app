// Screenshots against the real API and model: `npm run shots`. Skipped when the sample photo is missing.
import { expect, test, type Page } from "@playwright/test";
import { execSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const PHOTO = process.env.SHOT_IMAGE ?? join(process.cwd(), "../ANN data/Calculus/Calculus/(819).jpg");
const OUT = join(process.cwd(), "../docs/screenshots/phase2");
test.skip(!existsSync(PHOTO), "sample photo not found");

async function shot(page: Page, project: string, name: string, full = false) {
  mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: join(OUT, `${project}-${name}.png`), fullPage: full });
}
async function consent(page: Page) {
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
}

test("@shots main flow", async ({ page }, info) => {
  const p = info.project.name;
  await page.goto("/");
  await shot(page, p, "01-landing");
  await consent(page);
  await shot(page, p, "02-consent", true);
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await shot(page, p, "03-capture");
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await expect(page.getByRole("button", { name: "Use this photo" })).toBeVisible();
  await shot(page, p, "04-preview");
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByLabel("No").check();
  await shot(page, p, "05-redflag");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: /What the tool noticed|could not tell|retake/ })).toBeVisible();
  await page.waitForTimeout(1200);
  const ok = await page.getByRole("meter").count();
  if (ok) await page.getByRole("switch").click();
  await page.waitForTimeout(700);
  await shot(page, p, ok ? "06-result" : "06-inconclusive", true);
});

test("@shots red flag and network error", async ({ page }, info) => {
  const p = info.project.name;
  await page.goto("/");
  await consent(page);
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByLabel("Yes").check();
  await shot(page, p, "07-redflag-yes", true);
  await page.route("**/api/analyze", (r) => r.abort("connectionfailed"));
  await page.getByRole("button", { name: "Continue to the photo result" }).click();
  await expect(page.getByRole("heading", { name: "No connection" })).toBeVisible();
  await shot(page, p, "08-network-error", true);
});

// Phase 3: the clinic finder, with the directory mocked (public Overpass servers are unreliable) over the real analyze call.
test("@shots clinic finder", async ({ page }, info) => {
  const p = info.project.name;
  const out = join(process.cwd(), "../docs/screenshots/phase3");
  mkdirSync(out, { recursive: true });
  const snap = (name: string, full = true) => page.screenshot({ path: join(out, `${p}-${name}.png`), fullPage: full });
  const clinic = (name: string, address: string, d: number, extra = {}) => ({
    name, address, lat: 18.52, lng: 73.86, distance_m: d, phone: "020 2345 6789", website: "https://example.org",
    directions_url: "https://www.google.com/maps/dir/?api=1&destination=18.5,73.8", open_now: null, rating: null, rating_count: null, ...extra });
  await page.route("**/api/geocode", (r) => r.fulfill({ json: { lat: 18.52, lng: 73.857, label: "Pune" } }));
  await page.route("**/api/clinics", (r) => r.fulfill({ json: {
    provider: "overpass", attribution: "OpenStreetMap", origin: { lat: 18.52, lng: 73.857 }, requested_radius_m: 5000, radius_m: 10000,
    clinics: [clinic("Example Dental Care", "12 Example Road, Pune", 180), clinic("Sample Smile Clinic", "4 Sample Lane, Pune", 1450, { phone: null }), clinic("Demo Dentistry", "", 3200, { website: null })],
    maps_url: "https://www.google.com/maps/search/dentist/@18.52,73.857,14z", hospital_url: "https://www.google.com/maps/search/emergency+hospital/@18.52,73.857,14z", message: null } }));
  await page.goto("/");
  await consent(page);
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByLabel("Yes").check();
  await page.getByRole("button", { name: "Continue to the photo result" }).click();
  await expect(page.getByRole("link", { name: "Nearest hospital" })).toBeVisible();
  await snap("01-urgent-result");
  await page.getByLabel("Or type a city or pincode").fill("Pune");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("Example Dental Care")).toBeVisible();
  await page.locator("#s3").scrollIntoViewIfNeeded();
  await snap("02-results");
});

// Phase 4: the real opt-in round trip. Real API, real database, real files under test-results/e2e-data.
test("@shots opt-in round trip: keep, find the file on disk, delete with the code, file is gone", async ({ page }, info) => {
  const p = info.project.name;
  const out = join(process.cwd(), "../docs/screenshots/phase4");
  mkdirSync(out, { recursive: true });
  const snap = (name: string, full = true) => page.screenshot({ path: join(out, `${p}-${name}.png`), fullPage: full });
  const photos = join(process.cwd(), "test-results/e2e-data/contributions");
  const listing = () => (existsSync(photos) ? readdirSync(photos).filter((f) => f.endsWith(".jpg")) : []);
  const before = listing();

  await page.goto("/");
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  await expect(page.getByText(/^Version /)).toBeVisible();
  await snap("01-consent-optout");
  await page.getByLabel(/Keep my photo/).check();
  await snap("02-consent-optin");
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByRole("button", { name: "Skip this question" }).click();
  const code = (await page.getByTestId("deletion-code").textContent())!.trim();
  expect(code).toMatch(/^[0-9A-Z]{4}(-[0-9A-Z]{4}){3}$/);
  await page.getByTestId("deletion-code").scrollIntoViewIfNeeded();
  await snap("03-result-with-code");
  const added = listing().filter((f) => !before.includes(f));
  expect(added).toHaveLength(1);                                    // exactly one photo kept, because the user opted in
  const bytes = readFileSync(join(photos, added[0]));
  expect(bytes.includes(Buffer.from("Exif"))).toBe(false);          // no EXIF in what was stored

  await page.goto("/delete-my-data");
  await page.getByLabel("Deletion code").fill(code.toLowerCase());
  await snap("04-delete-page", false);
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/1 photo was deleted/)).toBeVisible();
  await snap("05-deleted", false);
  expect(listing().filter((f) => !before.includes(f))).toHaveLength(0);     // gone from disk
  await page.getByLabel("Deletion code").fill(code);
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/not recognised/)).toBeVisible();     // the code works once
});

test("@shots policy pages", async ({ page }, info) => {
  const p = info.project.name;
  const out = join(process.cwd(), "../docs/screenshots/phase4");
  mkdirSync(out, { recursive: true });
  for (const [path, name] of [["/privacy", "06-privacy"], ["/about", "07-about"]]) {
    await page.goto(path);
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(out, `${p}-${name}.png`), fullPage: true });
  }
});


// Phase 5: the whole loop on the real stack. A user opts in, a reviewer labels the photo through the page, and the database,
// the manifest builder and the registry CLI see the result. Reviewer password and secret come from playwright.config.ts.
test("@shots learning loop: opt in, review in the browser, build a manifest, register and refuse an ungated promotion", async ({ page, browser }, info) => {
  const p = info.project.name;
  const out = join(process.cwd(), "../docs/screenshots/phase5");
  mkdirSync(out, { recursive: true });
  const root = join(process.cwd(), "..");
  const dataDir = join(process.cwd(), "test-results/e2e-data");
  const sh = (cmd: string) => execSync(cmd, { cwd: root, env: { ...process.env, DATA_DIR: dataDir, MODEL_REGISTRY_DIR: join(dataDir, "registry") }, encoding: "utf8" });
  const sql = (q: string) => execSync(`python - <<'PY'\nimport sqlite3;c=sqlite3.connect(r"${join(dataDir, "app.db")}");print(c.execute("""${q}""").fetchone()[0])\nPY`, { cwd: root, encoding: "utf8" }).trim();

  // 1. a user opts in and keeps a photo
  await page.goto("/");
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/, /Keep my photo/]) await page.getByLabel(l).check();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByTestId("deletion-code")).toBeVisible();
  const pendingBefore = Number(sql("select count(*) from contributions where status='pending'"));

  // 2. a reviewer signs in on the page, sees the photo and the model's guess, and labels it
  const staff = await browser.newPage({ viewport: page.viewportSize()! });
  await staff.goto("/reviewer");
  await staff.screenshot({ path: join(out, `${p}-01-login.png`), fullPage: true });
  await staff.getByLabel("Password").fill("wrong");
  await staff.getByLabel("Your name").fill("Dr Rao");
  await staff.getByRole("button", { name: "Sign in" }).click();
  await expect(staff.getByText("That password is not right.")).toBeVisible();
  await staff.getByLabel("Password").fill("e2e-review-pw");
  await staff.getByRole("button", { name: "Sign in" }).click();
  await expect(staff.getByAltText("A kept photo to label")).toBeVisible();
  await expect(staff.getByRole("radio", { name: "Not a photo of teeth" })).toBeVisible();
  await staff.screenshot({ path: join(out, `${p}-02-queue.png`), fullPage: true });
  await staff.getByRole("radio", { name: "Healthy, nothing to see" }).check();
  await staff.getByLabel("Note (optional)").fill("front teeth look fine");
  await staff.getByRole("button", { name: "Save and next" }).click();
  await expect.poll(() => Number(sql("select count(*) from contributions where status='pending'"))).toBeLessThan(pendingBefore);
  await staff.screenshot({ path: join(out, `${p}-03-after.png`), fullPage: true });
  expect(sql("select final_label from contributions where status='reviewed' order by created_at desc limit 1")).toBe("healthy");
  await staff.close();

  // 3. the manifest builder takes the agreed photo, and only it
  const line = sh("python -m ml.build_manifest").trim();
  expect(line).toMatch(/^manifest [0-9a-f]{16}: [1-9]\d* images/);
  // 4. the registry refuses a promotion with no gate verdict
  expect(() => sh("python -m ml.registry promote nothing-here 2>&1")).toThrow();
  expect(sh("python -m ml.registry list")).toContain("champion");

  // 5. clean up: deleting with the code removes the photo and its review
  const code = (await page.getByTestId("deletion-code").textContent())!.trim();
  await page.goto("/delete-my-data");
  await page.getByLabel("Deletion code").fill(code);
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/photo was deleted|photos were deleted/)).toBeVisible();
  expect(sql("select count(*) from reviews")).toBe(sql("select count(*) from reviews where contribution_id in (select id from contributions)"));
});
