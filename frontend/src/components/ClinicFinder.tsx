import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fetchClinics, formatDistance, geocode } from "../api";
import type { ClinicsResponse, Urgency } from "../types";
import { Button } from "./ui";

type Phase = "idle" | "locating" | "loading" | "done" | "denied" | "unavailable" | "timeout" | "unsupported" | "error" | "notfound";
const FAILED: Phase[] = ["denied", "unavailable", "timeout", "unsupported", "error", "notfound"];
const FALLBACK_SEARCH = "https://www.google.com/maps/search/dentist+near+me";
const FALLBACK_HOSPITAL = "https://www.google.com/maps/search/emergency+hospital+near+me";

const linkCls = "font-semibold text-accent underline underline-offset-4";

export default function ClinicFinder({ urgency }: { urgency: Urgency }) {
  const { t } = useTranslation();
  const [phase, setPhase] = useState<Phase>("idle");
  const [data, setData] = useState<ClinicsResponse | null>(null);
  const [place, setPlace] = useState("");
  const abort = useRef<AbortController | null>(null);

  async function lookup(lat: number, lng: number) {
    abort.current?.abort();
    const ctl = (abort.current = new AbortController());
    setPhase("loading");
    try {
      setData(await fetchClinics(lat, lng, ctl.signal));
      setPhase("done");
    } catch {
      if (!ctl.signal.aborted) setPhase("error");
    }
  }

  function useMyLocation() {
    if (!("geolocation" in navigator)) return setPhase("unsupported");
    setPhase("locating");
    navigator.geolocation.getCurrentPosition(
      (pos) => void lookup(pos.coords.latitude, pos.coords.longitude),
      (err) => setPhase(err.code === err.PERMISSION_DENIED ? "denied" : err.code === err.TIMEOUT ? "timeout" : "unavailable"),
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 60_000 },
    );
  }

  async function searchPlace(e: React.FormEvent) {
    e.preventDefault();
    const q = place.trim();
    if (q.length < 2) return;
    abort.current?.abort();
    const ctl = (abort.current = new AbortController());
    setPhase("loading");
    try {
      const hit = await geocode(q, ctl.signal);
      await lookup(hit.lat, hit.lng);
    } catch (err) {
      if (ctl.signal.aborted) return;
      setPhase((err as { kind?: string }).kind === "place_not_found" ? "notfound" : "error");
    }
  }

  const failed = FAILED.includes(phase);
  const busy = phase === "locating" || phase === "loading";
  const showForm = phase === "idle" || failed;
  const mapsUrl = data?.maps_url ?? FALLBACK_SEARCH;
  const hospitalUrl = data?.hospital_url ?? FALLBACK_HOSPITAL;

  return (
    <div className="space-y-5">
      {showForm && (
        <>
          <p>{t(urgency === "routine" ? "clinics.intro" : "clinics.introSoon")}</p>
          <p className="text-sm text-muted">{t("clinics.whyLocation")}</p>
          <Button onClick={useMyLocation} disabled={busy} className="w-full sm:w-auto">{t("clinics.useLocation")}</Button>
          <form onSubmit={searchPlace} className="space-y-2 border-t border-line pt-4">
            <label htmlFor="place" className="font-semibold">{t("clinics.placeLabel")}</label>
            <div className="flex flex-col gap-3 sm:flex-row">
              <input
                id="place" type="text" value={place} onChange={(e) => setPlace(e.target.value)} maxLength={100}
                autoComplete="off" placeholder={t("clinics.placeHint")}
                className="min-h-12 w-full rounded border border-edge bg-panel px-3 text-fg sm:flex-1"
              />
              <Button type="submit" variant="secondary" disabled={busy || place.trim().length < 2}>{t("clinics.placeSearch")}</Button>
            </div>
            <p className="text-sm text-muted">{t("clinics.placeNote")}</p>
          </form>
        </>
      )}

      <div role="status" aria-live="polite">
        {busy && <p className="font-semibold">{t(phase === "locating" ? "clinics.locating" : "clinics.loading")}</p>}
        {failed && <p className="font-semibold text-alert">{t(`clinics.${phase}`)}</p>}
      </div>
      {busy && <div aria-hidden className="space-y-2 motion-safe:animate-pulse"><div className="h-16 bg-line" /><div className="h-16 bg-line" /></div>}

      {phase === "done" && data && (
        <>
          {data.message && <p className="font-semibold">{t(`clinics.msg.${data.message}`, { km: data.radius_m / 1000 })}</p>}
          {data.radius_m > data.requested_radius_m && data.clinics.length > 0 && (
            <p className="text-sm text-muted">{t("clinics.widened", { km: data.radius_m / 1000 })}</p>
          )}
          {data.clinics.length > 0 && (
            <ul aria-label={t("clinics.list")} className="divide-y divide-line border-y border-line">
              {data.clinics.map((c) => (
                <li key={`${c.lat},${c.lng},${c.name}`} className="space-y-1 py-4">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="font-display text-xl">{c.name}</p>
                    <p className="shrink-0 font-mono text-sm">{formatDistance(c.distance_m)}</p>
                  </div>
                  {c.address && <p className="text-sm text-muted">{c.address}</p>}
                  <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    {c.open_now !== null && <span className="font-semibold">{t(c.open_now ? "clinics.openNow" : "clinics.closedNow")}</span>}
                    {c.rating !== null && data.provider === "google" && (
                      <span>{t("clinics.rating", { rating: c.rating.toFixed(1), count: c.rating_count ?? 0 })}</span>
                    )}
                  </p>
                  <p className="flex flex-wrap gap-x-5 gap-y-1 pt-1 text-sm">
                    <a className={linkCls} href={c.directions_url} target="_blank" rel="noopener noreferrer">{t("clinics.directions")}</a>
                    {c.phone && <a className={linkCls} href={`tel:${c.phone.replace(/[^+\d]/g, "")}`}>{t("clinics.call")}</a>}
                    {c.website && /^https?:\/\//.test(c.website) && <a className={linkCls} href={c.website} target="_blank" rel="noopener noreferrer">{t("clinics.website")}</a>}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <p className="text-sm text-muted">{t("clinics.source", { provider: data.attribution })}</p>
        </>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
        {urgency === "urgent" && (
          <a href={hospitalUrl} target="_blank" rel="noopener noreferrer"
            className="inline-flex min-h-12 items-center justify-center rounded border border-alert bg-alert px-6 py-3 font-semibold text-on-accent">
            {t("clinics.hospital")}
          </a>
        )}
        <a href={mapsUrl} target="_blank" rel="noopener noreferrer"
          className="inline-flex min-h-12 items-center justify-center rounded border border-edge px-6 py-3 font-semibold hover:border-accent hover:text-accent">
          {t("clinics.searchMaps")}
        </a>
        {phase === "done" && <Button variant="ghost" onClick={() => { setPhase("idle"); setData(null); }}>{t("clinics.searchAgain")}</Button>}
      </div>
    </div>
  );
}
