import { useTranslation } from "react-i18next";
import { Button, Screen, useFocusHeading } from "../components/ui";

export default function Analyzing({ onCancel }: { onCancel: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  return (
    <Screen title={t("analyzing.title")} headingRef={ref}>
      <div role="status" aria-live="polite" className="flex flex-col items-center gap-4 py-8 text-center">
        <div aria-hidden className="h-12 w-12 rounded-full border-4 border-calm-100 border-t-calm-600 motion-safe:animate-spin" />
        <p>{t("analyzing.body")}</p>
      </div>
      <Button variant="ghost" onClick={onCancel} className="w-full">{t("common.cancel")}</Button>
    </Screen>
  );
}
