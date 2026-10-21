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
export async function analyze(photo: Blob, redFlag: boolean | null, contribute: boolean, signal?: AbortSignal, consentId?: string | null): Promise<AnalyzeResponse> {
  const form = new FormData();
  form.append("image", photo, "photo.jpg");
  if (redFlag !== null) form.append("red_flag", String(redFlag));
  form.append("contribute", String(contribute));         // only true when the user ticked the separate opt-in
  if (contribute && consentId) form.append("consent_id", consentId);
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

export const fetchPolicyVersion = async (signal?: AbortSignal): Promise<string> =>
  (await postOrGet<{ policy_version: string }>("/api/policy-version", signal)).policy_version;

async function postOrGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { signal });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError("network");
  }
  if (!res.ok) throw new ApiError(kindForStatus(res.status));
  return (await res.json()) as T;
}

/** About 110 m. Applied on the client so a more precise position never leaves the device. */
export const round3 = (n: number) => Math.round(n * 1000) / 1000;

async function postJson<T>(path: string, body: unknown, signal: AbortSignal | undefined, timeoutMs: number, kindFor = kindForStatus): Promise<T> {
  const timeout = AbortSignal.timeout(timeoutMs);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;
  let res: Response;
  try {
    // POST with a JSON body, never a query string, so coordinates and typed places stay out of URLs and access logs
    res = await fetch(`${BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: combined });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new ApiError(timeout.aborted ? "timeout" : "network");
  }
  if (!res.ok) throw new ApiError(kindFor(res.status));
  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError("server");
  }
}

/** Dentists near a point. The server answers with a maps link instead of a list when its directory is unavailable. */
export function fetchClinics(lat: number, lng: number, signal?: AbortSignal, radius_m = 5000, limit = 10): Promise<ClinicsResponse> {
  return postJson("/api/clinics", { lat: round3(lat), lng: round3(lng), radius_m, limit }, signal, 25_000);
}

/** Turns a typed city or pincode into coordinates (already rounded by the server). */
export function geocode(query: string, signal?: AbortSignal): Promise<{ lat: number; lng: number; label: string }> {
  return postJson("/api/geocode", { query }, signal, 20_000, (s) => (s === 422 ? "place_not_found" : kindForStatus(s)));
}

/** Records what the user agreed to: policy version, purposes, time. No name, email or account. Returns the consent id. */
export async function recordConsent(policyVersion: string, contribute: boolean, signal?: AbortSignal): Promise<string> {
  const purposes = contribute ? ["analysis", "model_improvement"] : ["analysis"];
  return (await postJson<{ consent_id: string }>("/api/consent", { policy_version: policyVersion, purposes }, signal, 15_000)).consent_id;
}

/** Deletes the photo behind a deletion code and withdraws its consent. */
export const deleteData = (code: string, signal?: AbortSignal): Promise<{ deleted: number; consent_withdrawn: boolean }> =>
  postJson("/api/data/delete", { code }, signal, 20_000, (s) => (s === 422 ? "code_not_found" : kindForStatus(s)));

// ---- reviewer area (staff only). Cookie based, so requests must carry credentials. ----
export interface ReviewItem {
  id: string; outcome: string; model_version: string; predictions: { label: string; confidence: number }[];
  quality: string[]; reviews: number;
}
export interface Overview {
  contributions: { pending: number; reviewed: number; rejected: number };
  model_version: string;
  monitor: Record<string, { enough_data: boolean; flags: { kind: string; detail: string }[]; recent: { total: number }; reference: { total: number } }>;
  trained_on_since_deleted: { version: string; status: string; deleted_photos_in_training: number }[];
}

async function reviewerCall<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/reviewer${path}`, { credentials: "include", ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  } catch {
    throw new ApiError("network");
  }
  if (res.status === 401) throw new ApiError("not_signed_in");
  if (res.status === 503) throw new ApiError("reviewer_disabled");
  if (res.status === 429) throw new ApiError("rate_limited");
  if (!res.ok) throw new ApiError(res.status === 422 ? "bad_image" : "server");
  return (await res.json()) as T;
}

export const reviewer = {
  login: (name: string, password: string) => reviewerCall<{ name: string }>("/login", { method: "POST", body: JSON.stringify({ name, password }) }),
  logout: () => reviewerCall<{ ok: boolean }>("/logout", { method: "POST" }),
  me: () => reviewerCall<{ name: string; labels: string[]; reviewers_required: number }>("/me"),
  queue: () => reviewerCall<{ remaining: number; items: ReviewItem[] }>("/queue"),
  review: (contribution_id: string, label: string, note: string) =>
    reviewerCall<{ status: string; final_label: string | null }>("/review", { method: "POST", body: JSON.stringify({ contribution_id, label, note }) }),
  overview: () => reviewerCall<Overview>("/overview"),
  photoUrl: (id: string) => `${BASE}/api/reviewer/photo/${id}`,
};

export function formatDistance(m: number): string {
  return m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`;
}
