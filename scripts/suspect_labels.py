"""Finds dataset photos whose label two models both disagree with, and writes a sheet a person can review.

It never changes a label. It writes ml/reports/suspect_labels.html (look at it) and suspect_labels.csv (fill in the `decision`
column with the right class, or `keep`). Near-identical copies are shown once with a count. Photos stay on this machine."""
import argparse
import csv
import html
from pathlib import Path

import numpy as np

from ml.data import GROUP_T, group_ids, load_files, scan_dataset
from ml.gate import predict

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ml" / "reports"
FOCUS = {"calculus", "gingivitis"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", default=str(ROOT / "ANN data"))
    ap.add_argument("--champion", default=str(ROOT / "ml/artifacts/mobilenetv2_dental.pt"))
    ap.add_argument("--challenger", required=True, help="path to the challenger model.pt")
    ap.add_argument("--min-conf", type=float, default=0.5, help="how sure a model must be of its other class to count")
    a = ap.parse_args()

    rows = [(p, c) for p, c in scan_dataset(Path(a.data_root)) if c in FOCUS]
    ok, _, H = load_files([p for p, _ in rows], 224)
    rows = [rows[i] for i in ok]
    gid = group_ids(H, GROUP_T)
    print(f"{len(rows)} photos in {len(set(gid.tolist()))} distinct pictures")

    preds = []
    for ckpt in (a.champion, a.challenger):
        probs, classes = predict(Path(ckpt), rows)
        preds.append((probs, classes))

    out = []
    for g in np.unique(gid):
        members = np.where(gid == g)[0]
        i = int(members[0])
        label = rows[i][1]
        verdict = []
        for probs, classes in preds:
            k = int(probs[i].argmax())
            verdict.append((classes[k], float(probs[i][k]), float(probs[i][classes.index(label)])))
        if all(c != label and conf >= a.min_conf for c, conf, _ in verdict):
            out.append({"group": int(g), "path": rows[i][0], "label": label, "n": len(members),
                        "champion": verdict[0], "challenger": verdict[1], "labels_in_group": sorted({rows[m][1] for m in members})})
    out.sort(key=lambda r: -(r["champion"][1] + r["challenger"][1]))

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "suspect_labels.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "path", "labelled_as", "copies", "champion_says", "challenger_says", "decision"])
        for r in out:
            w.writerow([r["group"], r["path"], r["label"], r["n"], r["champion"][0], r["challenger"][0], ""])
    cards = "".join(
        f'<figure><img loading="lazy" src="{Path(r["path"]).as_uri()}"><figcaption><b>labelled {r["label"]}</b> ({r["n"]} copies)<br>'
        f'champion: {r["champion"][0]} {r["champion"][1]:.0%}<br>challenger: {r["challenger"][0]} {r["challenger"][1]:.0%}<br>'
        f'<small>#{r["group"]} {html.escape(Path(r["path"]).name)}</small></figcaption></figure>' for r in out)
    (OUT / "suspect_labels.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Suspect labels</title><style>body{font:14px system-ui;margin:16px}"
        "main{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}figure{margin:0;border:1px solid #888;padding:6px}"
        "img{width:100%;height:200px;object-fit:cover}</style>"
        f"<h1>Suspect labels ({len(out)} distinct pictures)</h1><p>Both models disagree with the dataset label. Not a diagnosis, "
        f"and the models can be the ones that are wrong. Fill the decision column in suspect_labels.csv.</p><main>{cards}</main>")
    by = {}
    for r in out:
        by[(r["label"], r["champion"][0])] = by.get((r["label"], r["champion"][0]), 0) + 1
    print(f"{len(out)} suspect pictures; (labelled, models say): {by}")
    print(f"wrote {OUT / 'suspect_labels.html'}")


if __name__ == "__main__":
    main()
