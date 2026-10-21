// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import "./i18n";
import type { AnalyzeResponse } from "./types";

vi.mock("./image", () => ({ downscale: async (f: Blob) => f, targetSize: () => ({ width: 1, height: 1 }) }));

const OK: AnalyzeResponse = {
  request_id: "r1", model_version: "test", status: "ok", quality: { ok: true, issues: [] },
  predictions: [{ label: "caries", confidence: 0.71 }, { label: "calculus", confidence: 0.2 }],
  top: { label: "caries", display_name: "Possible signs of tooth decay", confidence: 0.71 },
  urgency: "soon",
  advice: { summary: "Summary.", tips: ["Brush twice a day"], sections: { about: "About.", at_home: ["Brush twice a day"], avoid: ["Sugary snacks"], see_dentist: "See a dentist." } },
  heatmap: { mime: "image/png", data_base64: "AAAA" }, message: null,
  disclaimer: "Not a diagnosis.", see_a_dentist: "See a dentist.", red_flag: false, deletion_code: null,
};

/** One fetch mock for the whole flow: policy version and consent succeed, /api/analyze answers with `body` (or `analyzeResponse`). */
const reply = (body: Partial<AnalyzeResponse>, analyzeResponse?: () => Promise<Response>) =>
  vi.fn().mockImplementation(async (url: string) => {
    if (url === "/api/policy-version") return new Response('{"policy_version":"draft-0"}', { status: 200 });
    if (url === "/api/consent") return new Response('{"consent_id":"consent-1"}', { status: 200 });
    return analyzeResponse ? analyzeResponse() : new Response(JSON.stringify({ ...OK, ...body }), { status: 200 });
  });
const analyzeForm = (f: ReturnType<typeof vi.fn>) => f.mock.calls.find((c) => c[0] === "/api/analyze")![1].body as FormData;

function setup() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter><App /></MemoryRouter></QueryClientProvider>);
}

async function toCapture(user: ReturnType<typeof userEvent.setup>, opts: { contribute?: boolean } = {}) {
  await user.click(screen.getByRole("button", { name: "Begin" }));
  await user.click(screen.getByLabelText(/18 or older/));
  await user.click(screen.getByLabelText(/screening aid and not a diagnosis/));
  await user.click(screen.getByLabelText(/analysed and not stored/));
  if (opts.contribute) await user.click(screen.getByLabelText(/Keep my photo/));
  await user.click(screen.getByRole("button", { name: "Agree and continue" }));
}

async function upload(user: ReturnType<typeof userEvent.setup>) {
  const input = document.querySelector('input[type="file"]:not([capture])') as HTMLInputElement;
  await user.upload(input, new File(["x"], "t.jpg", { type: "image/jpeg" }));
  await user.click(await screen.findByRole("button", { name: "Use this photo" }));
}

beforeEach(() => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
  window.scrollTo = () => {};
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("consent step", () => {
  it("blocks continuing until the three required boxes are ticked, and the optional one starts unticked", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply({}));
    setup();
    await user.click(screen.getByRole("button", { name: "Begin" }));
    const agree = screen.getByRole("button", { name: "Agree and continue" });
    expect(agree).toBeDisabled();
    expect(screen.getByLabelText(/Keep my photo/)).not.toBeChecked();
    await user.click(screen.getByLabelText(/18 or older/));
    await user.click(screen.getByLabelText(/screening aid and not a diagnosis/));
    expect(agree).toBeDisabled();
    await user.click(screen.getByLabelText(/analysed and not stored/));
    await waitFor(() => expect(agree).toBeEnabled());
  });
});

describe("analysis flow", () => {
  it("goes from consent to a result and sends contribute=false by default", async () => {
    const user = userEvent.setup();
    const f = reply({});
    vi.stubGlobal("fetch", f);
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByLabelText("No"));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Possible signs of tooth decay")).toBeInTheDocument();
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "71");
    expect(screen.getByText("See a dentist soon")).toBeInTheDocument();
    const form = analyzeForm(f);
    expect(form.get("contribute")).toBe("false");
    expect(form.get("red_flag")).toBe("false");
    expect(screen.queryByTestId("deletion-code")).toBeNull();
  });

  it("sends contribute=true and shows the deletion code when the user opted in", async () => {
    const user = userEvent.setup();
    const f = reply({ deletion_code: "ABCD-1234" });
    vi.stubGlobal("fetch", f);
    setup();
    await toCapture(user, { contribute: true });
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    expect(await screen.findByTestId("deletion-code")).toHaveTextContent("ABCD-1234");
    expect(analyzeForm(f).get("contribute")).toBe("true");
    expect(analyzeForm(f).get("consent_id")).toBe("consent-1");
  });

  it("shows the urgent message when the red flag answer is yes", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply({ urgency: "urgent", red_flag: true }));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByLabelText("Yes"));
    expect(screen.getAllByRole("alert")[0]).toHaveTextContent("Please get urgent care");
    await user.click(screen.getByRole("button", { name: "Continue to the photo result" }));
    expect(await screen.findByText("Urgent: get care now")).toBeInTheDocument();
    expect(screen.getAllByRole("alert").length).toBeGreaterThan(0);
  });

  it("toggles the heatmap and never says 'you have'", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply({}));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    await screen.findByText("Possible signs of tooth decay");
    const map = screen.getByTestId("heatmap");
    expect(map.style.opacity).toBe("0");
    await user.click(screen.getByRole("switch"));
    expect(map.style.opacity).toBe("0.7");
    expect(screen.getByText(/Fig\. 1/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/you have\b/i);
  });
});

describe("review label", () => {
  const run = async (body: Partial<AnalyzeResponse>) => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply(body));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    await screen.findByText("Possible signs of tooth decay");
  };

  it("says reviewed only when the API says the text is the approved text", async () => {
    await run({ advice_reviewed: true });
    expect(screen.getByText(/Wording reviewed by a dentist/)).toBeInTheDocument();
    expect(screen.queryByText(/Draft wording/)).toBeNull();
  });

  it("falls back to the draft label otherwise", async () => {
    await run({ advice_reviewed: false });
    expect(screen.getByText(/Draft wording/)).toBeInTheDocument();
  });
});

describe("look-alike note", () => {
  const run = async (advice: AnalyzeResponse["advice"]) => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply({ advice }));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    await screen.findByText("Possible signs of tooth decay");
  };
  const base = OK.advice!;

  it("is shown when the advice carries one", async () => {
    await run({ ...base, look_alike: "Tartar and gum inflammation often look alike." });
    expect(screen.getByText("Worth knowing")).toBeInTheDocument();
    expect(screen.getByText(/often look alike/)).toBeInTheDocument();
  });

  it("is absent when the advice has none", async () => {
    await run(base);
    expect(screen.queryByText("Worth knowing")).toBeNull();
  });
});

describe("problem states", () => {
  const cases: [string, Partial<AnalyzeResponse>, RegExp][] = [
    ["inconclusive", { status: "inconclusive", top: null, advice: null, heatmap: null }, /could not tell/],
    ["poor quality", { status: "poor_quality", top: null, advice: null, heatmap: null, predictions: [], quality: { ok: false, issues: [{ code: "too_dark", message: "dark" }] } }, /retake that photo/],
  ];
  it.each(cases)("%s shows no finding card, and offers retake tips", async (_n, body, title) => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply(body));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.getByText("Tips for a better photo")).toBeInTheDocument();
  });

  it("network failure keeps the photo and offers try again", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => {
      if (url === "/api/policy-version") return new Response('{"policy_version":"draft-0"}', { status: 200 });
      if (url === "/api/consent") return new Response('{"consent_id":"c"}', { status: 200 });
      throw new TypeError("Failed to fetch");
    }));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    expect(await screen.findByRole("heading", { name: "No connection" })).toBeInTheDocument();
    vi.stubGlobal("fetch", reply({}));
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByText("Possible signs of tooth decay")).toBeInTheDocument());
  });

  it("server error shows a calm message", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", reply({}, async () => new Response("{}", { status: 500 })));
    setup();
    await toCapture(user);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Skip this question" }));
    expect(await screen.findByRole("heading", { name: "Something went wrong on our side" })).toBeInTheDocument();
  });
});
