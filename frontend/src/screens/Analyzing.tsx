import { useTranslation } from "react-i18next";
import { Button, Screen, useFocusHeading } from "../components/ui";

export default function Analyzing({ onCancel }: { onCancel: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  return (
    <Screen title={t("analyzing.title")} headingRef={ref}>
      <div role="status" aria-live="polite" className="space-y-4 py-4">
        {/* a slow, thin sweep; it is a static rule when the user prefers reduced motion */}
        <div aria-hidden className="h-px w-full overflow-hidden bg-rule">
          <div className="h-px w-1/3 bg-ink motion-safe:animate-[sweep_1.6s_ease-in-out_infinite]" />
        </div>
        <p className="text-muted">{t("analyzing.body")}</p>
      </div>
      <Button variant="ghost" onClick={onCancel}>{t("common.cancel")}</Button>
    </Screen>
  );
}
