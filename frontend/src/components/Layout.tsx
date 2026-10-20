import { useTranslation } from "react-i18next";
import { Link, Outlet } from "react-router-dom";
import { DisclaimerBanner } from "./ui";

/** Shell shared by every page: disclaimer strip, wordmark, content, and a footer with the policy links. */
export default function Layout({ step }: { step?: string }) {
  const { t } = useTranslation();
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-enamel focus:p-3">{t("common.skip_to_content")}</a>
      <DisclaimerBanner />
      <div className="mx-auto max-w-6xl px-4 pb-16 sm:px-8">
        <header className="flex items-baseline justify-between border-b border-ink py-5">
          <Link to="/" className="font-display text-2xl">{t("app.name")}</Link>
          {step && <span className="label">{step}</span>}
        </header>
        <main id="main"><Outlet /></main>
        <nav aria-label={t("nav.label")} className="mt-12 flex flex-wrap gap-x-6 gap-y-2 border-t border-rule pt-5 text-sm">
          <Link className="underline underline-offset-4" to="/about">{t("nav.about")}</Link>
          <Link className="underline underline-offset-4" to="/privacy">{t("nav.privacy")}</Link>
          <Link className="underline underline-offset-4" to="/delete-my-data">{t("nav.delete")}</Link>
        </nav>
      </div>
    </div>
  );
}
