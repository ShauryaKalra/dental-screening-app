import { useTranslation } from "react-i18next";
import { SectionHead } from "./ui";

/** Shown whenever a photo was kept, on the result and on the retake screens, so the user always holds the code. */
export default function DeletionCode({ code, n }: { code: string; n?: string }) {
  const { t } = useTranslation();
  return (
    <section aria-labelledby="del" className="space-y-3">
      {n ? <SectionHead n={n} title={t("result.deletionTitle")} id="del" /> : <h2 id="del" className="border-t border-ink pt-3 text-2xl">{t("result.deletionTitle")}</h2>}
      <p className="select-all border border-ink bg-enamel p-3 font-mono text-lg tracking-wider" data-testid="deletion-code">{code}</p>
      <p className="text-sm text-muted">{t("result.deletionBody")}</p>
      <p className="text-sm"><a className="font-semibold underline underline-offset-4" href="/delete-my-data" target="_blank" rel="noopener noreferrer">{t("nav.delete")}</a></p>
    </section>
  );
}
