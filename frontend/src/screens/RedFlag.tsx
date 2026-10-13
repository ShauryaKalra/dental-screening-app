import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Screen, UrgentBanner, useFocusHeading } from "../components/ui";

export default function RedFlag({ onAnswer }: { onAnswer: (v: boolean | null) => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [choice, setChoice] = useState<boolean | null>(null);
  const opt = (value: boolean, label: string) => (
    <label className={`flex min-h-12 flex-1 cursor-pointer items-center gap-3 rounded-xl border-2 px-4 py-3 ${choice === value ? "border-calm-700 bg-calm-100" : "border-slate-300 bg-white"}`}>
      <input type="radio" name="redflag" checked={choice === value} onChange={() => setChoice(value)} className="h-5 w-5 accent-calm-600" />
      <span className="font-semibold">{label}</span>
    </label>
  );
  return (
    <Screen title={t("redflag.title")} headingRef={ref}>
      <fieldset className="space-y-3">
        <legend className="text-lg">{t("redflag.question")}</legend>
        <div className="flex gap-3">{opt(true, t("redflag.yes"))}{opt(false, t("redflag.no"))}</div>
        <p className="text-sm text-slate-700">{t("redflag.optional")}</p>
      </fieldset>
      {choice === true && <UrgentBanner title={t("redflag.urgentTitle")} body={t("redflag.urgentBody")} />}
      <div className="flex flex-col gap-3">
        <Button onClick={() => onAnswer(choice)} disabled={choice === null}>
          {choice === true ? t("redflag.continueAnyway") : t("common.continue")}
        </Button>
        <Button variant="ghost" onClick={() => onAnswer(null)}>{t("common.skip")}</Button>
      </div>
    </Screen>
  );
}
