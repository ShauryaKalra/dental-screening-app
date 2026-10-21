// A guided walk through the running app, with screenshots and a video: `npm run demo`.
// Needs the app already running with the built frontend and the reviewer page on, for example:
//   SERVE_FRONTEND=true REVIEWER_PASSWORD=demo-review-pw SESSION_SECRET=<32+ chars> COOKIE_SECURE=false \
//     python -m uvicorn backend.app.main:app --port 8000 --no-access-log
// It uses the real model and the real database. Screenshots go to docs/screenshots/demo/ (not committed).
import { expect, test, type Page } from "@playwright/test";
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";

const ROOT = join(process.cwd(), "..");
const TOOTH = join(ROOT, "ANN data/Calculus/Calculus/(819).jpg");
const PIE = join(ROOT, "streetlight_pie_chart.png");
const BAR = join(ROOT, "bernoulli_bar_chart.png");
const OUT = join(ROOT, "docs/screenshots/demo");
const REVIEWER_PASSWORD = process.env.DEMO_REVIEWER_PASSWORD ?? "demo-review-pw";

test.skip(!existsSync(TOOTH), "sample photo not found");
test.use({ reducedMotion: "no-preference", video: "on" });

let n = 0;
const say = (msg: string) => console.log(`DEMO | ${msg}`);

async function shot(page: Page, project: string, name: string, full = true) {
  n += 1;
  await page.screenshot({ path: join(OUT, `${project}-${String(n).padStart(2, "0")}-${name}.png`), fullPage: full });
}

/** Landing, consent, upload and the red-flag question, until the answer screen is showing. */
async function run(page: Page, photo: string, opts: { optIn?: boolean; redFlag?: "yes" | "no" | "skip" } = {}) {
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  if (opts.optIn) await page.getByLabel(/Keep my photo/).check();
  await expect(page.getByText(/^Version /)).toBeVisible();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles(photo);
  await page.getByRole("button", { name: "Use this photo" }).click();
  if (opts.redFlag === "yes") {
    await page.getByLabel("Yes").check();
    await page.getByRole("button", { name: "Continue to the photo result" }).click();
  } else if (opts.redFlag === "no") {
    await page.getByLabel("No").check();
    await page.getByRole("button", { name: "Continue" }).click();
  } else {
    await page.getByRole("button", { name: "Skip this question" }).click();
  }
}

test("@demo walk through the whole product", async ({ page }, info) => {
  test.setTimeout(240_000);
  const p = info.project.name;
  n = 0;
  say(`viewport ${p}`);

  // 1. landing and consent
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Begin" })).toBeVisible();
  await shot(page, p, "landing");
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  await expect(page.getByText(/^Version /)).toBeVisible();
  say(`consent: three required boxes ticked, optional keep-my-photo box is ${(await page.getByLabel(/Keep my photo/).isChecked()) ? "TICKED" : "unticked by default"}`);
  await shot(page, p, "consent");
  await page.goto("/");

  // 2. a real tooth photo, normal result
  await run(page, TOOTH, { redFlag: "no" });
  await expect(page.getByRole("meter")).toBeVisible();
  const finding = (await page.locator("section").filter({ hasText: "Finding" }).locator("p.font-display").first().textContent())?.trim();
  const conf = await page.getByRole("meter").getAttribute("aria-valuenow");
  const urgency = (await page.getByText(/Routine|See a dentist soon|Urgent: get care now/).first().textContent())?.trim();
  say(`result: "${finding}", model confidence ${conf}%, urgency "${urgency}"`);
  await page.getByRole("switch").click();
  await page.waitForTimeout(800);
  await shot(page, p, "result-with-heatmap");

  // 3. dentists near you, by typing a place (real geocoder; the directory may be slow or unreachable)
  await page.getByLabel("Or type a city or pincode").fill("Pune");
  await page.getByRole("button", { name: "Search" }).click();
  const list = page.getByRole("list", { name: "Nearby dentists" });
  const fallback = page.getByText(/not reachable right now|could not load dentists|No dentists were found/);
  await expect(list.or(fallback).first()).toBeVisible({ timeout: 60_000 });
  say(`dentist finder: ${(await list.count()) ? `${await list.locator("li").count()} clinics listed` : `no list, showed: "${(await fallback.first().textContent())?.trim().slice(0, 90)}"`}`);
  await page.locator("#s3").scrollIntoViewIfNeeded();
  await shot(page, p, "dentists");

  // 4. red flag: the urgent path, whatever the model says
  await page.getByRole("button", { name: "Start over" }).click();
  await run(page, TOOTH, { redFlag: "yes" });
  await expect(page.getByRole("link", { name: "Nearest hospital" })).toBeVisible();
  say(`red flag yes: urgency "${(await page.getByText(/Urgent: get care now/).first().textContent())?.trim()}", hospital link shown, finder moved up`);
  await shot(page, p, "urgent");

  // 5. a photo that is too bright: no finding, just a retake request
  await page.getByRole("button", { name: "Start over" }).click();
  await run(page, BAR, { redFlag: "skip" });
  await expect(page.getByRole("heading", { name: /retake that photo/ })).toBeVisible();
  say(`bar chart: no finding. Screen says: "${(await page.getByRole("list").first().textContent())?.trim().slice(0, 80)}"`);
  await shot(page, p, "retake-too-bright");

  // 6. the known limit, shown honestly: a pie chart that passes the quality gate still gets a finding
  await page.getByRole("button", { name: "Start over" }).click();
  await run(page, PIE, { redFlag: "skip" });
  await expect(page.getByRole("meter").or(page.getByRole("heading", { name: /retake|could not tell/ })).first()).toBeVisible();
  if (await page.getByRole("meter").count()) {
    say(`KNOWN LIMIT: a pie chart (not teeth) got "${(await page.locator("p.font-display").filter({ hasText: /Possible|No clear/ }).first().textContent())?.trim()}" at ${await page.getByRole("meter").getAttribute("aria-valuenow")}%. The README documents this.`);
  } else {
    say("pie chart was stopped (retake or could not tell)");
  }
  await shot(page, p, "known-limit-pie-chart");

  // 7. opt in to keep a photo: get a deletion code, a reviewer labels it, then the user deletes it
  await page.getByRole("button", { name: "Start over" }).click();
  await run(page, TOOTH, { optIn: true, redFlag: "skip" });
  await expect(page.getByTestId("deletion-code")).toBeVisible();
  const code = (await page.getByTestId("deletion-code").textContent())!.trim();
  say(`opt-in: photo kept, deletion code ${code}`);
  await page.getByTestId("deletion-code").scrollIntoViewIfNeeded();
  await shot(page, p, "opt-in-deletion-code", false);

  const staff = await page.context().newPage();
  await staff.goto("/reviewer");
  await shot(staff, p, "reviewer-login", false);
  await staff.getByLabel("Your name").fill("Dr Demo");
  await staff.getByLabel("Password").fill(REVIEWER_PASSWORD);
  await staff.getByRole("button", { name: "Sign in" }).click();
  await expect(staff.getByAltText("A kept photo to label")).toBeVisible();
  say("reviewer: signed in, photo and the model's guess shown, no label preselected");
  await shot(staff, p, "reviewer-queue");
  // The queue is oldest first. If an earlier, interrupted demo left photos in this scratch database, label those too.
  const empty = staff.getByText("Nothing to review right now.");
  for (let i = 0; i < 10 && (await empty.count()) === 0; i++) {
    await staff.getByRole("radio", { name: "Tartar buildup" }).check();
    await staff.getByLabel("Note (optional)").fill("demo label");
    await staff.getByRole("button", { name: "Save and next" }).click();
    await staff.waitForTimeout(700);
  }
  await expect(empty).toBeVisible();
  say(`reviewer: label saved. Overview reads "${(await staff.getByText(/pending \d+ \/ agreed/).textContent())?.trim()}"`);
  await shot(staff, p, "reviewer-done");
  await staff.close();

  await page.goto("/delete-my-data");
  await page.getByLabel("Deletion code").fill(code.toLowerCase());
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/photo was deleted|photos were deleted/)).toBeVisible();
  say("delete my data: code accepted, photo and its review deleted, consent withdrawn");
  await shot(page, p, "deleted", false);
  await page.getByLabel("Deletion code").fill(code);
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/not recognised/)).toBeVisible();
  say("delete my data: the same code a second time is refused");

  // 8. the honest pages
  for (const [path, name] of [["/privacy", "privacy-draft"], ["/about", "about-limits"]]) {
    await page.goto(path);
    await page.waitForTimeout(300);
    await shot(page, p, name);
  }
  say("privacy page is marked DRAFT with highlighted blanks; about page lists what it cannot do");
});
