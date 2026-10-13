import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { analyze, ApiError } from "./api";
import { DisclaimerBanner, Footer } from "./components/ui";
import Analyzing from "./screens/Analyzing";
import Capture, { type Photo } from "./screens/Capture";
import Landing from "./screens/Landing";
import Problem, { type ProblemInfo } from "./screens/Problem";
import RedFlag from "./screens/RedFlag";
import Result from "./screens/Result";
import type { AnalyzeResponse } from "./types";

type Step = "landing" | "capture" | "redflag" | "analyzing" | "result" | "problem";

export default function App() {
  const { t } = useTranslation();
  const [step, setStep] = useState<Step>("landing");
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [redFlag, setRedFlag] = useState<boolean | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url); }, [photo]);

  const run = useCallback(async (blob: Blob, flag: boolean | null) => {
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setStep("analyzing");
    try {
      const res = await analyze(blob, flag, ctl.signal);
      if (ctl.signal.aborted) return;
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
    } catch (e) {
      if (ctl.signal.aborted) return;
      const kind = e instanceof ApiError ? e.kind : "server";
      setProblem({ kind, retry: kind === "network" || kind === "timeout" || kind === "server" || kind === "rate_limited", });
      setStep("problem");
    }
  }, []);

  const retake = () => { setPhoto(null); setResult(null); setProblem(null); setStep("capture"); };
  const startOver = () => { abort.current?.abort(); setPhoto(null); setResult(null); setProblem(null); setRedFlag(null); setStep("landing"); };

  return (
    <div className="mx-auto min-h-screen max-w-xl px-4 pb-10 pt-4">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:rounded focus:bg-white focus:p-2">Skip to content</a>
      <header className="mb-6 flex items-center gap-2 border-b border-calm-100 pb-3">
        <span aria-hidden className="text-2xl">🦷</span>
        <span className="text-lg font-bold text-calm-800">{t("app.name")}</span>
      </header>
      <DisclaimerBanner />
      <main id="main">
        {step === "landing" && <Landing onStart={() => setStep("capture")} />}
        {step === "capture" && (
          <Capture photo={photo} onPhoto={setPhoto} onUse={() => setStep("redflag")} onRetake={() => setPhoto(null)} />
        )}
        {step === "redflag" && <RedFlag onAnswer={(v) => { setRedFlag(v); void run(photo!.blob, v); }} />}
        {step === "analyzing" && <Analyzing onCancel={() => setStep("redflag")} />}
        {step === "result" && result && photo && (
          <Result res={result} photoUrl={photo.url} redFlag={redFlag === true} onStartOver={startOver} />
        )}
        {step === "problem" && problem && (
          <Problem info={problem} redFlag={redFlag === true} onRetry={() => void run(photo!.blob, redFlag)} onRetake={retake} onStartOver={startOver} />
        )}
      </main>
      {(step === "landing" || step === "capture" || step === "redflag" || step === "analyzing") && <Footer />}
    </div>
  );
}
