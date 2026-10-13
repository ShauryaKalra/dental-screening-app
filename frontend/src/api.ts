import type { AnalyzeResponse, ClinicsResponse, ProblemKind } from "./types";

const BASE = (import.meta.env.VITE_API_BASE ?? "") as string;
export const TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  constructor(public kind: ProblemKind) {
    super(kind);
  }
}

export function kindForStatus(status: number): ProblemKind {
  if (status === 413) return "too_large";
  if (status === 415) return "unsupported";
  if (status === 422) return "unreadable";
  if (status === 429) return "rate_limited";
  if (status >= 400 && status < 500) return "bad_image";
  return "server";
}

/** Sends the photo for analysis. `signal` lets the caller cancel; a 30 s timeout is applied on top. */
export async function analyze(photo: Blob, redFlag: boolean | null, signal?: AbortSignal): Promise<AnalyzeResponse> {
  const form = new FormData();
  form.append("image", photo, "photo.jpg");
  if (redFlag !== null) form.append("red_flag", String(redFlag));
  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/analyze`, { method: "POST", body: form, signal: combined });
  } catch (e) {
    if (signal?.aborted) throw e;                                  // user cancelled: let the caller handle it
    throw new ApiError(timeout.aborted ? "timeout" : "network");
  }
  if (!res.ok) throw new ApiError(kindForStatus(res.status));
  try {
    return (await res.json()) as AnalyzeResponse;
  } catch {
    throw new ApiError("server");
  }
}

/** Looks up dental clinics near a point. Never throws for a directory outage: the server answers with a Google Maps link instead. */
export async function fetchClinics(lat: number, lng: number, signal?: AbortSignal): Promise<ClinicsResponse> {
  const timeout = AbortSignal.timeout(20_000);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/nearby-clinics?lat=${lat}&lng=${lng}`, { signal: combined });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(timeout.aborted ? "timeout" : "network");
  }
  if (!res.ok) throw new ApiError(kindForStatus(res.status));
  return (await res.json()) as ClinicsResponse;
}

export function formatDistance(m: number): string {
  return m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`;
}
