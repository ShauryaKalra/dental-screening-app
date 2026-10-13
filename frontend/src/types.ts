export interface Advice {
  summary: string;
  tips: string[];
  sections: { about: string; at_home: string[]; avoid: string[]; see_dentist: string };
}

export interface Clinic {
  name: string; address: string; lat: number; lng: number; distance_m: number;
  phone: string | null; website: string | null; directions_url: string;
}

export interface ClinicsResponse {
  source: "openstreetmap" | "fallback";
  origin: { lat: number; lng: number };
  radius_m: number;
  clinics: Clinic[];
  maps_url: string;
  message: string | null;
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
  red_flag: boolean;
}

export type ProblemKind = "network" | "timeout" | "server" | "rate_limited" | "bad_image" | "too_large" | "unsupported" | "unreadable";
