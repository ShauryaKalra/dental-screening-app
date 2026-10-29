import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, deleteData } from "../api";
import { Button, Screen, useFocusHeading } from "../components/ui";

type Phase = "idle" | "working" | "done" | "not_found" | "rate_limited" | "error";

export default function DeleteData() {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [code, setCode] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [count, setCount] = useState(0);
  const abort = useRef<AbortController | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    abort.current?.abort();
    const ctl = (abort.current = new AbortController());
    setPhase("working");
    try {
      const res = await deleteData(code.trim(), ctl.signal);
      setCount(res.deleted);
      setPhase("done");
      setCode("");
    } catch (err) {
      if (ctl.signal.aborted) return;
      const kind = err instanceof ApiError ? err.kind : "server";
      setPhase(kind === "code_not_found" ? "not_found" : kind === "rate_limited" ? "rate_limited" : "error");
    }
  }

  return (
    <div className="pt-8 lg:pt-10">
      <Screen title={t("deleteData.title")} headingRef={ref}>
        <p className="font-display text-xl leading-snug">{t("deleteData.intro")}</p>
        <form onSubmit={(e) => void submit(e)} className="space-y-3">
          <label htmlFor="code" className="font-semibold">{t("deleteData.label")}</label>
          <input
            id="code" value={code} onChange={(e) => setCode(e.target.value)} maxLength={64} autoComplete="off" spellCheck={false}
            placeholder="XXXX-XXXX-XXXX-XXXX" aria-describedby="code-hint"
            className="min-h-12 w-full rounded border border-edge bg-panel px-3 text-fg font-mono text-lg tracking-wider"
          />
          <p id="code-hint" className="text-sm text-muted">{t("deleteData.hint")}</p>
          <Button type="submit" disabled={phase === "working" || code.trim().length < 4}>{t("deleteData.submit")}</Button>
        </form>
        <div role="status" aria-live="polite" className="space-y-2">
          {phase === "working" && <p className="font-semibold">{t("deleteData.working")}</p>}
          {phase === "done" && (
            <div className="rounded-lg border border-ok/60 bg-ok/10 p-4">
              <p className="font-semibold">{t("deleteData.done", { count })}</p>
              <p className="mt-1 text-sm">{t("deleteData.doneNote")}</p>
            </div>
          )}
          {phase === "not_found" && <p className="font-semibold text-alert">{t("deleteData.notFound")}</p>}
          {phase === "rate_limited" && <p className="font-semibold text-alert">{t("deleteData.rateLimited")}</p>}
          {phase === "error" && <p className="font-semibold text-alert">{t("deleteData.error")}</p>}
        </div>
        <div className="space-y-2 border-t border-line pt-4 text-sm text-muted">
          <p>{t("deleteData.limits")}</p>
          <p>{t("deleteData.lost")}</p>
        </div>
      </Screen>
    </div>
  );
}
