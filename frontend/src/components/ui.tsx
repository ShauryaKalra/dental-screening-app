import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { AlertIcon, InfoIcon } from "./Icons";

type Variant = "primary" | "secondary" | "ghost";
const styles: Record<Variant, string> = {
  primary: "bg-ink text-enamel border border-ink hover:bg-persimmon hover:border-persimmon disabled:border-rule disabled:bg-transparent disabled:text-muted",
  secondary: "bg-transparent text-ink border border-ink hover:bg-ink hover:text-enamel disabled:border-rule disabled:text-muted",
  ghost: "text-ink underline decoration-1 underline-offset-4 border border-transparent hover:decoration-2",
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
    <section className={`rise space-y-7 ${wide ? "" : "max-w-[34rem]"}`}>
      <h1 ref={headingRef} tabIndex={-1} className="text-[2.1rem] leading-[1.05] sm:text-5xl">{title}</h1>
      {children}
    </section>
  );
}

/** Numbered section heading used in the result report. */
export function SectionHead({ n, title, id }: { n: string; title: string; id?: string }) {
  return (
    <div className="flex items-baseline gap-3 border-t border-ink pt-3">
      <span className="label">{n}</span>
      <h2 id={id} className="text-2xl">{title}</h2>
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded border border-rule bg-enamel p-5 ${className}`}>{children}</div>;
}

export function Footer() {
  const { t } = useTranslation();
  return (
    <footer className="mt-12 flex gap-3 border-t border-rule pt-5 text-sm text-muted">
      <span className="mt-0.5 shrink-0"><InfoIcon /></span>
      <p>{t("footer.disclaimer")} {t("footer.seeDentist")}</p>
    </footer>
  );
}

export function UrgentBanner({ title, body }: { title: string; body: string }) {
  return (
    <div role="alert" className="flex gap-3 rounded border-2 border-persimmon bg-enamel p-4">
      <span className="mt-0.5 shrink-0 text-persimmon"><AlertIcon /></span>
      <div>
        <p className="font-semibold text-persimmon">{title}</p>
        <p className="mt-1">{body}</p>
      </div>
    </div>
  );
}

/** Always visible, on every screen. */
export function DisclaimerBanner() {
  const { t } = useTranslation();
  return (
    <div role="note" className="border-b border-ink bg-gum">
      <p className="label mx-auto max-w-6xl px-4 py-2 !text-ink sm:px-8">{t("banner.text")}</p>
    </div>
  );
}

/** Large checkbox with a label, used by the consent step. */
export function Check({ id, checked, onChange, children, hint }: {
  id: string; checked: boolean; onChange: (v: boolean) => void; children: ReactNode; hint?: string;
}) {
  return (
    <div className="flex items-start gap-3">
      <input
        id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)}
        className="mt-1 h-6 w-6 shrink-0 cursor-pointer accent-ink" aria-describedby={hint ? `${id}-hint` : undefined}
      />
      <div>
        <label htmlFor={id} className="cursor-pointer">{children}</label>
        {hint && <p id={`${id}-hint`} className="mt-1 text-sm text-muted">{hint}</p>}
      </div>
    </div>
  );
}
