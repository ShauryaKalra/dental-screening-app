import { afterEach, describe, expect, it, vi } from "vitest";
import { analyze, ApiError, fetchClinics, formatDistance, geocode, kindForStatus } from "./api";
import { targetSize } from "./image";

afterEach(() => vi.unstubAllGlobals());

describe("targetSize", () => {
  it("scales the longest side to 1280 and keeps the aspect ratio", () => {
    expect(targetSize(4000, 3000)).toEqual({ width: 1280, height: 960 });
    expect(targetSize(3000, 4000)).toEqual({ width: 960, height: 1280 });
  });
  it("never upscales", () => {
    expect(targetSize(800, 600)).toEqual({ width: 800, height: 600 });
  });
});

describe("kindForStatus", () => {
  it.each([[413, "too_large"], [415, "unsupported"], [422, "unreadable"], [429, "rate_limited"], [400, "bad_image"], [500, "server"], [503, "server"]])(
    "%i -> %s", (status, kind) => expect(kindForStatus(status)).toBe(kind));
});

describe("analyze", () => {
  const blob = new Blob(["x"], { type: "image/jpeg" });
  it("maps a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(analyze(blob, null, false)).rejects.toMatchObject({ kind: "network" });
  });
  it("maps an HTTP error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 429 })));
    await expect(analyze(blob, null, false)).rejects.toBeInstanceOf(ApiError);
    await expect(analyze(blob, null, false)).rejects.toMatchObject({ kind: "rate_limited" });
  });
  it("sends red_flag only when it was answered", async () => {
    const f = vi.fn().mockImplementation(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", f);
    await analyze(blob, true, false);
    expect((f.mock.calls[0][1].body as FormData).get("red_flag")).toBe("true");
    await analyze(blob, null, false);
    expect((f.mock.calls[1][1].body as FormData).has("red_flag")).toBe(false);
  });
});

describe("clinics", () => {
  const okResponse = async () => new Response('{"clinics":[]}', { status: 200 });
  it.each([[120, "120 m"], [849, "850 m"], [1000, "1.0 km"], [2149, "2.1 km"]])("formatDistance(%i) = %s", (m, out) => expect(formatDistance(m)).toBe(out));
  it("posts rounded coordinates in a JSON body, not in the URL", async () => {
    const f = vi.fn().mockImplementation(okResponse);
    vi.stubGlobal("fetch", f);
    await fetchClinics(28.613912345, 77.209087654);
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/clinics");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ lat: 28.614, lng: 77.209, radius_m: 5000, limit: 10 });
    expect(String(url)).not.toMatch(/28|77/);
  });
  it("maps a failed lookup", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(fetchClinics(1, 2)).rejects.toMatchObject({ kind: "network" });
  });
  it("geocode posts the typed place and maps 422 to place_not_found", async () => {
    const f = vi.fn().mockImplementation(async () => new Response("{}", { status: 422 }));
    vi.stubGlobal("fetch", f);
    await expect(geocode("zzzz")).rejects.toMatchObject({ kind: "place_not_found" });
    expect(JSON.parse(f.mock.calls[0][1].body)).toEqual({ query: "zzzz" });
    expect(f.mock.calls[0][0]).toBe("/api/geocode");
  });
});

describe("analyze contribute flag", () => {
  it("always sends contribute, false unless the user opted in", async () => {
    const f = vi.fn().mockImplementation(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", f);
    const blob = new Blob(["x"], { type: "image/jpeg" });
    await analyze(blob, null, false);
    await analyze(blob, null, true);
    expect((f.mock.calls[0][1].body as FormData).get("contribute")).toBe("false");
    expect((f.mock.calls[1][1].body as FormData).get("contribute")).toBe("true");
  });
});
