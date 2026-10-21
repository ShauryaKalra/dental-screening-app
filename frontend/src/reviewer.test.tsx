// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import "./i18n";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const LABELS = ["calculus", "caries", "healthy", "not_a_teeth_photo", "unclear"];
const ITEM = { id: "a".repeat(32), outcome: "ok", model_version: "v1", predictions: [{ label: "caries", confidence: 0.71 }, { label: "calculus", confidence: 0.2 }], quality: [], reviews: 0 };
const OVERVIEW = { contributions: { pending: 2, reviewed: 5, rejected: 1 }, model_version: "v1", monitor: {}, trained_on_since_deleted: [] };

function renderReviewer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/reviewer"]}><App /></MemoryRouter></QueryClientProvider>);
}

/** A tiny fake of the reviewer API, with a mutable queue and a record of what was sent. */
function fakeApi(opts: { signedIn?: boolean; disabled?: boolean; queue?: unknown[]; overview?: unknown } = {}) {
  const state = { signedIn: opts.signedIn ?? true, queue: opts.queue ?? [ITEM], reviews: [] as unknown[], logins: [] as unknown[] };
  const f = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
    if (opts.disabled) return json({ error: { code: "reviewer_disabled", message: "x" } }, 503);
    const path = url.replace("/api/reviewer", "");
    if (path === "/login") {
      const body = JSON.parse(init!.body as string);
      state.logins.push(body);
      if (body.password !== "pw") return json({ error: { code: "wrong_password", message: "x" } }, 401);
      state.signedIn = true;
      return json({ name: body.name });
    }
    if (!state.signedIn) return json({ error: { code: "not_signed_in", message: "x" } }, 401);
    if (path === "/me") return json({ name: "Dr Rao", labels: LABELS, reviewers_required: 1 });
    if (path === "/queue") return json({ remaining: state.queue.length, items: state.queue.slice(0, 5) });
    if (path === "/review") {
      state.reviews.push(JSON.parse(init!.body as string));
      state.queue = state.queue.slice(1);
      return json({ status: "reviewed", final_label: "caries" });
    }
    if (path === "/overview") return json(opts.overview ?? OVERVIEW);
    if (path === "/logout") { state.signedIn = false; return json({ ok: true }); }
    return json({}, 404);
  });
  vi.stubGlobal("fetch", f);
  return { f, state };
}

beforeEach(() => { window.scrollTo = () => {}; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); document.head.querySelectorAll('meta[name="robots"]').forEach((m) => m.remove()); });

describe("reviewer page", () => {
  it("says so when the reviewer area is switched off", async () => {
    fakeApi({ disabled: true });
    renderReviewer();
    expect(await screen.findByText(/not switched on/)).toBeInTheDocument();
  });

  it("is kept out of search engines", async () => {
    fakeApi({ signedIn: false });
    renderReviewer();
    await screen.findByLabelText("Password");
    expect(document.head.querySelector('meta[name="robots"]')).toHaveAttribute("content", "noindex, nofollow");
  });

  it("asks for a name and password, and shows a wrong password calmly", async () => {
    const { state } = fakeApi({ signedIn: false });
    renderReviewer();
    const user = userEvent.setup();
    const signIn = await screen.findByRole("button", { name: "Sign in" });
    expect(signIn).toBeDisabled();
    await user.type(screen.getByLabelText("Your name"), "Dr Rao");
    await user.type(screen.getByLabelText("Password"), "nope");
    await user.click(signIn);
    expect(await screen.findByText("That password is not right.")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/Signed in as Dr Rao/)).toBeInTheDocument();
    expect(state.logins).toHaveLength(2);
  });

  it("shows the photo with the model's guess, offers every label including healthy and not a teeth photo, and saves", async () => {
    const { state, f } = fakeApi({ queue: [ITEM, { ...ITEM, id: "b".repeat(32) }] });
    renderReviewer();
    const user = userEvent.setup();
    const img = await screen.findByAltText("A kept photo to label");
    expect(img).toHaveAttribute("src", `/api/reviewer/photo/${"a".repeat(32)}`);
    expect(screen.getByText("71%")).toBeInTheDocument();
    expect(screen.getByText(/never used as a label/)).toBeInTheDocument();
    expect(screen.getByText("2 photos waiting")).toBeInTheDocument();
    for (const l of ["Healthy, nothing to see", "Not a photo of teeth", "Unclear, cannot tell", "Tooth decay"]) expect(screen.getByLabelText(l)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save and next" });
    expect(save).toBeDisabled();                                                     // no default label: the reviewer must choose
    await user.click(screen.getByLabelText("Tooth decay"));
    await user.type(screen.getByLabelText("Note (optional)"), "clear cavity");
    await user.click(save);
    await waitFor(() => expect(state.reviews).toEqual([{ contribution_id: "a".repeat(32), label: "caries", note: "clear cavity" }]));
    await waitFor(() => expect(screen.getByAltText("A kept photo to label")).toHaveAttribute("src", `/api/reviewer/photo/${"b".repeat(32)}`));
    expect(screen.getByLabelText("Tooth decay")).not.toBeChecked();                  // the next photo starts blank
    expect(f.mock.calls.every((c) => (c[1] as RequestInit | undefined)?.credentials === "include")).toBe(true);
  });

  it("explains an empty queue and a retake outcome without a guess", async () => {
    fakeApi({ queue: [] });
    renderReviewer();
    expect(await screen.findByText("Nothing to review right now.")).toBeInTheDocument();
    cleanup();
    fakeApi({ queue: [{ ...ITEM, outcome: "poor_quality", predictions: [], quality: ["too_dark"] }] });
    renderReviewer();
    expect(await screen.findByText(/The tool made no guess/)).toBeInTheDocument();
    expect(screen.getByText(/too_dark/)).toBeInTheDocument();
  });

  it("shows drift flags, a steady model, too little data, and models trained on since-deleted photos", async () => {
    fakeApi({
      queue: [],
      overview: {
        ...OVERVIEW,
        monitor: {
          v1: { enough_data: true, flags: [{ kind: "class_mix", detail: "class mix moved by 0.60 (threshold 0.15)" }], recent: { total: 90 }, reference: { total: 100 } },
          v2: { enough_data: true, flags: [], recent: { total: 90 }, reference: { total: 100 } },
          v3: { enough_data: false, flags: [], recent: { total: 3 }, reference: { total: 0 } },
        },
        trained_on_since_deleted: [{ version: "v0", status: "champion", deleted_photos_in_training: 2 }],
      },
    });
    renderReviewer();
    expect(await screen.findByText("class mix moved by 0.60 (threshold 0.15)")).toBeInTheDocument();
    expect(screen.getByText("Steady: nothing unusual.")).toBeInTheDocument();
    expect(screen.getByText(/Not enough data yet to judge \(3 recent, 0 before\)/)).toBeInTheDocument();
    expect(screen.getByText("v0 (champion): 2 deleted photo(s)")).toBeInTheDocument();
    expect(screen.getByText(/pending 2 \/ agreed 5 \/ unclear 1/)).toBeInTheDocument();
  });

  it("signing out returns to the login form", async () => {
    fakeApi();
    renderReviewer();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  });

  it("is not linked from the public navigation", () => {
    fakeApi({ signedIn: false });
    renderReviewer();
    expect(screen.queryByRole("link", { name: /review/i })).toBeNull();
  });
});
