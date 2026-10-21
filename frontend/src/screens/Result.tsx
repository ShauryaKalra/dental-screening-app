import { useState } from "react";
import { useTranslation } from "react-i18next";
import ClinicFinder from "../components/ClinicFinder";
import DeletionCode from "../components/DeletionCode";
import { UrgencyBadge } from "../components/UrgencyBadge";
import { Button, SectionHead, UrgentBanner, useFocusHeading } from "../components/ui";
import type { AnalyzeResponse } from "../types";

const List = ({ items }: { items: string[] }) => <ul className="list-disc space-y-1.5 pl-5 marker:text-muted">{items.map((x) => <li key={x}>{x}</li>)}</ul>;

function Fold({ title, open, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details open={open} className="group border-t border-rule py-3 first:border-t-0">
      <summary className="flex min-h-8 cursor-pointer list-none items-center justify-between font-semibold">
        {title}<span aria-hidden className="text-muted motion-safe:transition-transform group-open:rotate-180">⌄</span>
      </summary>
      <div className="mt-2 space-y-2">{children}</div>
    </details>
  );
}

export default function Result({ res, photoUrl, redFlag, onStartOver }: {
  res: AnalyzeResponse; photoUrl: string; redFlag: boolean; onStartOver: () => void;
}) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [showMap, setShowMap] = useState(false);
  const [strength, setStrength] = useState(70);
  const top = res.top!, advice = res.advice!, sec = advice.sections;

  // Health text comes from the API (the advice file, DRAFT until a dentist reviews it). A locale may override it by
  // defining content.* keys; English does not, so API text is shown as-is.
  const content = (key: string, fallback: string) => t(`content.classes.${top.label}.${key}`, { defaultValue: fallback });
  const tipsOverride = t(`content.classes.${top.label}.sections.at_home`, { returnObjects: true, defaultValue: sec.at_home });
  const tips = Array.isArray(tipsOverride) ? (tipsOverride as string[]) : sec.at_home;
  const pct = Math.round(top.confidence * 100);
  const others = res.predictions.filter((p) => p.label !== top.label);

  // For "soon" and "urgent" the dentist finder comes straight after the finding, as its own boxed section.
  const prominent = res.urgency !== "routine";
  const num = prominent ? { clinics: "02", advice: "03" } : { advice: "02", clinics: "03" };

  const adviceSection = (
  <section aria-labelledby="s2" className="space-y-4">
    <SectionHead n={num.advice} title={t("result.adviceTitle")} id="s2" />
    <p>{res.red_flag ? advice.summary : content("summary", advice.summary)}</p>
    {advice.look_alike && !res.red_flag && (
      <p className="border-l-2 border-ink pl-4"><span className="label">{t("result.lookAlikeTitle")}</span><br />{advice.look_alike}</p>
    )}
    <div className="border-y border-rule">
      <Fold title={t("result.about")} open><p>{content("sections.about", sec.about)}</p></Fold>
      <Fold title={t("result.atHome")} open><List items={tips} /></Fold>
      <Fold title={t("result.avoid")}><List items={sec.avoid} /></Fold>
      <Fold title={t("result.seeDentist")}><p>{content("sections.see_dentist", sec.see_dentist)}</p></Fold>
    </div>
    <p className="label">{t(res.advice_reviewed ? "result.reviewedNote" : "result.draftNote")}</p>
  </section>
  );

  const clinicSection = (
  <section aria-labelledby="s3" className={`space-y-4 ${prominent ? `border-2 p-5 ${res.urgency === "urgent" ? "border-persimmon" : "border-ink"} bg-enamel` : ""}`}>
    <SectionHead n={num.clinics} title={t("clinics.title")} id="s3" />
    <ClinicFinder urgency={res.urgency!} />
  </section>
  );

  return (
    <div className="space-y-8">
      <div>
        <p className="label">{t("result.kicker")}</p>
        <h1 ref={ref} tabIndex={-1} className="mt-2 max-w-[18ch] text-[2.1rem] leading-[1.05] sm:text-5xl">{t("result.title")}</h1>
      </div>
      {(redFlag || res.red_flag) && <UrgentBanner title={t("redflag.urgentTitle")} body={t("result.urgentBanner")} />}

      <div className="space-y-10 lg:grid lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:gap-12 lg:space-y-0">
        {/* the plate */}
        <figure className="space-y-3 lg:sticky lg:top-6 lg:self-start">
          <div className="relative border border-ink bg-enamel p-2">
            <div className="relative">
              <img src={photoUrl} alt={t("result.photoAlt")} className="block w-full" />
              {res.heatmap && (
                <img
                  src={`data:${res.heatmap.mime};base64,${res.heatmap.data_base64}`}
                  alt="" aria-hidden data-testid="heatmap"
                  className="pointer-events-none absolute inset-0 h-full w-full motion-safe:transition-opacity motion-safe:duration-500"
                  style={{ opacity: showMap ? strength / 100 : 0, objectFit: "fill" }}
                />
              )}
            </div>
          </div>
          <figcaption className="space-y-3 text-sm">
            <p><span className="label mr-2">{t("result.fig")}</span>{t("result.heatmapLabel")}. {t("result.heatmapNote")}</p>
            <div className="flex items-center justify-between gap-3 border-t border-rule pt-3">
              <span id="heat-label" className="font-semibold">{t("result.heatmapOn")}</span>
              <button
                type="button" role="switch" aria-checked={showMap} aria-labelledby="heat-label"
                onClick={() => setShowMap((v) => !v)}
                className={`relative h-8 w-14 shrink-0 rounded-full border border-ink ${showMap ? "bg-ink" : "bg-enamel"}`}
              >
                <span className={`absolute top-0.5 h-6 w-6 rounded-full border border-ink motion-safe:transition-all ${showMap ? "left-[1.7rem] bg-enamel" : "left-0.5 bg-ink"}`} />
              </button>
            </div>
            {showMap && (
              <label className="flex items-center gap-3">
                <span className="shrink-0">{t("result.heatmapStrength")}</span>
                <input type="range" min={10} max={100} value={strength} onChange={(e) => setStrength(Number(e.target.value))} className="w-full accent-ink" />
              </label>
            )}
          </figcaption>
        </figure>

        {/* the report */}
        <div className="space-y-10">
          <section aria-labelledby="s1" className="space-y-5">
            <SectionHead n="01" title={t("result.finding")} id="s1" />
            <p className="font-display text-3xl leading-tight sm:text-4xl">{content("display_name", top.display_name)}</p>
            <div>
              <div className="flex items-baseline justify-between"><span className="label">{t("result.confidence")}</span><span className="font-mono text-2xl">{pct}%</span></div>
              <div role="meter" aria-label={t("result.confidence")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} className="mt-2 h-2 bg-rule">
                <div className="draw h-full bg-ink" style={{ width: `${pct}%` }} />
              </div>
              <p className="mt-2 text-sm text-muted">{t("result.confidenceNote")}</p>
            </div>
            <UrgencyBadge urgency={res.urgency!} />
            <details className="border-t border-rule pt-3">
              <summary className="flex min-h-8 cursor-pointer list-none items-center justify-between font-semibold">{t("result.others")}<span aria-hidden className="text-muted">⌄</span></summary>
              <ul className="mt-3 space-y-2">
                {others.map((p) => (
                  <li key={p.label} className="flex justify-between gap-3">
                    <span>{t(`labels.${p.label}`, { defaultValue: p.label })}</span>
                    <span className="font-mono">{Math.round(p.confidence * 100)}%</span>
                  </li>
                ))}
              </ul>
            </details>
          </section>

          {prominent ? <>{clinicSection}{adviceSection}</> : <>{adviceSection}{clinicSection}</>}

          {res.deletion_code && <DeletionCode code={res.deletion_code} n="04" />}

          <div className="space-y-2 border-t border-ink pt-4 text-sm text-muted">
            <p>{t("content.disclaimer", { defaultValue: res.disclaimer })}</p>
            <p className="font-semibold text-ink">{t("content.see_a_dentist", { defaultValue: res.see_a_dentist })}</p>
          </div>
          <Button variant="secondary" onClick={onStartOver}>{t("common.startOver")}</Button>
        </div>
      </div>
    </div>
  );
}
