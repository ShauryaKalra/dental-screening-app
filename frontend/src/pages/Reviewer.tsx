import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, reviewer } from "../api";
import { Button, Screen, SectionHead, useFocusHeading } from "../components/ui";

/** Staff-only. Kept out of search engines, never linked from the public pages. */
function useNoIndex() {
  useEffect(() => {
    const m = document.createElement("meta");
    m.name = "robots";
    m.content = "noindex, nofollow";
    document.head.appendChild(m);
    return () => m.remove();
  }, []);
}

const kindOf = (e: unknown) => (e instanceof ApiError ? e.kind : "server");

export default function Reviewer() {
  const { t } = useTranslation();
  useNoIndex();
  const ref = useFocusHeading<HTMLHeadingElement>();
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["reviewer", "me"], queryFn: reviewer.me, retry: false });
  const kind = me.isError ? kindOf(me.error) : null;
  const logout = useMutation({ mutationFn: reviewer.logout, onSuccess: () => qc.clear() });

  return (
    <div className="pt-8 lg:pt-10">
      <Screen title={t("reviewer.title")} headingRef={ref} wide>
        {me.isLoading && <p role="status">{t("reviewer.loading")}</p>}
        {kind === "reviewer_disabled" && <p className="font-semibold">{t("reviewer.disabled")}</p>}
        {kind === "not_signed_in" && <Login />}
        {me.isError && kind !== "not_signed_in" && kind !== "reviewer_disabled" && <p role="alert" className="font-semibold text-persimmon">{t("reviewer.loadError")}</p>}
        {me.data && (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-rule pb-3">
              <p>{t("reviewer.signedInAs", { name: me.data.name })} <span className="label ml-2">{t("reviewer.required", { n: me.data.reviewers_required })}</span></p>
              <Button variant="ghost" onClick={() => logout.mutate()}>{t("reviewer.logout")}</Button>
            </div>
            <Queue labels={me.data.labels} />
            <Overview />
          </>
        )}
      </Screen>
    </div>
  );
}

function Login() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({ mutationFn: () => reviewer.login(name.trim(), password), onSuccess: () => { setPassword(""); void qc.invalidateQueries({ queryKey: ["reviewer"] }); } });
  const err = login.isError ? kindOf(login.error) : null;
  return (
    <form onSubmit={(e) => { e.preventDefault(); login.mutate(); }} className="max-w-sm space-y-4">
      <div className="space-y-1">
        <label htmlFor="rname" className="font-semibold">{t("reviewer.name")}</label>
        <input id="rname" value={name} onChange={(e) => setName(e.target.value)} maxLength={40} autoComplete="username" className="min-h-12 w-full rounded border border-ink bg-enamel px-3" />
        <p className="text-sm text-muted">{t("reviewer.nameHint")}</p>
      </div>
      <div className="space-y-1">
        <label htmlFor="rpass" className="font-semibold">{t("reviewer.password")}</label>
        <input id="rpass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" className="min-h-12 w-full rounded border border-ink bg-enamel px-3" />
      </div>
      <Button type="submit" disabled={login.isPending || name.trim().length < 2 || !password}>{t("reviewer.signIn")}</Button>
      <div role="status" aria-live="polite">
        {err && <p className="font-semibold text-persimmon">{t(err === "rate_limited" ? "reviewer.rateLimited" : err === "not_signed_in" ? "reviewer.wrongPassword" : "reviewer.loadError")}</p>}
      </div>
    </form>
  );
}

function Queue({ labels }: { labels: string[] }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const queue = useQuery({ queryKey: ["reviewer", "queue"], queryFn: reviewer.queue });
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const item = queue.data?.items[0];
  const submit = useMutation({
    mutationFn: () => reviewer.review(item!.id, label, note),
    onSuccess: () => { setLabel(""); setNote(""); void qc.invalidateQueries({ queryKey: ["reviewer"] }); },
  });
  const name = (l: string) => t(`reviewer.label.${l}`, { defaultValue: t(`labels.${l}`, { defaultValue: l }) });

  return (
    <section aria-labelledby="rq" className="space-y-5">
      <SectionHead n="01" title={t("reviewer.queueTitle")} id="rq" />
      {queue.isLoading && <p role="status">{t("reviewer.loading")}</p>}
      {queue.isError && <p role="alert" className="font-semibold text-persimmon">{t("reviewer.loadError")}</p>}
      {queue.data && !item && <p className="font-semibold">{t("reviewer.empty")}</p>}
      {queue.data && item && (
        <div className="space-y-6 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-10 lg:space-y-0">
          <figure className="space-y-2">
            <div className="border border-ink bg-enamel p-2"><img src={reviewer.photoUrl(item.id)} alt={t("reviewer.photoAlt")} className="block w-full" /></div>
            <figcaption className="label">{t("reviewer.remaining", { count: queue.data.remaining })}</figcaption>
          </figure>
          <form onSubmit={(e) => { e.preventDefault(); if (label) submit.mutate(); }} className="space-y-5">
            <div className="space-y-2 border border-rule bg-enamel p-4 text-sm">
              <p className="label">{t("reviewer.modelSaid")}</p>
              {item.predictions.length === 0 ? <p>{t("reviewer.noPrediction", { outcome: t(`reviewer.outcome.${item.outcome}`, { defaultValue: item.outcome }) })}</p> : (
                <ul>{item.predictions.map((p) => <li key={p.label} className="flex justify-between"><span>{name(p.label)}</span><span className="font-mono">{Math.round(p.confidence * 100)}%</span></li>)}</ul>
              )}
              <p className="text-muted">{t(`reviewer.outcome.${item.outcome}`, { defaultValue: item.outcome })}{item.quality.length > 0 && ` (${item.quality.join(", ")})`}</p>
              <p className="text-muted">{t("reviewer.dontTrust")}</p>
            </div>
            <fieldset className="space-y-2">
              <legend className="mb-2 font-semibold">{t("reviewer.yourLabel")}</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {labels.map((l) => (
                  <label key={l} className={`flex min-h-12 cursor-pointer items-center gap-3 rounded border border-ink px-3 py-2 ${label === l ? "bg-sage" : "bg-enamel"}`}>
                    <input type="radio" name="label" value={l} checked={label === l} onChange={() => setLabel(l)} className="h-5 w-5 accent-ink" />
                    <span>{name(l)}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="space-y-1">
              <label htmlFor="note" className="font-semibold">{t("reviewer.note")}</label>
              <textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={3} className="w-full rounded border border-ink bg-enamel p-3" />
              <p className="text-sm text-muted">{note.length}/500</p>
            </div>
            <Button type="submit" disabled={!label || submit.isPending}>{t("reviewer.submit")}</Button>
            {submit.isError && <p role="alert" className="font-semibold text-persimmon">{t("reviewer.saveError")}</p>}
          </form>
        </div>
      )}
    </section>
  );
}

function Overview() {
  const { t } = useTranslation();
  const ov = useQuery({ queryKey: ["reviewer", "overview"], queryFn: reviewer.overview });
  if (!ov.data) return null;
  const { contributions: c, monitor, trained_on_since_deleted: stale } = ov.data;
  return (
    <section aria-labelledby="ro" className="space-y-4">
      <SectionHead n="02" title={t("reviewer.overviewTitle")} id="ro" />
      <p className="font-mono text-sm">{t("reviewer.counts", { pending: c.pending, reviewed: c.reviewed, rejected: c.rejected })}</p>
      <p>{t("reviewer.serving")} <span className="font-mono">{ov.data.model_version}</span></p>
      <div className="space-y-2">
        <h3 className="label">{t("reviewer.drift")}</h3>
        {Object.keys(monitor).length === 0 && <p className="text-sm text-muted">{t("reviewer.noTraffic")}</p>}
        {Object.entries(monitor).map(([v, d]) => (
          <div key={v} className="border border-rule bg-enamel p-3 text-sm">
            <p className="font-mono">{v}</p>
            {!d.enough_data ? <p className="text-muted">{t("reviewer.notEnough", { recent: d.recent.total, reference: d.reference.total })}</p>
              : d.flags.length === 0 ? <p>{t("reviewer.steady")}</p>
              : <ul className="list-disc pl-5 font-semibold text-persimmon">{d.flags.map((f) => <li key={f.kind}>{f.detail}</li>)}</ul>}
          </div>
        ))}
      </div>
      {stale.length > 0 && (
        <div role="note" className="border-2 border-persimmon bg-enamel p-3 text-sm">
          <p className="font-semibold text-persimmon">{t("reviewer.stale")}</p>
          <ul className="list-disc pl-5">{stale.map((s) => <li key={s.version}>{t("reviewer.staleItem", { version: s.version, status: s.status, count: s.deleted_photos_in_training })}</li>)}</ul>
        </div>
      )}
    </section>
  );
}
