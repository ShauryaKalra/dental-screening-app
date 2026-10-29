import { useEffect, useRef, useState } from "react";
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
  const [live, setLive] = useState(false);
  const [camError, setCamError] = useState<"denied" | "none" | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);

  // The camera light must go off as soon as the live view is closed, a photo is taken, or the screen goes away.
  const stopCamera = () => { stream.current?.getTracks().forEach((tr) => tr.stop()); stream.current = null; setLive(false); };
  useEffect(() => () => { stream.current?.getTracks().forEach((tr) => tr.stop()); }, []);
  useEffect(() => {
    if (live && video.current && stream.current) { video.current.srcObject = stream.current; void video.current.play().catch(() => undefined); }
  }, [live]);

  /** Phones keep their own camera app (better focus and flash). Computers open a live view, because the `capture`
   *  attribute does nothing there and would only show the file picker. */
  async function openCamera() {
    const touch = window.matchMedia?.("(pointer: coarse)").matches;
    if (touch || !navigator.mediaDevices?.getUserMedia) { camera.current?.click(); return; }
    setCamError(null);
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1080 } } });
      setLive(true);
    } catch (e) {
      const name = (e as { name?: string }).name;
      setCamError(name === "NotAllowedError" || name === "SecurityError" ? "denied" : "none");
    }
  }

  function snap() {
    const v = video.current;
    if (!v || !v.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth;
    canvas.height = v.videoHeight;
    canvas.getContext("2d")?.drawImage(v, 0, 0);
    stopCamera();
    canvas.toBlob((b) => { if (b) void pick(b); else setError(true); }, "image/jpeg", 0.92);
  }

  async function pick(file: Blob | undefined) {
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
        <div className="rounded-lg border border-line bg-panel p-2">
          <img src={photo.url} alt={t("capture.previewAlt")} className="max-h-[60vh] w-full rounded object-contain" />
        </div>
        <div className="flex flex-col gap-3 sm:flex-row-reverse sm:justify-end">
          <Button onClick={onUse} className="sm:min-w-44">{t("capture.use")}</Button>
          <Button variant="secondary" onClick={onRetake} className="sm:min-w-44">{t("common.retake")}</Button>
        </div>
      </Screen>
    );
  }
  return (
    <Screen title={t("capture.title")} headingRef={ref}>
      <Card>
        <p className="font-semibold">{t("capture.guideIntro")}</p>
        <ul className="mt-3 space-y-2">
          {(t("capture.guide", { returnObjects: true }) as string[]).map((g) => (
            <li key={g} className="flex gap-3"><span aria-hidden className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />{g}</li>
          ))}
        </ul>
      </Card>
      <input ref={camera} type="file" accept="image/*" capture="environment" onChange={onChange} className="sr-only" tabIndex={-1} aria-hidden />
      <input ref={gallery} type="file" accept="image/*" onChange={onChange} className="sr-only" tabIndex={-1} aria-hidden />
      {live && (
        <div className="space-y-3">
          <video ref={video} playsInline muted aria-label={t("capture.cameraView")} className="aspect-[4/3] w-full rounded-lg border border-edge bg-black object-cover" />
          <div className="flex flex-col gap-3 sm:flex-row">
            <Button onClick={snap} autoFocus><CameraIcon />{t("capture.cameraSnap")}</Button>
            <Button variant="secondary" onClick={stopCamera}>{t("capture.cameraClose")}</Button>
          </div>
        </div>
      )}
      <div className={`flex flex-col gap-3 ${live ? "hidden" : ""}`}>
        <Button onClick={() => void openCamera()} disabled={busy}><CameraIcon />{t("capture.camera")}</Button>
        <Button variant="secondary" onClick={() => gallery.current?.click()} disabled={busy}><ImageIcon />{t("capture.upload")}</Button>
      </div>
      <p role="status" aria-live="polite" className="min-h-6">{busy ? t("capture.preparing") : ""}</p>
      {camError && <p role="alert" className="font-semibold text-alert">{t(camError === "denied" ? "capture.cameraDenied" : "capture.cameraNone")}</p>}
      {error && <p role="alert" className="font-semibold text-alert">{t("capture.unreadable")}</p>}
    </Screen>
  );
}
