import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CameraIcon, ImageIcon } from "../components/Icons";
import { Button, Card, Screen, useFocusHeading } from "../components/ui";
import { downscale } from "../image";

export interface Photo { blob: Blob; url: string }

export default function Capture({ photo, onPhoto, onUse, onRetake }: {
  photo: Photo | null; onPhoto: (p: Photo) => void; onUse: () => void; onRetake: () => void;
}) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const camera = useRef<HTMLInputElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  async function pick(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError(false);
    try {
      const blob = await downscale(file);
      onPhoto({ blob, url: URL.createObjectURL(blob) });
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  const onChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    void pick(e.target.files?.[0]);
    e.target.value = "";                      // allow picking the same file again
  };

  if (photo) {
    return (
      <Screen title={t("capture.previewTitle")} headingRef={ref}>
        <img src={photo.url} alt={t("capture.previewAlt")} className="max-h-[60vh] w-full rounded-2xl bg-slate-200 object-contain" />
        <div className="flex flex-col gap-3 sm:flex-row-reverse">
          <Button onClick={onUse} className="sm:flex-1">{t("capture.use")}</Button>
          <Button variant="secondary" onClick={onRetake} className="sm:flex-1">{t("common.retake")}</Button>
        </div>
      </Screen>
    );
  }
  return (
    <Screen title={t("capture.title")} headingRef={ref}>
      <Card>
        <p className="font-semibold">{t("capture.guideIntro")}</p>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {(t("capture.guide", { returnObjects: true }) as string[]).map((g) => <li key={g}>{g}</li>)}
        </ul>
      </Card>
      <input ref={camera} type="file" accept="image/*" capture="environment" onChange={onChange} className="sr-only" tabIndex={-1} aria-hidden />
      <input ref={gallery} type="file" accept="image/*" onChange={onChange} className="sr-only" tabIndex={-1} aria-hidden />
      <div className="flex flex-col gap-3">
        <Button onClick={() => camera.current?.click()} disabled={busy}><CameraIcon />{t("capture.camera")}</Button>
        <Button variant="secondary" onClick={() => gallery.current?.click()} disabled={busy}><ImageIcon />{t("capture.upload")}</Button>
      </div>
      <p role="status" aria-live="polite" className="min-h-6">{busy ? t("capture.preparing") : ""}</p>
      {error && <p role="alert" className="font-semibold text-red-800">{t("capture.unreadable")}</p>}
    </Screen>
  );
}
