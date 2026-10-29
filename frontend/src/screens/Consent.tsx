import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { fetchPolicyVersion, recordConsent } from "../api";
import { Button, Check, Screen, useFocusHeading } from "../components/ui";

export interface ConsentState { adult: boolean; screeningAid: boolean; analysed: boolean; contribute: boolean }

/** Three required confirmations, then one separate optional opt-in that starts unticked. Location is asked later, on its own.
 *  Agreeing records the choice (policy version, purposes, time) on the server and returns a consent id. */
export default function Consent({ initial, onAgree }: { initial: (ConsentState & { id?: string }) | null; onAgree: (c: ConsentState, consentId: string) => void }) {
  const { t } = useTranslation();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const [c, setC] = useState<ConsentState>(initial ?? { adult: false, screeningAid: false, analysed: false, contribute: false });
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const version = useQuery({ queryKey: ["policy-version"], queryFn: ({ signal }) => fetchPolicyVersion(signal) });
  const set = (k: keyof ConsentState) => (v: boolean) => setC((s) => ({ ...s, [k]: v }));
  const ready = c.adult && c.screeningAid && c.analysed && !!version.data;

  async function agree() {
    setSaving(true);
    setFailed(false);
    try {
      onAgree(c, await recordConsent(version.data!, c.contribute));
    } catch {
      setFailed(true);
      setSaving(false);
    }
  }

  return (
    <Screen title={t("consent.title")} headingRef={ref}>
      <fieldset className="space-y-5">
        <legend className="label mb-4">{t("consent.required")}</legend>
        <Check id="c-adult" checked={c.adult} onChange={set("adult")} hint={t("consent.adultHint")}>{t("consent.adult")}</Check>
        <Check id="c-aid" checked={c.screeningAid} onChange={set("screeningAid")}>{t("consent.screeningAid")}</Check>
        <Check id="c-analysed" checked={c.analysed} onChange={set("analysed")}>{t("consent.analysed")}</Check>
      </fieldset>
      <hr className="border-line" />
      <fieldset className="space-y-3">
        <legend className="label mb-4">{t("consent.optional")}</legend>
        <Check id="c-contribute" checked={c.contribute} onChange={set("contribute")} hint={t("consent.contributeHint")}>{t("consent.contribute")}</Check>
      </fieldset>
      <p className="text-sm text-muted">{t("consent.location")}</p>
      <p className="text-sm">
        {t("consent.readPolicy")}{" "}
        <a href="/privacy" target="_blank" rel="noopener noreferrer" className="font-semibold text-accent underline underline-offset-4">{t("consent.policyLink")}</a>
        {version.data && <span className="label ml-2">{t("consent.version", { version: version.data })}</span>}
      </p>
      <div className="space-y-2">
        <Button onClick={() => void agree()} disabled={!ready || saving} className="w-full sm:w-auto">{t("consent.agree")}</Button>
        {!ready && !version.isError && <p className="text-sm text-muted" role="status">{t("consent.needAll")}</p>}
        {version.isError && <p className="font-semibold text-alert" role="alert">{t("consent.versionError")}</p>}
        {failed && <p className="font-semibold text-alert" role="alert">{t("consent.saveError")}</p>}
      </div>
    </Screen>
  );
}
