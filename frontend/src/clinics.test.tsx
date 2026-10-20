// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ClinicFinder from "./components/ClinicFinder";
import "./i18n";
import type { ClinicsResponse, Urgency } from "./types";

const clinic = (over = {}) => ({
  name: "Smile House", address: "12 Lane, Delhi", lat: 28.615, lng: 77.21, distance_m: 180, phone: "011 2345 6789",
  website: "https://smile.example", directions_url: "https://www.google.com/maps/dir/?api=1&destination=28.6,77.2",
  open_now: true, rating: 4.4, rating_count: 210, ...over,
});
const RESP = (over: Partial<ClinicsResponse> = {}): ClinicsResponse => ({
  provider: "google", attribution: "Google", origin: { lat: 28.614, lng: 77.209 }, requested_radius_m: 5000, radius_m: 5000,
  clinics: [clinic()], maps_url: "https://maps.example/dentists", hospital_url: "https://maps.example/hospital", message: null, ...over,
});

function mockNetwork(opts: { clinics?: ClinicsResponse; geocode?: Response } = {}) {
  const f = vi.fn().mockImplementation(async (url: string) =>
    url === "/api/geocode"
      ? (opts.geocode ?? new Response(JSON.stringify({ lat: 18.52, lng: 73.857, label: "Pune" }), { status: 200 }))
      : new Response(JSON.stringify(opts.clinics ?? RESP()), { status: 200 }));
  vi.stubGlobal("fetch", f);
  return f;
}
function mockGeolocation(result: "ok" | "denied") {
  const get = vi.fn().mockImplementation((ok: PositionCallback, err: PositionErrorCallback) => {
    if (result === "ok") ok({ coords: { latitude: 28.613912345, longitude: 77.209087654 } } as GeolocationPosition);
    else err({ code: 1, PERMISSION_DENIED: 1, TIMEOUT: 3, POSITION_UNAVAILABLE: 2, message: "" } as GeolocationPositionError);
  });
  vi.stubGlobal("navigator", { ...navigator, geolocation: { getCurrentPosition: get } });
  return get;
}
const setup = (urgency: Urgency = "routine") => render(<ClinicFinder urgency={urgency} />);
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("ClinicFinder", () => {
  it("explains why before asking, and does not touch geolocation until the button is pressed", async () => {
    const get = mockGeolocation("ok");
    mockNetwork();
    setup();
    expect(screen.getByText(/we need a rough location/)).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(get).toHaveBeenCalledOnce();
  });

  it("sends rounded coordinates in the body and lists the clinic with its details", async () => {
    mockGeolocation("ok");
    const f = mockNetwork();
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(await screen.findByText("Smile House")).toBeInTheDocument();
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/clinics");
    expect(JSON.parse(init.body)).toMatchObject({ lat: 28.614, lng: 77.209 });
    expect(screen.getByText("180 m")).toBeInTheDocument();
    expect(screen.getByText("Open now")).toBeInTheDocument();
    expect(screen.getByText("Google rating 4.4 (210 reviews)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Directions" })).toHaveAttribute("href", expect.stringContaining("google.com/maps/dir"));
    expect(screen.getByRole("link", { name: "Call" })).toHaveAttribute("href", "tel:01123456789");
    expect(screen.getByRole("link", { name: "Website" })).toHaveAttribute("href", "https://smile.example");
    expect(screen.getByText(/Results come from Google\. We do not recommend or vouch for any clinic/)).toBeInTheDocument();
  });

  it("does not label other providers' data as a Google rating", async () => {
    mockGeolocation("ok");
    mockNetwork({ clinics: RESP({ provider: "overpass", attribution: "OpenStreetMap", clinics: [clinic({ rating: null, rating_count: null, open_now: null })] }) });
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    await screen.findByText("Smile House");
    expect(screen.queryByText(/Google rating/)).toBeNull();
    expect(screen.queryByText(/Open now|Closed now/)).toBeNull();
    expect(screen.getByText(/Results come from OpenStreetMap/)).toBeInTheDocument();
  });

  it("location denied: shows why and still offers the typed place", async () => {
    mockGeolocation("denied");
    mockNetwork();
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(await screen.findByText(/Location access was blocked/)).toBeInTheDocument();
    expect(screen.getByLabelText("Or type a city or pincode")).toBeInTheDocument();
  });

  it("typed city or pincode: geocodes first, then searches with the returned coordinates", async () => {
    const f = mockNetwork();
    setup();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Or type a city or pincode"), "Pune");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("Smile House")).toBeInTheDocument();
    expect(f.mock.calls.map((c) => c[0])).toEqual(["/api/geocode", "/api/clinics"]);
    expect(JSON.parse(f.mock.calls[0][1].body)).toEqual({ query: "Pune" });
    expect(JSON.parse(f.mock.calls[1][1].body)).toMatchObject({ lat: 18.52, lng: 73.857 });
  });

  it("unknown place shows a helpful message", async () => {
    mockNetwork({ geocode: new Response("{}", { status: 422 }) });
    setup();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Or type a city or pincode"), "zzzz");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText(/could not find that place/)).toBeInTheDocument();
  });

  it("the search button stays disabled until something is typed", () => {
    mockNetwork();
    setup();
    expect(screen.getByRole("button", { name: "Search" })).toBeDisabled();
  });

  it.each([
    ["none_found", /No dentists were found within 5 km/],
    ["provider_down", /not reachable right now/],
    ["link_only", /cannot list dentists here/],
  ] as const)("shows the %s state with a maps link", async (message, text) => {
    mockGeolocation("ok");
    mockNetwork({ clinics: RESP({ clinics: [], message, provider: "maps_link", attribution: "Google Maps" }) });
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Search on Google Maps" })).toHaveAttribute("href", "https://maps.example/dentists");
  });

  it("tells the user when the search was widened", async () => {
    mockGeolocation("ok");
    mockNetwork({ clinics: RESP({ radius_m: 10000 }) });
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(await screen.findByText(/widened the search to 10 km/)).toBeInTheDocument();
  });

  it("offers the nearest hospital only for urgent results, even before searching", () => {
    mockNetwork();
    const { unmount } = setup("urgent");
    expect(screen.getByRole("link", { name: "Nearest hospital" })).toHaveAttribute("href", expect.stringContaining("emergency+hospital"));
    unmount();
    setup("soon");
    expect(screen.queryByRole("link", { name: "Nearest hospital" })).toBeNull();
  });

  it("server failure falls back to a calm message and the maps link", async () => {
    mockGeolocation("ok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 500 })));
    setup();
    await userEvent.setup().click(screen.getByRole("button", { name: "Use my location" }));
    expect(await screen.findByText(/could not load dentists right now/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Search on Google Maps" })).toBeInTheDocument();
  });
});
