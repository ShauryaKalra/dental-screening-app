import { useTranslation } from "react-i18next";
import { SectionHead } from "./ui";

/** Shown whenever a photo was kept, on the result and on the retake screens, so the user always holds the code. */
export default function DeletionCode({ code }: { code: string }) {
  const { t } = useTranslation();
  return (
    <section aria-labelledby="del" className="space-y-3">
      <SectionHead title={t("result.deletionTitle")} id="del" />
      <p className="select-all rounded border border-edge bg-panel p-3 font-mono text-lg tracking-wider" data-testid="deletion-code">{code}</p>
      <p className="text-sm text-muted">{t("result.deletionBody")}</p>
      <p className="text-sm"><a className="font-semibold text-accent underline underline-offset-4" href="/delete-my-data" target="_blank" rel="noopener noreferrer">{t("nav.delete")}</a></p>
    </section>
  );
}
