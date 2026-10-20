import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Route, Routes } from "react-router-dom";
import { analyze, ApiError } from "./api";
import Layout from "./components/Layout";
import { Footer } from "./components/ui";
import Analyzing from "./screens/Analyzing";
import Capture, { type Photo } from "./screens/Capture";
import Consent, { type ConsentState } from "./screens/Consent";
import Landing from "./screens/Landing";
import Problem, { type ProblemInfo } from "./screens/Problem";
import RedFlag from "./screens/RedFlag";
import Result from "./screens/Result";
import About from "./pages/About";
import DeleteData from "./pages/DeleteData";
import Privacy from "./pages/Privacy";
import Reviewer from "./pages/Reviewer";
import type { AnalyzeResponse } from "./types";

type Step = "landing" | "consent" | "capture" | "redflag" | "analyzing" | "result" | "problem";
const NUMBERED: Step[] = ["consent", "capture", "redflag", "result"];

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Flow />} />
        <Route path="/about" element={<About />} />
        <Route path="/privacy" element={<Privacy />} />
        <Route path="/delete-my-data" element={<DeleteData />} />
        <Route path="/reviewer" element={<Reviewer />} />
        <Route path="*" element={<Flow />} />
      </Route>
    </Routes>
  );
}

function Flow() {
  const { t } = useTranslation();
  const [step, setStep] = useState<Step>("landing");
  const [consent, setConsent] = useState<(ConsentState & { id: string }) | null>(null);
  const [deletionCode, setDeletionCode] = useState<string | null>(null);
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [redFlag, setRedFlag] = useState<boolean | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url); }, [photo]);

  const mutation = useMutation({
    mutationFn: ({ blob, flag, contribute, consentId }: { blob: Blob; flag: boolean | null; contribute: boolean; consentId: string | null }) => {
      abort.current?.abort();
      const ctl = (abort.current = new AbortController());
      return analyze(blob, flag, contribute, ctl.signal, consentId);
    },
    onSuccess: (res) => {
      setDeletionCode(res.deletion_code);
      if (res.status === "ok" && res.top && res.advice) {
        setResult(res);
        setStep("result");
      } else if (res.status === "poor_quality") {
        setProblem({ kind: "poor_quality", issues: res.quality.issues.map((i) => i.code), retry: false });
        setStep("problem");
      } else {
        setProblem({ kind: "inconclusive", retry: false });
        setStep("problem");
      }
    },
    onError: (e) => {
      if (abort.current?.signal.aborted) return;            // the user cancelled
      const kind = e instanceof ApiError ? e.kind : "server";
      setProblem({ kind, retry: kind === "network" || kind === "timeout" || kind === "server" || kind === "rate_limited" });
      setStep("problem");
    },
  });

  const run = (flag: boolean | null) => {
    setStep("analyzing");
    mutation.mutate({ blob: photo!.blob, flag, contribute: consent?.contribute === true, consentId: consent?.id ?? null });
  };
  const cancel = () => { abort.current?.abort(); mutation.reset(); setStep("redflag"); };
  const retake = () => { setPhoto(null); setResult(null); setProblem(null); setStep("capture"); };
  const startOver = () => {
    abort.current?.abort(); mutation.reset();
    setPhoto(null); setResult(null); setProblem(null); setRedFlag(null); setConsent(null); setDeletionCode(null); setStep("landing");
  };

  const n = NUMBERED.indexOf(step === "analyzing" ? "redflag" : step === "problem" ? "result" : step) + 1;

  return (
    <>
      <div className="flex items-baseline justify-end">
        {n > 0 && <span className="label pt-3" aria-label={t("common.stepOf", { n, total: NUMBERED.length })}>{`0${n} / 0${NUMBERED.length}`}</span>}
      </div>
      <div className="lg:grid lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-16">
        <aside aria-hidden className="hidden pt-10 lg:block">
          <p className="font-display text-[8rem] leading-none text-ink/15">{n > 0 ? `0${n}` : "00"}</p>
        </aside>
        <div className="pt-4 lg:pt-10">
          {step === "landing" && <Landing onStart={() => setStep("consent")} />}
          {step === "consent" && <Consent initial={consent} onAgree={(c, id) => { setConsent({ ...c, id }); setStep("capture"); }} />}
          {step === "capture" && (
            <Capture photo={photo} onPhoto={setPhoto} onUse={() => setStep("redflag")} onRetake={() => setPhoto(null)} />
          )}
          {step === "redflag" && <RedFlag onAnswer={(v) => { setRedFlag(v); run(v); }} />}
          {step === "analyzing" && <Analyzing onCancel={cancel} />}
          {step === "result" && result && photo && (
            <Result res={result} photoUrl={photo.url} redFlag={redFlag === true} onStartOver={startOver} />
          )}
          {step === "problem" && problem && (
            <Problem info={problem} redFlag={redFlag === true} deletionCode={deletionCode} onRetry={() => run(redFlag)} onRetake={retake} onStartOver={startOver} />
          )}
          {(step === "landing" || step === "consent" || step === "capture" || step === "redflag" || step === "analyzing") && <Footer />}
        </div>
      </div>
    </>
  );
}
