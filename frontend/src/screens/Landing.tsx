import { useTranslation } from "react-i18next";
import { Button, Screen, useFocusHeading } from "../components/ui";

export default function Landing({ onStart }: { onStart: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  return (
    <Screen title={t("landing.title")} headingRef={ref}>
      <p className="font-display text-2xl leading-snug">{t("landing.what")}</p>
      <p className="text-muted">{t("landing.whatNot")}</p>
      <Button onClick={onStart}>{t("common.begin")}</Button>
    </Screen>
  );
}
