"""Seeds a DEV golden set from the original dataset's held-out TEST split, so the gate can be exercised before real
dentist-labelled phone photos exist.

What it is not: the labels come from the dataset, not a dentist, and these are not phone photos. A result on this set says
nothing about phone photos. It goes in its own folder (ml/golden-dev) so it can never mix into the real, add-only golden set.
Use it with GOLDEN_DIR=ml/golden-dev.

Held out from RETRAINING (the test split is never trained or validated on, same seeded split as ml/retrain.py, with
near-duplicates removed first). It is NOT proven held out from the ORIGINAL champion: the notebook used a different split
(scikit-learn, unsorted file order), so some of these images may have been in the champion's training data. That can inflate
the champion's score and bias a champion-versus-challenger comparison toward the champion. Use it to exercise the gate, not to
judge models."""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml import golden
from ml.data import HASH_T
from ml.model import load_checkpoint
from ml.retrain import load_original

NOTE = ("DEV SET: sampled from the original Kaggle dataset's retraining test split. Labels come from the dataset, not a dentist, "
        "these are not phone photos, and some images may have been in the original champion's training data. "
        "For exercising the gate only, never for judging models.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-root", type=Path, default=Path("ANN data"))
    ap.add_argument("--checkpoint", type=Path, default=Path("ml/artifacts/mobilenetv2_dental.pt"))
    ap.add_argument("--out", type=Path, default=Path("ml/golden-dev"))
    ap.add_argument("--per-class", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42, help="must match the retraining seed so the test split is the same")
    a = ap.parse_args()

    classes, img = load_checkpoint(a.checkpoint)[1], load_checkpoint(a.checkpoint)[2]
    data = load_original(a.data_root, img, HASH_T, a.seed, with_paths=True)
    labels, paths = data["test"][1], data["paths"]["test"]
    rng = np.random.RandomState(a.seed)
    chosen = []
    for c in classes:
        idx = [i for i, lab in enumerate(labels) if lab == c]
        pick = sorted(rng.choice(idx, size=min(a.per_class, len(idx)), replace=False))
        chosen += [(Path(paths[i]), str(c)) for i in pick]
        print(f"{c:14} {len(pick):3} of {len(idx)} held-out")
    doc = golden.extend(chosen, set(classes), NOTE, a.out)
    print(f"golden v{doc['version']} written to {a.out}: {len(doc['items'])} images")
    print(f"verify: {golden.verify(a.out)['version']}  |  use with GOLDEN_DIR={a.out}")


if __name__ == "__main__":
    main()
