import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { useTranslation } from "react-i18next";
import { fetchPolicyVersion } from "../api";
import { AlertIcon } from "../components/Icons";
import { Screen, useFocusHeading } from "../components/ui";

interface Section { id: string; heading: string; body?: string[]; list?: string[] }

/** Unfilled blanks in the policy are shown highlighted so nobody mistakes a draft for finished text. */
export function WithBlanks({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\[\[PLACEHOLDER:[^\]]*\]\])/).map((part, i) =>
        part.startsWith("[[PLACEHOLDER") ? <mark key={i} className="bg-warn px-1 text-on-accent">{part}</mark> : <Fragment key={i}>{part}</Fragment>)}
    </>
  );
}

export default function Privacy() {
  const { t } = useTranslation("privacy");
  const ref = useFocusHeading<HTMLHeadingElement>();
  const version = useQuery({ queryKey: ["policy-version"], queryFn: ({ signal }) => fetchPolicyVersion(signal) });
  const sections = t("sections", { returnObjects: true }) as Section[];
  return (
    <div className="pt-8 lg:pt-10">
      <Screen title={t("title")} headingRef={ref} wide>
        <div role="note" className="flex max-w-[40rem] gap-3 rounded-lg border border-alert bg-alert/10 p-4">
          <span className="mt-0.5 shrink-0 text-alert"><AlertIcon /></span>
          <p className="font-semibold text-alert">{t("draft")}</p>
        </div>
        <div className="max-w-[40rem] space-y-8">
          <p className="font-display text-xl leading-snug"><WithBlanks text={t("intro")} /></p>
          <ul className="space-y-1 border-y border-line py-4 text-sm">
            <li><span className="label mr-2">{t("meta.version")}</span><span className="font-mono">{version.data ?? "..."}</span></li>
            <li><WithBlanks text={t("meta.effective")} /></li>
            <li><WithBlanks text={t("meta.responsible")} /></li>
            <li><WithBlanks text={t("meta.law")} /></li>
          </ul>
          {sections.map((s, i) => (
            <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`} className="space-y-3">
              <div className="flex items-baseline gap-3 border-t border-line pt-4">
                <span className="label">{String(i + 1).padStart(2, "0")}</span>
                <h2 id={`${s.id}-h`} className="text-2xl">{s.heading}</h2>
              </div>
              {s.body?.map((p) => <p key={p}><WithBlanks text={p} /></p>)}
              {s.list && <ul className="list-disc space-y-1.5 pl-5 marker:text-muted">{s.list.map((x) => <li key={x}><WithBlanks text={x} /></li>)}</ul>}
            </section>
          ))}
        </div>
      </Screen>
    </div>
  );
}
