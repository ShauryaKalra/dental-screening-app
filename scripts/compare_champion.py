"""Compare a challenger with the current champion, fairly, on held-out photos from the original dataset.

    python scripts/compare_champion.py <challenger checkpoint> [--champion ml/artifacts/mobilenetv2_dental.pt]

Both models are scored on the SAME test split (the corrected protocol's, which no model in the comparison trained on if it was
trained with this protocol). One caveat is built in: the current champion was trained with the notebook's protocol, so some
test images may have been in ITS training data, which flatters it. To control for that, both are also scored on the images the
champion can never have seen: the ones the notebook threw away as label conflicts. If the challenger wins on that set too, the
win is not an accident of who trained on what.

It prints per-class recall, macro-F1, how often each class is mistaken for another, and how confident each model is when it is
wrong. It changes nothing and promotes nothing."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.data import HASH_T, group_ids
from ml.model import load_checkpoint, read_temperature
from ml.retrain import device, evaluation_report, load_original, predict_logits


def old_protocol_unseen(H: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """True for images the notebook's protocol dropped as label conflicts (single-link at 6 bits): the champion never trained on them."""
    gid = group_ids(H, HASH_T)
    bad = [g for g in np.unique(gid) if len(set(labels[gid == g])) > 1]
    return np.isin(gid, bad)


def score(ckpt: Path, x: np.ndarray, y_names: np.ndarray, subset: np.ndarray | None = None) -> dict:
    model, classes, _ = load_checkpoint(ckpt)
    t = read_temperature(ckpt)
    cls = {c: i for i, c in enumerate(classes)}
    known = np.array([n in cls for n in y_names])
    # a true label the model has no class for counts as always wrong, so the two models stay comparable
    labels = sorted(set(classes) | set(y_names))
    logits = predict_logits(model, x, device())
    full = np.full((len(x), len(labels)), -1e9)
    for i, c in enumerate(classes):
        full[:, labels.index(c)] = logits[:, i]
    y = np.array([labels.index(n) for n in y_names])
    sel = np.ones(len(x), dtype=bool) if subset is None else subset
    rep = evaluation_report(full[sel] if sel.any() else full[:0], y[sel], labels, t)
    rep["labels"], rep["temperature"], rep["unknown_labels"] = labels, t, int((~known[sel]).sum())
    return rep


def table(name: str, a: dict, b: dict) -> str:
    L = [f"### {name}", "", f"{a['n']} images. Macro-F1: champion {a['macro_f1']:.3f}, challenger {b['macro_f1']:.3f}. Accuracy: {a['accuracy']:.3f} / {b['accuracy']:.3f}.", "",
         "| class | images | champion recall | challenger recall | challenger precision |", "|---|---|---|---|---|"]
    for c in b["labels"]:
        ca, cb = a["per_class"][c], b["per_class"][c]
        if cb["support"]:
            f = lambda v: "n/a" if v is None else f"{v:.3f}"
            L.append(f"| {c} | {cb['support']} | {f(ca['recall'])} | {f(cb['recall'])} | {f(cb['precision'])} |")
    ka, kb = a["calibration"], b["calibration"]
    L.append("")
    L.append(f"Confidence when WRONG (lower is more honest): champion {ka.get('mean_confidence_when_wrong')}, challenger {kb.get('mean_confidence_when_wrong')}. "
             f"Expected calibration error: {ka.get('ece')} / {kb.get('ece')}.")
    L.append("")
    return "\n".join(L)


def mistaken_for(rep: dict, true_class: str) -> dict[str, int]:
    labels = rep["labels"]
    row = rep["confusion"][labels.index(true_class)]
    return {labels[j]: v for j, v in enumerate(row) if v and labels[j] != true_class}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("challenger", type=Path)
    ap.add_argument("--champion", type=Path, default=Path("ml/artifacts/mobilenetv2_dental.pt"))
    ap.add_argument("--data-root", type=Path, default=Path("ANN data"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--json", type=Path, help="also write the numbers here")
    a = ap.parse_args()

    img = load_checkpoint(a.challenger)[2]
    d = load_original(a.data_root, img, a.seed, with_paths=True)
    x, y = d["test"]
    unseen_all = old_protocol_unseen(d["hashes"], d["all_labels"])
    unseen = unseen_all[d["indices"]["test"]]
    print(f"test images: {len(y)}; of those, never seen by the champion (dropped by the notebook as label conflicts): {int(unseen.sum())}\n")

    results = {}
    out = []
    for name, subset in (("All held-out test images", None), ("Only images the champion cannot have trained on", unseen)):
        if subset is not None and not subset.any():
            continue
        ra, rb = score(a.champion, x, y, subset), score(a.challenger, x, y, subset)
        results[name] = {"champion": ra, "challenger": rb}
        out.append(table(name, ra, rb))
        cal = [c for c in rb["labels"] if c == "calculus"]
        if cal and rb["per_class"]["calculus"]["support"]:
            out.append(f"Calculus photos mistaken for something else: champion {mistaken_for(ra, 'calculus')}, challenger {mistaken_for(rb, 'calculus')}\n")
    print("\n".join(out))
    if a.json:
        a.json.write_text(json.dumps(results, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


if __name__ == "__main__":
    main()
