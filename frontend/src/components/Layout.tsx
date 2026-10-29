import { useTranslation } from "react-i18next";
import { Link, Outlet } from "react-router-dom";
import { DisclaimerBanner } from "./ui";

/** Shell shared by every page: disclaimer strip, wordmark, content, and a footer with the policy links. */
export default function Layout({ step }: { step?: string }) {
  const { t } = useTranslation();
  const link = "text-muted underline decoration-line underline-offset-4 hover:text-fg hover:decoration-accent";
  return (
    <div className="min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:rounded focus:bg-panel focus:p-3">{t("common.skip_to_content")}</a>
      <DisclaimerBanner />
      <div className="mx-auto max-w-6xl px-4 pb-16 sm:px-8">
        <header className="flex items-center justify-between py-5">
          <Link to="/" className="flex items-center gap-3 font-display text-2xl">
            <span aria-hidden className="h-3 w-3 rounded-full bg-accent shadow-[0_0_14px_2px_rgba(139,213,238,0.6)]" />
            {t("app.name")}
          </Link>
          {step && <span className="label">{step}</span>}
        </header>
        <main id="main"><Outlet /></main>
        <nav aria-label={t("nav.label")} className="mt-12 flex flex-wrap gap-x-6 gap-y-2 border-t border-line pt-5 text-sm">
          <Link className={link} to="/about">{t("nav.about")}</Link>
          <Link className={link} to="/privacy">{t("nav.privacy")}</Link>
          <Link className={link} to="/delete-my-data">{t("nav.delete")}</Link>
        </nav>
      </div>
    </div>
  );
}
