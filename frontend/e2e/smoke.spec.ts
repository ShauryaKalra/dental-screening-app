import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const heatmap = readFileSync("e2e/fixtures/heatmap.png").toString("base64");
const OK = {
  request_id: "r1", model_version: "test", status: "ok", quality: { ok: true, issues: [] },
  predictions: [{ label: "caries", confidence: 0.71 }, { label: "discoloration", confidence: 0.2 }, { label: "ulcer", confidence: 0.09 }],
  top: { label: "caries", display_name: "Possible signs of tooth decay", confidence: 0.71 }, urgency: "soon",
  advice: { summary: "Summary.", tips: ["Brush twice a day"], sections: { about: "About.", at_home: ["Brush twice a day"], avoid: ["Sugary snacks"], see_dentist: "See a dentist." } },
  heatmap: { mime: "image/png", data_base64: heatmap }, message: null, disclaimer: "This is a screening aid, not a diagnosis.",
  see_a_dentist: "If something looks wrong, please see a dentist.", red_flag: false, deletion_code: null,
};

async function mockConsent(page: Page) {
  await page.route("**/api/policy-version", (r) => r.fulfill({ json: { policy_version: "draft-0" } }));
  await page.route("**/api/consent", (r) => r.fulfill({ json: { consent_id: "consent-1" } }));
}
async function mock(page: Page, body: object = OK, status = 200) {
  await mockConsent(page);
  await page.route("**/api/analyze", (r) => r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) }));
}
async function expectClean(page: Page) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
}
async function noHorizontalScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}
async function toCapture(page: Page) {
  await page.goto("/");
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  await page.getByRole("button", { name: "Agree and continue" }).click();
}
async function toRedFlag(page: Page) {
  await toCapture(page);
  await page.locator('input[type="file"]:not([capture])').setInputFiles("e2e/fixtures/photo.jpg");
  await page.getByRole("button", { name: "Use this photo" }).click();
}

test("every screen is accessible and fits the viewport", async ({ page }) => {
  await mock(page);
  await page.goto("/");
  await expectClean(page); await noHorizontalScroll(page);
  await page.getByRole("button", { name: "Begin" }).click();
  await expectClean(page); await noHorizontalScroll(page);
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/]) await page.getByLabel(l).check();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await expectClean(page); await noHorizontalScroll(page);
  await page.locator('input[type="file"]:not([capture])').setInputFiles("e2e/fixtures/photo.jpg");
  await expect(page.getByRole("button", { name: "Use this photo" })).toBeVisible();
  await expectClean(page);
  await page.getByRole("button", { name: "Use this photo" }).click();
  await expectClean(page); await noHorizontalScroll(page);
  await page.getByLabel("Yes").check();
  await expectClean(page);
  await page.getByRole("button", { name: "Continue to the photo result" }).click();
  await expect(page.getByText("Possible signs of tooth decay")).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
  await page.getByRole("switch").click();
  await expectClean(page);
});

test("inconclusive and error states are accessible", async ({ page }) => {
  await mock(page, { ...OK, status: "inconclusive", top: null, advice: null, heatmap: null });
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByRole("heading", { name: /could not tell/ })).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
});

test("server error state is accessible", async ({ page }) => {
  await mock(page, { error: { code: "server_error", message: "x" } }, 500);
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByRole("heading", { name: /went wrong/ })).toBeVisible();
  await expectClean(page);
});

test("the page makes no third-party requests", async ({ page }) => {
  const external: string[] = [];
  page.on("request", (r) => { const u = new URL(r.url()); if (!["localhost", "127.0.0.1"].includes(u.hostname) && u.protocol.startsWith("http")) external.push(r.url()); });
  await mock(page);
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByText("Possible signs of tooth decay")).toBeVisible();
  expect(external).toEqual([]);
});

test("keyboard alone can complete consent", async ({ page }) => {
  await mockConsent(page);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Begin" })).toBeVisible();      // wait for the first render before using the keyboard
  for (let i = 0; i < 3; i++) await page.keyboard.press("Tab");                 // skip link, wordmark link, then Begin
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Before you start" })).toBeFocused();
  for (let i = 0; i < 3; i++) { await page.keyboard.press("Tab"); await page.keyboard.press("Space"); }
  await expect(page.getByText("Version draft-0")).toBeVisible();
  for (let i = 0; i < 3; i++) await page.keyboard.press("Tab");                 // optional box, policy link, then the button
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Take a photo" })).toBeVisible();
});

const CLINICS = {
  provider: "overpass", attribution: "OpenStreetMap", origin: { lat: 18.52, lng: 73.857 }, requested_radius_m: 5000, radius_m: 10000,
  clinics: [
    { name: "Smile House", address: "12 Lane, Pune", lat: 18.521, lng: 73.858, distance_m: 180, phone: "020 2345 6789", website: "https://smile.example", directions_url: "https://www.google.com/maps/dir/?api=1&destination=18.5,73.8", open_now: null, rating: null, rating_count: null },
    { name: "Clinic Two", address: "", lat: 18.53, lng: 73.86, distance_m: 1450, phone: null, website: null, directions_url: "https://www.google.com/maps/dir/?api=1&destination=18.5,73.8", open_now: null, rating: null, rating_count: null },
  ],
  maps_url: "https://www.google.com/maps/search/dentist/@18.52,73.857,14z", hospital_url: "https://www.google.com/maps/search/emergency+hospital/@18.52,73.857,14z", message: null,
};

async function toResult(page: Page, urgency: string) {
  await mock(page, { ...OK, urgency });
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByText("Possible signs of tooth decay")).toBeVisible();
}

test("clinic finder: typed place, results, widened note and urgent hospital link are accessible", async ({ page }) => {
  await page.route("**/api/geocode", (r) => r.fulfill({ json: { lat: 18.52, lng: 73.857, label: "Pune" } }));
  await page.route("**/api/clinics", (r) => r.fulfill({ json: CLINICS }));
  await toResult(page, "urgent");
  await expect(page.getByRole("link", { name: "Nearest hospital" })).toBeVisible();
  await expectClean(page);
  await page.getByLabel("Or type a city or pincode").fill("Pune");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("Smile House")).toBeVisible();
  await expect(page.getByText(/widened the search to 10 km/)).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
});

test("clinic finder: denied location and not-found place are accessible", async ({ page, context }) => {
  await context.grantPermissions([]);
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "geolocation", { value: { getCurrentPosition: (_ok: unknown, err: (e: unknown) => void) => err({ code: 1, PERMISSION_DENIED: 1, TIMEOUT: 3 }) } });
  });
  await page.route("**/api/geocode", (r) => r.fulfill({ status: 422, json: { error: { code: "place_not_found", message: "x" } } }));
  await toResult(page, "soon");
  await page.getByRole("button", { name: "Use my location" }).click();
  await expect(page.getByText(/Location access was blocked/)).toBeVisible();
  await expectClean(page);
  await page.getByLabel("Or type a city or pincode").fill("zzzz");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByText(/could not find that place/)).toBeVisible();
  await expectClean(page);
});

test("soon and urgent put the finder before the advice; routine keeps it last", async ({ page }) => {
  await toResult(page, "soon");
  const order = async () => page.locator("h2").allTextContents();
  expect((await order()).slice(0, 3)).toEqual(["Finding", "Dentists near you", "What you can do"]);
  await page.unroute("**/api/analyze");
  await mock(page, { ...OK, urgency: "routine" });
  await page.getByRole("button", { name: "Start over" }).click();
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByText("Possible signs of tooth decay")).toBeVisible();
  expect((await order()).slice(0, 3)).toEqual(["Finding", "What you can do", "Dentists near you"]);
});

test("privacy, about and delete my data pages are accessible and fit the viewport", async ({ page }) => {
  await mockConsent(page);
  for (const [path, heading] of [["/privacy", "Privacy policy"], ["/about", "How this works"], ["/delete-my-data", "Delete my data"]]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expectClean(page); await noHorizontalScroll(page);
  }
  await page.goto("/privacy");
  await expect(page.getByText("DRAFT, needs legal review")).toBeVisible();
});

test("delete my data: success and unknown code are accessible", async ({ page }) => {
  await page.goto("/delete-my-data");
  await page.route("**/api/data/delete", (r) => r.fulfill({ status: 422, json: { error: { code: "code_not_found", message: "x" } } }));
  await page.getByLabel("Deletion code").fill("0000-0000-0000-0000");
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/not recognised/)).toBeVisible();
  await expectClean(page);
  await page.unroute("**/api/data/delete");
  await page.route("**/api/data/delete", (r) => r.fulfill({ json: { deleted: 1, consent_withdrawn: true } }));
  await page.getByLabel("Deletion code").fill("ABCD-EFGH-JKMN-PQRS");
  await page.getByRole("button", { name: "Delete my photo" }).click();
  await expect(page.getByText(/1 photo was deleted/)).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
});

test("opt-in shows the deletion code on the result and on a retake screen, and sends the consent id", async ({ page }) => {
  let form = "";
  await mockConsent(page);
  await page.route("**/api/analyze", (r) => { form = r.request().postData() ?? ""; return r.fulfill({ json: { ...OK, deletion_code: "ABCD-EFGH-JKMN-PQRS" } }); });
  await page.goto("/");
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/, /Keep my photo/]) await page.getByLabel(l).check();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles("e2e/fixtures/photo.jpg");
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByTestId("deletion-code")).toHaveText("ABCD-EFGH-JKMN-PQRS");
  expect(form).toContain('name="contribute"\r\n\r\ntrue');
  expect(form).toContain("consent-1");
  await expectClean(page); await noHorizontalScroll(page);
  await page.unroute("**/api/analyze");
  await page.route("**/api/analyze", (r) => r.fulfill({ json: { ...OK, status: "inconclusive", top: null, advice: null, heatmap: null, deletion_code: "WXYZ-1234-5678-9ABC" } }));
  await page.getByRole("button", { name: "Start over" }).click();
  await page.getByRole("button", { name: "Begin" }).click();
  for (const l of [/18 or older/, /screening aid and not a diagnosis/, /analysed and not stored/, /Keep my photo/]) await page.getByLabel(l).check();
  await page.getByRole("button", { name: "Agree and continue" }).click();
  await page.locator('input[type="file"]:not([capture])').setInputFiles("e2e/fixtures/photo.jpg");
  await page.getByRole("button", { name: "Use this photo" }).click();
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByTestId("deletion-code")).toHaveText("WXYZ-1234-5678-9ABC");
  await expectClean(page);
});

test("without opt-in the request carries no consent id and no code is shown", async ({ page }) => {
  let form = "";
  await mockConsent(page);
  await page.route("**/api/analyze", (r) => { form = r.request().postData() ?? ""; return r.fulfill({ json: OK }); });
  await toRedFlag(page);
  await page.getByRole("button", { name: "Skip this question" }).click();
  await expect(page.getByText("Possible signs of tooth decay")).toBeVisible();
  expect(form).toContain('name="contribute"\r\n\r\nfalse');
  expect(form).not.toContain("consent_id");
  await expect(page.getByTestId("deletion-code")).toHaveCount(0);
});

const ITEM = { id: "a".repeat(32), outcome: "ok", model_version: "v1", predictions: [{ label: "caries", confidence: 0.71 }, { label: "calculus", confidence: 0.2 }], quality: [], reviews: 0 };
const LABELS = ["calculus", "caries", "discoloration", "gingivitis", "ulcer", "healthy", "not_a_teeth_photo", "unclear"];

async function mockReviewer(page: Page, opts: { signedIn: boolean; queue?: object[] }) {
  let signedIn = opts.signedIn;
  let queue = opts.queue ?? [ITEM];
  await page.route("**/api/reviewer/**", async (r) => {
    const path = new URL(r.request().url()).pathname.replace("/api/reviewer", "");
    if (path === "/login") { signedIn = true; return r.fulfill({ json: { name: "Dr Rao" } }); }
    if (path === "/logout") { signedIn = false; return r.fulfill({ json: { ok: true } }); }
    if (path.startsWith("/photo/")) return r.fulfill({ contentType: "image/jpeg", body: readFileSync("e2e/fixtures/photo.jpg") });
    if (!signedIn) return r.fulfill({ status: 401, json: { error: { code: "not_signed_in", message: "x" } } });
    if (path === "/me") return r.fulfill({ json: { name: "Dr Rao", labels: LABELS, reviewers_required: 1 } });
    if (path === "/queue") return r.fulfill({ json: { remaining: queue.length, items: queue } });
    if (path === "/review") { queue = queue.slice(1); return r.fulfill({ json: { status: "reviewed", final_label: "caries" } }); }
    if (path === "/overview") return r.fulfill({ json: {
      contributions: { pending: 2, reviewed: 5, rejected: 1 }, model_version: "v1",
      monitor: { v1: { enough_data: true, flags: [{ kind: "class_mix", detail: "class mix moved by 0.60 (threshold 0.15)" }], recent: { total: 90 }, reference: { total: 100 } } },
      trained_on_since_deleted: [{ version: "v0", status: "champion", deleted_photos_in_training: 2 }] } });
    return r.fulfill({ status: 404, json: {} });
  });
}

test("reviewer page: login, labelling and overview are accessible and fit the viewport", async ({ page }) => {
  await mockReviewer(page, { signedIn: false });
  await page.goto("/reviewer");
  await expect(page.getByLabel("Password")).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
  await page.getByLabel("Your name").fill("Dr Rao");
  await page.getByLabel("Password").fill("whatever");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByAltText("A kept photo to label")).toBeVisible();
  await expect(page.getByText("class mix moved by 0.60")).toBeVisible();
  await expectClean(page); await noHorizontalScroll(page);
  await page.getByLabel("Healthy, nothing to see").check();
  await page.getByRole("button", { name: "Save and next" }).click();
  await expect(page.getByText("Nothing to review right now.")).toBeVisible();
  await expectClean(page);
});

test("reviewer page can be driven by keyboard alone", async ({ page }) => {
  await mockReviewer(page, { signedIn: true });
  await page.goto("/reviewer");
  await expect(page.getByAltText("A kept photo to label")).toBeVisible();
  await page.getByRole("radio", { name: "Tooth decay" }).focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("radio", { name: "Tooth decay" })).toBeChecked();
  await page.keyboard.press("Tab");           // radios are one tab stop, so the next stop is the note
  await page.keyboard.type("looks clear");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Nothing to review right now.")).toBeVisible();
});
