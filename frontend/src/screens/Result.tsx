import { useState } from "react";
import { useTranslation } from "react-i18next";
import ClinicFinder from "../components/ClinicFinder";
import { UrgencyBadge } from "../components/UrgencyBadge";
import { Button, Card, Screen, UrgentBanner, useFocusHeading } from "../components/ui";
import type { AnalyzeResponse } from "../types";

function Section({ title, open, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details open={open} className="group px-4 py-3">
      <summary className="flex min-h-8 cursor-pointer list-none items-center justify-between font-semibold">
        {title}<span aria-hidden className="text-calm-700 motion-safe:transition-transform group-open:rotate-180">⌄</span>
      </summary>
      <div className="mt-2 space-y-2">{children}</div>
    </details>
  );
}

const List = ({ items }: { items: string[] }) => <ul className="list-disc space-y-1 pl-5">{items.map((x) => <li key={x}>{x}</li>)}</ul>;

export default function Result({ res, photoUrl, redFlag, onStartOver }: {
  res: AnalyzeResponse; photoUrl: string; redFlag: boolean; onStartOver: () => void;
}) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [showMap, setShowMap] = useState(false);
  const [strength, setStrength] = useState(70);
  const top = res.top!, advice = res.advice!, sec = advice.sections;

  // Health text comes from the API (the reviewed advice file). A locale may override it by defining content.* keys;
  // English does not, so API text is shown as-is.
  const content = (key: string, fallback: string) => t(`content.classes.${top.label}.${key}`, { defaultValue: fallback });
  const tipsOverride = t(`content.classes.${top.label}.sections.at_home`, { returnObjects: true, defaultValue: sec.at_home });
  const tips = Array.isArray(tipsOverride) ? (tipsOverride as string[]) : sec.at_home;
  const pct = Math.round(top.confidence * 100);
  const others = res.predictions.filter((p) => p.label !== top.label);

  return (
    <Screen title={t("result.title")} headingRef={ref}>
      {(redFlag || res.red_flag) && <UrgentBanner title={t("redflag.urgentTitle")} body={t("result.urgentBanner")} />}

      <figure className="space-y-3">
        <div className="relative overflow-hidden rounded-2xl bg-slate-200">
          <img src={photoUrl} alt={t("result.photoAlt")} className="block w-full" />
          {showMap && res.heatmap && (
            <img
              src={`data:${res.heatmap.mime};base64,${res.heatmap.data_base64}`}
              alt=""
              aria-hidden
              className="pointer-events-none absolute inset-0 h-full w-full"
              style={{ opacity: strength / 100, objectFit: "fill" }}
            />
          )}
        </div>
        <figcaption className="space-y-3 text-sm">
          <div className="flex items-center justify-between gap-3">
            <span id="heat-label" className="font-semibold">{t("result.heatmapLabel")}</span>
            <button
              type="button" role="switch" aria-checked={showMap} aria-labelledby="heat-label"
              onClick={() => setShowMap((v) => !v)}
              className={`relative h-8 w-14 shrink-0 rounded-full border-2 border-calm-700 ${showMap ? "bg-calm-600" : "bg-white"}`}
            >
              <span className={`absolute top-0.5 h-6 w-6 rounded-full border border-calm-700 bg-white motion-safe:transition-all ${showMap ? "left-7" : "left-0.5"}`} />
              <span className="sr-only">{t("result.heatmapOn")}</span>
            </button>
          </div>
          {showMap && (
            <label className="flex items-center gap-3">
              <span className="shrink-0">{t("result.heatmapStrength")}</span>
              <input type="range" min={10} max={100} value={strength} onChange={(e) => setStrength(Number(e.target.value))} className="w-full accent-calm-600" />
            </label>
          )}
          <p className="text-slate-700">{t("result.heatmapNote")}</p>
        </figcaption>
      </figure>

      <Card className="space-y-4">
        <h2 className="text-xl font-bold">{content("display_name", top.display_name)}</h2>
        <div>
          <div className="flex items-baseline justify-between"><span className="font-semibold">{t("result.confidence")}</span><span className="font-bold">{pct}%</span></div>
          <div role="meter" aria-label={t("result.confidence")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} className="mt-1 h-3 overflow-hidden rounded-full bg-slate-200">
            <div className="h-full bg-calm-700" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-1 text-sm text-slate-700">{t("result.confidenceNote")}</p>
        </div>
        <UrgencyBadge urgency={res.urgency!} />
      </Card>

      <details className="rounded-2xl border border-slate-200 bg-white p-4">
        <summary className="cursor-pointer font-semibold">{t("result.others")}</summary>
        <ul className="mt-3 space-y-2">
          {others.map((p) => (
            <li key={p.label} className="flex justify-between gap-3">
              <span>{t(`labels.${p.label}`, { defaultValue: p.label })}</span>
              <span className="font-semibold">{Math.round(p.confidence * 100)}%</span>
            </li>
          ))}
        </ul>
      </details>

      <Card className="space-y-3">
        <h2 className="text-lg font-bold">{t("result.adviceTitle")}</h2>
        <p>{res.red_flag ? advice.summary : content("summary", advice.summary)}</p>
        <div className="divide-y divide-slate-200 rounded-xl border border-slate-200">
          <Section title={t("result.about")} open><p>{content("sections.about", sec.about)}</p></Section>
          <Section title={t("result.atHome")} open><List items={tips} /></Section>
          <Section title={t("result.avoid")}><List items={sec.avoid} /></Section>
          <Section title={t("result.seeDentist")}><p>{content("sections.see_dentist", sec.see_dentist)}</p></Section>
        </div>
      </Card>

      <ClinicFinder />

      <div className="space-y-2 rounded-xl bg-calm-100 p-4 text-sm text-calm-800">
        <p>{t("content.disclaimer", { defaultValue: res.disclaimer })}</p>
        <p className="font-semibold">{t("content.see_a_dentist", { defaultValue: res.see_a_dentist })}</p>
      </div>
      <Button variant="secondary" onClick={onStartOver} className="w-full">{t("common.startOver")}</Button>
    </Screen>
  );
}
