import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Screen, UrgentBanner, useFocusHeading } from "../components/ui";

export default function RedFlag({ onAnswer }: { onAnswer: (v: boolean | null) => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [choice, setChoice] = useState<boolean | null>(null);
  const opt = (value: boolean, label: string) => (
    <label className={`flex min-h-16 flex-1 cursor-pointer items-center gap-3 rounded-lg border px-5 py-4 ${choice === value ? (value ? "border-alert bg-alert/10" : "border-accent bg-accent/10") : "border-line bg-panel hover:border-edge"}`}>
      <input type="radio" name="redflag" checked={choice === value} onChange={() => setChoice(value)} className="h-5 w-5 accent-accent" />
      <span className="text-lg font-semibold">{label}</span>
    </label>
  );
  return (
    <Screen title={t("redflag.title")} headingRef={ref}>
      <fieldset className="space-y-4">
        <legend className="mb-4 font-display text-2xl leading-snug">{t("redflag.question")}</legend>
        <div className="flex gap-3">{opt(true, t("redflag.yes"))}{opt(false, t("redflag.no"))}</div>
        <p className="text-sm text-muted">{t("redflag.optional")}</p>
      </fieldset>
      {choice === true && <UrgentBanner title={t("redflag.urgentTitle")} body={t("redflag.urgentBody")} />}
      <div className="flex flex-col items-start gap-3">
        <Button onClick={() => onAnswer(choice)} disabled={choice === null} className="w-full sm:w-auto">
          {choice === true ? t("redflag.continueAnyway") : t("common.continue")}
        </Button>
        <Button variant="ghost" onClick={() => onAnswer(null)}>{t("common.skip")}</Button>
      </div>
    </Screen>
  );
}
