import { lazy, Suspense, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fetchClinics, formatDistance } from "../api";
import type { ClinicsResponse } from "../types";
import { Button, Card } from "./ui";

const ClinicMap = lazy(() => import("./ClinicMap"));
type Phase = "idle" | "locating" | "loading" | "done" | "denied" | "unavailable" | "timeout" | "unsupported" | "error";
const FALLBACK_SEARCH = "https://www.google.com/maps/search/dentist+near+me";

export default function ClinicFinder() {
  const { t } = useTranslation();
  const [phase, setPhase] = useState<Phase>("idle");
  const [data, setData] = useState<ClinicsResponse | null>(null);
  const abort = useRef<AbortController | null>(null);

  function start() {
    if (!("geolocation" in navigator)) return setPhase("unsupported");
    setPhase("locating");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        abort.current?.abort();
        const ctl = (abort.current = new AbortController());
        setPhase("loading");
        try {
          setData(await fetchClinics(pos.coords.latitude, pos.coords.longitude, ctl.signal));
          setPhase("done");
        } catch {
          if (!ctl.signal.aborted) setPhase("error");
        }
      },
      (err) => setPhase(err.code === err.PERMISSION_DENIED ? "denied" : err.code === err.TIMEOUT ? "timeout" : "unavailable"),
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 60_000 },
    );
  }

  const failed = ["denied", "unavailable", "timeout", "unsupported", "error"].includes(phase);
  const busy = phase === "locating" || phase === "loading";
  return (
    <Card className="space-y-4">
      <h2 className="text-lg font-bold">{t("clinics.title")}</h2>
      {phase === "idle" && <p>{t("clinics.intro")}</p>}
      <div role="status" aria-live="polite">
        {busy && <p className="font-semibold">{t(phase === "locating" ? "clinics.locating" : "clinics.loading")}</p>}
        {failed && <p className="font-semibold text-amber-900">{t(`clinics.${phase}`)}</p>}
      </div>
      {busy && <div aria-hidden className="space-y-2 motion-safe:animate-pulse"><div className="h-16 rounded-xl bg-slate-200" /><div className="h-16 rounded-xl bg-slate-200" /></div>}

      {phase === "done" && data && (
        <>
          {data.message && <p className="font-semibold text-amber-900">{data.message}</p>}
          {data.clinics.length > 0 && (
            <>
              <Suspense fallback={<div className="h-72 rounded-xl bg-slate-200 motion-safe:animate-pulse" />}>
                <ClinicMap origin={data.origin} clinics={data.clinics} label={t("clinics.mapLabel")} youLabel={t("clinics.you")} />
              </Suspense>
              <ul aria-label={t("clinics.list")} className="space-y-3">
                {data.clinics.map((c) => (
                  <li key={`${c.lat},${c.lng},${c.name}`} className="rounded-xl border border-slate-200 p-3">
                    <div className="flex items-baseline justify-between gap-3">
                      <p className="font-bold">{c.name}</p>
                      <p className="shrink-0 text-sm font-semibold">{formatDistance(c.distance_m)}</p>
                    </div>
                    {c.address && <p className="text-sm text-slate-700">{c.address}</p>}
                    <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm font-semibold">
                      <a className="text-calm-800 underline" href={c.directions_url} target="_blank" rel="noopener noreferrer">{t("clinics.directions")}</a>
                      {c.phone && <a className="text-calm-800 underline" href={`tel:${c.phone.replace(/[^+\d]/g, "")}`}>{t("clinics.call")}</a>}
                      {c.website && /^https?:\/\//.test(c.website) && <a className="text-calm-800 underline" href={c.website} target="_blank" rel="noopener noreferrer">{t("clinics.website")}</a>}
                    </p>
                  </li>
                ))}
              </ul>
              <p className="text-sm text-slate-700">{t("clinics.mapNote")}</p>
            </>
          )}
        </>
      )}

      <div className="flex flex-col gap-3 sm:flex-row">
        {phase !== "done" && <Button onClick={start} disabled={busy}>{failed ? t("clinics.retry") : t("clinics.find")}</Button>}
        <a
          href={phase === "done" && data ? data.maps_url : FALLBACK_SEARCH}
          target="_blank" rel="noopener noreferrer"
          className="inline-flex min-h-12 items-center justify-center rounded-xl border border-calm-600 bg-white px-5 py-3 font-semibold text-calm-800 hover:bg-calm-50"
        >{t("clinics.searchMaps")}</a>
      </div>
    </Card>
  );
}
