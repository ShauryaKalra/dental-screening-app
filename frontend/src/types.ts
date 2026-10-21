export interface Advice {
  summary: string;
  tips: string[];
  look_alike?: string | null;      // set for findings that are easy to mix up with another one
  sections: { about: string; at_home: string[]; avoid: string[]; see_dentist: string };
}

export interface Clinic {
  name: string; address: string; lat: number; lng: number; distance_m: number;
  phone: string | null; website: string | null; directions_url: string;
  open_now: boolean | null; rating: number | null; rating_count: number | null;
}

export interface ClinicsResponse {
  provider: "google" | "overpass" | "maps_link";
  attribution: string;                       // shown to the user: where the list came from
  origin: { lat: number; lng: number };
  requested_radius_m: number;
  radius_m: number;                          // larger than requested when the search was widened
  clinics: Clinic[];
  maps_url: string;
  hospital_url: string;
  message: "none_found" | "provider_down" | "link_only" | null;
}

export type Urgency = "routine" | "soon" | "urgent";
export type Status = "ok" | "inconclusive" | "poor_quality";

export interface AnalyzeResponse {
  request_id: string;
  model_version: string;
  status: Status;
  quality: { ok: boolean; issues: { code: string; message: string }[] };
  predictions: { label: string; confidence: number }[];
  top: { label: string; display_name: string; confidence: number } | null;
  urgency: Urgency | null;
  advice: Advice | null;
  heatmap: { mime: string; data_base64: string } | null;
  message: string | null;
  disclaimer: string;
  see_a_dentist: string;
  advice_reviewed?: boolean;          // true only while the advice text is exactly what a dentist approved
  red_flag: boolean;
  deletion_code: string | null;       // set only when the user opted in to keeping their photo
}

export type ProblemKind = "network" | "timeout" | "server" | "rate_limited" | "bad_image" | "too_large" | "unsupported" | "unreadable" | "place_not_found" | "code_not_found" | "not_signed_in" | "reviewer_disabled";
