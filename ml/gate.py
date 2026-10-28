"""The gate: scores a challenger and the champion on the frozen golden set and says whether the challenger earned a promotion.

A challenger must beat the champion's macro-F1 on golden photos, and no class's recall may drop by more than
MAX_RECALL_DROP. With fewer than GATE_MINIMUM golden images the gate can only recommend, never pass: a person decides.
The gate never promotes anything. It writes a report and a verdict."""
import json
from pathlib import Path

import numpy as np
import torch
from sqlmodel import Session

from backend.app.db import ModelVersion
from ml import golden as golden_set
from ml.model import load_checkpoint, read_temperature
from ml.preprocess import open_image, to_tensor

REPORT_DIR = Path(__file__).parent / "reports"
MAX_RECALL_DROP = 0.05
BINS = 10


def predict(ckpt: Path, files: list[tuple[Path, str]]) -> tuple[np.ndarray, list[str]]:
    """Softmax probabilities for each image, using exactly the serving preprocessing."""
    model, classes, size = load_checkpoint(ckpt)
    temperature = read_temperature(ckpt)             # the same calibration the API applies, so confidences match what users see
    out = []
    with torch.no_grad():
        for path, _ in files:
            out.append(torch.softmax(model(to_tensor(open_image(Path(path).read_bytes()), size)) / temperature, 1)[0].numpy())
    return (np.stack(out) if out else np.empty((0, len(classes)))), classes


def metrics(probs: np.ndarray, model_classes: list[str], truth: list[str]) -> dict:
    """Per-class precision, recall and specificity, macro-F1, confusion matrix and a confidence histogram.
    A golden label the model has no class for (for example healthy on the old model) counts as always missed."""
    labels = sorted(set(model_classes) | set(truth))
    idx = {c: i for i, c in enumerate(labels)}
    pred = [model_classes[int(i)] for i in probs.argmax(1)] if len(probs) else []
    cm = np.zeros((len(labels), len(labels)), dtype=int)
    for t, p in zip(truth, pred, strict=True):
        cm[idx[t], idx[p]] += 1
    n = int(cm.sum())
    per = {}
    for c, i in idx.items():
        tp, fn = int(cm[i, i]), int(cm[i].sum() - cm[i, i])
        fp = int(cm[:, i].sum() - cm[i, i])
        tn = n - tp - fn - fp
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else None
        per[c] = {"precision": round(prec, 4), "recall": None if rec is None else round(rec, 4),
                  "specificity": round(tn / (tn + fp), 4) if tn + fp else None, "support": tp + fn,
                  "f1": round(2 * prec * rec / (prec + rec), 4) if rec is not None and prec + rec else 0.0}
    scored = [c for c in labels if per[c]["support"] > 0]
    conf = probs.max(1) if len(probs) else np.array([])
    ok = np.array([t == p for t, p in zip(truth, pred, strict=True)], dtype=bool)
    edges = np.linspace(0, 1, BINS + 1)
    hist = lambda v: np.histogram(v, bins=edges)[0].tolist()
    return {"n": n, "labels": labels, "per_class": per,
            "macro_f1": round(float(np.mean([per[c]["f1"] for c in scored])), 4) if scored else 0.0,
            "accuracy": round(float(ok.mean()), 4) if n else 0.0, "confusion": cm.tolist(),
            "confidence_hist": {"bins": [round(e, 1) for e in edges.tolist()], "all": hist(conf), "correct": hist(conf[ok]), "wrong": hist(conf[~ok])}}


def compare(champion: dict, challenger: dict, n_golden: int, max_recall_drop: float = MAX_RECALL_DROP,
            minimum: int = golden_set.GATE_MINIMUM, dev_set: bool = False) -> dict:
    checks = []
    gain = challenger["macro_f1"] - champion["macro_f1"]
    checks.append({"name": "macro_f1_beats_champion", "ok": gain > 0,
                   "detail": f"challenger {challenger['macro_f1']:.3f} vs champion {champion['macro_f1']:.3f}"})
    worst = ("", 0.0)
    for c, ch in challenger["per_class"].items():
        co = champion["per_class"].get(c)
        if ch["support"] == 0 or co is None or co["recall"] is None or ch["recall"] is None:
            continue
        drop = co["recall"] - ch["recall"]
        if drop > worst[1]:
            worst = (c, drop)
    checks.append({"name": "no_class_recall_drop", "ok": worst[1] <= max_recall_drop,
                   "detail": f"largest drop {worst[1]:.3f}" + (f" ({worst[0]})" if worst[0] else "") + f", allowed {max_recall_drop:.3f}"})
    if n_golden == 0:
        verdict = "no_data"
    elif not all(c["ok"] for c in checks):
        verdict = "reject"
    elif n_golden < minimum:
        verdict = "recommend"          # looks better, but too few golden photos to trust: a person must decide
    elif dev_set:
        verdict = "recommend"          # a dev set is not evidence: it can show the gate working, never earn a pass
    else:
        verdict = "pass"
    return {"verdict": verdict, "checks": checks, "n_golden": n_golden, "minimum_for_pass": minimum, "macro_f1_gain": round(gain, 4), "dev_set": dev_set}


def _bar(n: int, top: int) -> str:
    return "#" * (round(30 * n / top) if top else 0)


def report_markdown(version_id: str, champion_id: str, champ: dict, chall: dict, comp: dict, golden_note: str | None = None, per_source: dict | None = None) -> str:
    L = [f"# Gate report: {version_id}", "", f"Champion: `{champion_id}`. Golden photos: {comp['n_golden']} (a pass needs {comp['minimum_for_pass']}).", "",
         f"**Verdict: {comp['verdict']}**", ""]
    if golden_note:
        L += [f"Golden set note: {golden_note}", ""]
    if comp["verdict"] == "recommend" and comp.get("dev_set"):
        L += ["The challenger meets the checks, but the golden set is a DEV set (not dentist-labelled, not phone photos), so the gate cannot pass it. Promotion is your decision.", ""]
    elif comp["verdict"] == "recommend":
        L += ["The challenger looks better, but there are too few golden photos for the gate to pass it. Promotion is your decision.", ""]
    if comp["verdict"] == "no_data":
        L += ["There are no golden photos, so nothing could be measured.", ""]
    L += ["## Checks", ""] + [f"- {'PASS' if c['ok'] else 'FAIL'} {c['name']}: {c['detail']}" for c in comp["checks"]]
    L += ["", "## Per class (champion / challenger)", "", "| class | support | precision | recall | specificity | F1 |", "|---|---|---|---|---|---|"]
    f = lambda v: "n/a" if v is None else f"{v:.2f}"
    for c in chall["labels"]:
        a, b = champ["per_class"].get(c), chall["per_class"][c]
        cells = " | ".join(f"{f(a[k]) if a else 'n/a'} / {f(b[k])}" for k in ("precision", "recall", "specificity", "f1"))
        L.append(f"| {c} | {b['support']} | {cells} |")
    L += ["", f"Macro-F1: {champ['macro_f1']:.3f} / {chall['macro_f1']:.3f}. Accuracy: {champ['accuracy']:.3f} / {chall['accuracy']:.3f}.", "",
          "## Challenger confusion matrix (rows true, columns predicted)", "", "| | " + " | ".join(chall["labels"]) + " |", "|---|" + "---|" * len(chall["labels"])]
    L += [f"| **{lab}** | " + " | ".join(str(v) for v in row) + " |" for lab, row in zip(chall["labels"], chall["confusion"], strict=True)]
    h = chall["confidence_hist"]
    L += ["", "## Challenger confidence histogram (correct / wrong)", "", "```"]
    top = max(h["all"] + [1])
    for i, (ok, bad) in enumerate(zip(h["correct"], h["wrong"], strict=True)):
        L.append(f"{h['bins'][i]:.1f}-{h['bins'][i + 1]:.1f}  {_bar(ok + bad, top):30} {ok}/{bad}")
    L += ["```", "", "Softmax confidence is not a calibrated probability.", ""]
    if per_source:
        L += ["## Held-out photos from each training dataset (challenger)", "",
              "Each dataset's own held-out test photos, scored separately. A dataset that scores far below the others, or whose photos",
              "are all answered with one class, is a sign the model learned that dataset's look instead of the finding.", "",
              "| dataset | photos | accuracy | recall per class | answered as (share of its photos) |", "|---|---|---|---|---|"]
        for name, r in per_source.items():
            rec = ", ".join(f"{c} {v:.2f}" for c, v in r["recall"].items())
            ans = ", ".join(f"{c} {v:.0%}" for c, v in r["answered_as"].items() if v > 0)
            L.append(f"| {name} | {r['n']} | {r['accuracy']:.2f} | {rec} | {ans} |")
        L.append("")
    return "\n".join(L)


def run_gate(session: Session, version_id: str, champion_ckpt: Path, champion_id: str, golden_root: Path = golden_set.ROOT,
             out_dir: Path = REPORT_DIR, max_recall_drop: float = MAX_RECALL_DROP) -> dict:
    row = session.get(ModelVersion, version_id)
    if row is None:
        raise ValueError(f"unknown version {version_id!r}")
    files = golden_set.files(golden_root) if golden_set.versions(golden_root) else []
    truth = [lab for _, lab in files]
    champ_p, champ_classes = predict(Path(champion_ckpt), files)
    chall_p, chall_classes = predict(Path(row.artifact_path), files)
    champ, chall = metrics(champ_p, champ_classes, truth), metrics(chall_p, chall_classes, truth)
    g = golden_set.load(golden_root)
    comp = compare(champ, chall, len(files), max_recall_drop, dev_set=str(g.get("note") or "").startswith("DEV SET"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {"version": version_id, "champion": champion_id, "golden_version": g["version"], "golden_note": g.get("note"), "golden_dir": str(golden_root),
           "champion_metrics": champ, "challenger_metrics": chall, "comparison": comp}
    (out_dir / f"{version_id}.json").write_text(json.dumps(doc, indent=1))
    per_source = None
    run_file = Path(row.artifact_path).parent / "run.json"
    if run_file.is_file():
        per_source = ((json.loads(run_file.read_text()).get("test_report") or {}).get("per_source")) or None
    (out_dir / f"{version_id}.md").write_text(report_markdown(version_id, champion_id, champ, chall, comp, g.get("note"), per_source))
    row.metrics, row.gate_verdict = json.dumps({"golden": doc["comparison"], "macro_f1": chall["macro_f1"], "champion_macro_f1": champ["macro_f1"]}), comp["verdict"]
    if comp["verdict"] == "reject" and row.status == "challenger":
        row.status = "rejected"
    session.add(row)
    session.commit()
    return doc


if __name__ == "__main__":
    import argparse

    from backend.app.config import Settings
    from backend.app.db import make_engine, migrate
    from ml.registry import champion, ensure_baseline

    ap = argparse.ArgumentParser(description="Score a challenger against the champion on the golden set")
    ap.add_argument("version")
    ap.add_argument("--max-recall-drop", type=float, default=MAX_RECALL_DROP)
    a = ap.parse_args()
    cfg = Settings()
    migrate(cfg.database_url)
    with Session(make_engine(cfg.database_url)) as s:
        ensure_baseline(s, cfg)
        champ = champion(s)
        d = run_gate(s, a.version, Path(champ.artifact_path), champ.id, max_recall_drop=a.max_recall_drop)
    print(f"{a.version}: {d['comparison']['verdict']} (report in ml/reports/{a.version}.md)")
