import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { AlertIcon, CheckIcon, InfoIcon } from "./Icons";

type Variant = "primary" | "secondary" | "ghost";
const styles: Record<Variant, string> = {
  primary: "bg-accent text-on-accent border border-accent hover:brightness-110 disabled:border-line disabled:bg-raised disabled:text-muted disabled:brightness-100",
  secondary: "bg-transparent text-fg border border-edge hover:border-accent hover:text-accent disabled:border-line disabled:text-muted",
  ghost: "text-muted underline decoration-1 underline-offset-4 border border-transparent hover:text-fg hover:decoration-2",
};

export function Button({ variant = "primary", className = "", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      {...p}
      className={`inline-flex min-h-12 items-center justify-center gap-2 rounded px-6 py-3 text-base font-semibold motion-safe:transition-colors disabled:cursor-not-allowed ${styles[variant]} ${className}`}
    />
  );
}

let initialLoad = true;

/** Moves keyboard and screen-reader focus to the screen heading when a new step or page appears. Not on the very first
 *  load of the site: there the skip link and the wordmark must stay the first stops for keyboard users. */
export function useFocusHeading<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (initialLoad) {
      setTimeout(() => { initialLoad = false; }, 0);      // after React's development double-run of effects, not before
      return;
    }
    ref.current?.focus();
    window.scrollTo({ top: 0 });
  }, []);
  return ref;
}

export function Screen({ title, children, headingRef, wide = false }: {
  title: string; children: ReactNode; headingRef: React.RefObject<HTMLHeadingElement>; wide?: boolean;
}) {
  return (
    <section className={`rise space-y-7 ${wide ? "" : "max-w-[36rem]"}`}>
      <h1 ref={headingRef} tabIndex={-1} className="text-[2.2rem] leading-[1.05] sm:text-5xl">{title}</h1>
      {children}
    </section>
  );
}

/** Section heading used in the result report: a short accent bar marks where a section starts. */
export function SectionHead({ title, id }: { title: string; id?: string }) {
  return (
    <div className="flex items-center gap-3">
      <span aria-hidden className="h-6 w-1 rounded-full bg-accent" />
      <h2 id={id} className="text-2xl">{title}</h2>
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-lg border border-line bg-panel p-5 ${className}`}>{children}</div>;
}

export function Footer() {
  const { t } = useTranslation();
  return (
    <footer className="mt-12 flex gap-3 border-t border-line pt-5 text-sm text-muted">
      <span className="mt-0.5 shrink-0"><InfoIcon /></span>
      <p>{t("footer.disclaimer")} {t("footer.seeDentist")}</p>
    </footer>
  );
}

export function UrgentBanner({ title, body }: { title: string; body: string }) {
  return (
    <div role="alert" className="flex gap-3 rounded-lg border border-alert bg-alert/10 p-4">
      <span className="mt-0.5 shrink-0 text-alert"><AlertIcon /></span>
      <div>
        <p className="font-semibold text-alert">{title}</p>
        <p className="mt-1">{body}</p>
      </div>
    </div>
  );
}

/** Always visible, on every screen. */
export function DisclaimerBanner() {
  const { t } = useTranslation();
  return (
    <div role="note" className="border-b border-line bg-raised">
      <p className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-2 text-sm text-muted sm:px-8">
        <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-warn" />{t("banner.text")}
      </p>
    </div>
  );
}

/** Where the person is in the four steps. A track of stops, with the finished ones filled in. */
export function ProgressTrack({ n, total, labels }: { n: number; total: number; labels: string[] }) {
  const { t } = useTranslation();
  return (
    <ol aria-label={t("common.stepOf", { n, total })} className="flex items-center gap-2 pt-5">
      {labels.map((label, i) => {
        const state = i + 1 < n ? "done" : i + 1 === n ? "now" : "next";
        return (
          <li key={label} aria-current={state === "now" ? "step" : undefined} className="flex min-w-0 flex-1 flex-col gap-2">
            <span className={`h-1 rounded-full ${state === "next" ? "bg-line" : "bg-accent"} ${state === "now" ? "motion-safe:animate-pulse" : ""}`} />
            <span className={`flex items-center gap-1.5 truncate text-sm ${state === "now" ? "font-semibold text-fg" : "text-muted"}`}>
              {state === "done" && <span className="text-accent"><CheckIcon /></span>}
              {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Large checkbox with a label, used by the consent step. */
export function Check({ id, checked, onChange, children, hint }: {
  id: string; checked: boolean; onChange: (v: boolean) => void; children: ReactNode; hint?: string;
}) {
  return (
    <div className={`flex items-start gap-3 rounded-lg border p-4 ${checked ? "border-accent bg-accent/5" : "border-line bg-panel"}`}>
      <input
        id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)}
        className="mt-1 h-6 w-6 shrink-0 cursor-pointer accent-accent" aria-describedby={hint ? `${id}-hint` : undefined}
      />
      <div>
        <label htmlFor={id} className="cursor-pointer">{children}</label>
        {hint && <p id={`${id}-hint`} className="mt-1 text-sm text-muted">{hint}</p>}
      </div>
    </div>
  );
}
