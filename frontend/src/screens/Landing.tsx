import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Card, Screen, useFocusHeading } from "../components/ui";

export default function Landing({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [agreed, setAgreed] = useState(false);
  return (
    <Screen title={t("landing.title")} headingRef={ref}>
      <p className="text-lg">{t("landing.what")}</p>
      <p>{t("landing.whatNot")}</p>
      <Card>
        <p>{t("landing.privacy")}</p>
      </Card>
      <label className="flex cursor-pointer items-start gap-3 py-1">
        <input
          type="checkbox"
          checked={agreed}
          onChange={(e) => setAgreed(e.target.checked)}
          className="mt-1 h-6 w-6 shrink-0 accent-calm-600"
          aria-describedby="consent-hint"
        />
        <span>{t("landing.consent")}</span>
      </label>
      <p id="consent-hint" className="sr-only">{t("landing.consentRequired")}</p>
      <Button onClick={onStart} disabled={!agreed} className="w-full">{t("common.start")}</Button>
    </Screen>
  );
}
