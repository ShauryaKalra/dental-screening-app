import { useTranslation } from "react-i18next";
import { Button, Screen, useFocusHeading } from "../components/ui";

/** The person's own photo, with a light sweeping over it while the model reads it. Held still when motion is reduced. */
export default function Analyzing({ photoUrl, onCancel }: { photoUrl: string; onCancel: () => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  return (
    <Screen title={t("analyzing.title")} headingRef={ref}>
      <div role="status" aria-live="polite" className="space-y-4">
        <div aria-hidden className="relative overflow-hidden rounded-lg border border-edge bg-panel p-2">
          <div className="relative overflow-hidden rounded">
            <img src={photoUrl} alt="" className="block max-h-[50vh] w-full object-contain opacity-80" />
            <div className="scanline" />
          </div>
        </div>
        <p className="text-muted">{t("analyzing.body")}</p>
      </div>
      <Button variant="ghost" onClick={onCancel}>{t("common.cancel")}</Button>
    </Screen>
  );
}
