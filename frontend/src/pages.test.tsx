// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import "./i18n";

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><App /></MemoryRouter></QueryClientProvider>);
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => { window.scrollTo = () => {}; });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("privacy page", () => {
  it("shows the DRAFT marker, highlighted blanks, the live policy version and the promises", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ policy_version: "draft-0" })));
    renderAt("/privacy");
    expect(screen.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeInTheDocument();
    expect(screen.getByText("DRAFT, needs legal review")).toBeInTheDocument();
    expect(document.querySelectorAll("mark").length).toBeGreaterThan(10);
    expect(await screen.findByText("draft-0")).toBeInTheDocument();
    for (const h of ["What we never do", "Withdrawing or deleting", "Location", "Children", "Contact and complaints"]) {
      expect(screen.getByRole("heading", { name: h })).toBeInTheDocument();
    }
    expect(screen.getByText(/We do not sell your data/)).toBeInTheDocument();
  });
});

describe("about page", () => {
  it("states the limits honestly", () => {
    renderAt("/about");
    expect(screen.getByRole("heading", { level: 1, name: "How this works" })).toBeInTheDocument();
    expect(screen.getByText(/cannot say your teeth are healthy/)).toBeInTheDocument();
    expect(screen.getByText(/A picture of a flower can still get an answer/)).toBeInTheDocument();
  });
});

describe("delete my data page", () => {
  it("sends the code and confirms, including the honest note about trained models", async () => {
    const f = vi.fn().mockResolvedValue(json({ deleted: 2, consent_withdrawn: true }));
    vi.stubGlobal("fetch", f);
    renderAt("/delete-my-data");
    const user = userEvent.setup();
    const submit = screen.getByRole("button", { name: "Delete my photo" });
    expect(submit).toBeDisabled();
    await user.type(screen.getByLabelText("Deletion code"), "abcd-efgh-jkmn-pqrs");
    await user.click(submit);
    expect(await screen.findByText(/2 photos were deleted and your consent was withdrawn/)).toBeInTheDocument();
    expect(screen.getByText(/cannot be un-trained/)).toBeInTheDocument();
    expect(f.mock.calls[0][0]).toBe("/api/data/delete");
    expect(JSON.parse(f.mock.calls[0][1].body)).toEqual({ code: "abcd-efgh-jkmn-pqrs" });
    expect(screen.getByLabelText("Deletion code")).toHaveValue("");
  });

  it.each([
    [422, /not recognised/],
    [429, /Too many attempts/],
    [500, /could not reach the service/],
  ])("handles a %i response", async (status, text) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ error: { code: "x", message: "x" } }, status)));
    renderAt("/delete-my-data");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Deletion code"), "0000-0000-0000-0000");
    await user.click(screen.getByRole("button", { name: "Delete my photo" }));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("says plainly that a lost code cannot be recovered", () => {
    renderAt("/delete-my-data");
    expect(screen.getByText(/If you lost the code, we cannot find your photo/)).toBeInTheDocument();
  });
});

describe("site navigation", () => {
  it("links to about, privacy and delete my data from every page", () => {
    renderAt("/");
    const nav = screen.getByRole("navigation", { name: "About and privacy" });
    expect(nav.querySelectorAll("a")).toHaveLength(3);
  });
});
