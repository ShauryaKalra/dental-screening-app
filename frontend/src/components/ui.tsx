import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { AlertIcon, InfoIcon } from "./Icons";

type Variant = "primary" | "secondary" | "ghost";
const styles: Record<Variant, string> = {
  primary: "bg-calm-600 text-white hover:bg-calm-700 disabled:bg-slate-300 disabled:text-slate-600",
  secondary: "bg-white text-calm-800 border border-calm-600 hover:bg-calm-50",
  ghost: "text-calm-800 underline underline-offset-4 hover:bg-calm-100",
};

export function Button({ variant = "primary", className = "", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      {...p}
      className={`inline-flex min-h-12 items-center justify-center gap-2 rounded-xl px-5 py-3 text-base font-semibold motion-safe:transition-colors disabled:cursor-not-allowed ${styles[variant]} ${className}`}
    />
  );
}

/** Moves keyboard and screen-reader focus to the screen heading when a new step appears. */
export function useFocusHeading<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    ref.current?.focus();
    window.scrollTo({ top: 0 });
  }, []);
  return ref;
}

export function Screen({ title, children, headingRef }: { title: string; children: ReactNode; headingRef: React.RefObject<HTMLHeadingElement> }) {
  return (
    <section className="space-y-5">
      <h1 ref={headingRef} tabIndex={-1} className="text-2xl font-bold leading-tight">{title}</h1>
      {children}
    </section>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${className}`}>{children}</div>;
}

export function Footer() {
  const { t } = useTranslation();
  return (
    <footer className="mt-8 flex gap-3 rounded-xl bg-calm-100 p-4 text-sm text-calm-800">
      <span className="mt-0.5 shrink-0"><InfoIcon /></span>
      <p>{t("footer.disclaimer")} {t("footer.seeDentist")}</p>
    </footer>
  );
}

export function UrgentBanner({ title, body }: { title: string; body: string }) {
  return (
    <div role="alert" className="flex gap-3 rounded-xl border-2 border-red-700 bg-red-50 p-4 text-red-900">
      <span className="mt-0.5 shrink-0"><AlertIcon /></span>
      <div>
        <p className="font-bold">{title}</p>
        <p className="mt-1">{body}</p>
      </div>
    </div>
  );
}

/** Always visible, on every screen. */
export function DisclaimerBanner() {
  const { t } = useTranslation();
  return (
    <div role="note" className="mb-5 flex gap-3 rounded-xl border-2 border-amber-700 bg-amber-50 p-3 text-sm font-semibold text-amber-900">
      <span className="mt-0.5 shrink-0"><AlertIcon /></span>
      <p>{t("banner.text")}</p>
    </div>
  );
}
