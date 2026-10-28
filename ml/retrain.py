"""Retrain: fine-tune from the champion (or train from ImageNet weights) on the original dataset plus approved new photos,
and produce a CHALLENGER.

It never promotes anything. It can add classes (for example healthy): the label list is stored in the checkpoint and the
classifier head is remapped so every class the champion already knew keeps its learned weights. Runs are seeded, and each
one records the id of every kept photo it used (in the checkpoint and in run.json), so a later deletion can be traced."""
import json
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import torch
from sqlmodel import Session, select
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision.transforms import v2

from backend.app.config import Settings
from backend.app.db import Consent, Contribution, Manifest, ModelVersion, utcnow
from backend.app.storage import Storage
from ml.data import (
    GROUP_T,
    LEAK_T,
    group_split,
    grouped_by_source,
    leak_mask_by_source,
    load_files,
    prepare_bytes,
    scan_dataset,
)
from ml.datasets import DEFAULT_CONFIG, load_config, scan_sources
from ml.labels import merged_classes, trainable_labels
from ml.model import MobileNetClassifier
from ml.preprocess import MEAN, STD

VERBOSE = bool(os.environ.get("RETRAIN_VERBOSE"))        # print one line per epoch (the CLI turns this on)
AUG = v2.Compose([v2.RandomHorizontalFlip(), v2.RandomRotation(15), v2.ColorJitter(0.3, 0.3, 0.2, 0.02)])      # as in the notebook


def macro_f1(y: np.ndarray, p: np.ndarray) -> float:
    """Macro-F1 over the classes that appear in the truth (numpy only: no scikit-learn dependency)."""
    scores = []
    for c in np.unique(y):
        tp = int(((p == c) & (y == c)).sum())
        fp, fn = int(((p == c) & (y != c)).sum()), int(((p != c) & (y == c)).sum())
        scores.append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    return float(np.mean(scores)) if scores else 0.0


def stratified_split(labels: np.ndarray, test_size: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Seeded split that keeps each class's share, so a rare class is never missing from a side."""
    rng = np.random.RandomState(seed)
    train, test = [], []
    for c in sorted(set(labels)):
        idx = np.where(labels == c)[0]
        idx = idx[rng.permutation(len(idx))]
        n_test = min(max(1, round(len(idx) * test_size)), len(idx) - 1) if len(idx) > 1 else 0
        test += idx[:n_test].tolist()
        train += idx[n_test:].tolist()
    return np.array(sorted(train)), np.array(sorted(test))


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def device() -> torch.device:
    return torch.device("cuda" if torch.cuda.is_available() else "mps" if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available() else "cpu")


def expand_head(state: dict, old_classes: list[str], new_classes: list[str]) -> MobileNetClassifier:
    """A model with `new_classes` outputs that keeps the champion's weights, with each old class's row moved to its new place."""
    model = MobileNetClassifier(len(new_classes), pretrained=False)
    rest = {k: v for k, v in state.items() if not k.startswith("head.3.")}
    model.load_state_dict(rest, strict=False)
    with torch.no_grad():
        for i, c in enumerate(old_classes):
            j = new_classes.index(c)
            model.head[3].weight[j] = state["head.3.weight"][i]
            model.head[3].bias[j] = state["head.3.bias"][i]
    return model


LOOK_ALIKE_PAIR = {"calculus", "gingivitis"}      # the two findings that genuinely share photos (tartar with inflamed gums)


def load_original(data_root: Path, img: int, seed: int, with_paths: bool = False, group_t: int = GROUP_T, leak_t: int = LEAK_T,
                  keep_look_alike_pairs: bool = False, tagged_rows: list[tuple[str, str, str]] | None = None, no_dedupe: set[str] | None = None):
    """The original dataset with the corrected cleaning protocol. Returns pixels and labels for train, val and test, plus "stats".

    1. Copies of the same picture are grouped tightly (group_t bits), so look-alike photos are never chained into one blob.
    2. A group whose members carry different labels (one picture filed under two classes) is dropped: it is ambiguous.
    3. Every other image is kept, all copies of a group together (the notebook kept one image per group and discarded the rest).
    4. Whole groups are split into train, validation and test, keeping each class's share.
    5. Anything in train or validation within leak_t bits of a held-out image is removed from training, so no look-alike of a
       held-out image is ever trained on. This replaces merging with a loose threshold, which is what swallowed 17% of the data.
    With keep_look_alike_pairs, a dropped group whose members are filed only as calculus and gingivitis is added back to TRAIN
    (never validation or test) under each of its filed labels, after the same look-alike check against held-out images. The model then
    learns that such a picture is about half one and half the other, instead of never seeing these pictures at all.
    With with_paths, also returns the file path of every image per split (how a held-out sample is drawn without touching training)."""
    tagged = tagged_rows if tagged_rows is not None else [(p, c, "original") for p, c in scan_dataset(data_root)]
    rows = [(p, c) for p, c, _ in tagged]
    ok, arr, H = load_files([p for p, _ in rows], img)
    labels = np.array([str(rows[i][1]) for i in ok])
    source = np.array([tagged[i][2] for i in ok])
    no_dedupe = no_dedupe or set()
    gid, conflict = grouped_by_source(H, labels, source, no_dedupe, group_t)
    keep = np.where(~conflict)[0]
    sp = group_split(labels[keep], gid[keep], 0.15, 0.15, seed)
    tr, va, te = (keep[sp[k]] for k in ("train", "val", "test"))
    va_leak = leak_mask_by_source(H, va, te, source, no_dedupe, leak_t)
    va = va[~va_leak]
    tr_leak = leak_mask_by_source(H, tr, np.concatenate([va, te]), source, no_dedupe, leak_t)
    tr = tr[~tr_leak]
    pairs_added = 0
    if keep_look_alike_pairs:
        pair = np.zeros(len(labels), dtype=bool)
        for g in np.unique(gid[conflict]):
            members = gid == g
            if set(labels[members]) <= LOOK_ALIKE_PAIR:
                pair |= members
        pair_idx = np.where(pair)[0]
        pair_idx = pair_idx[~leak_mask_by_source(H, pair_idx, np.concatenate([va, te]), source, no_dedupe, leak_t)]
        pairs_added = len(pair_idx)
        tr = np.concatenate([tr, pair_idx])
    stats = {"look_alike_pair_images_added_to_train": pairs_added, "raw_images": len(labels), "dropped_as_label_conflict": int(conflict.sum()), "kept_images": len(keep),
             "dropped_as_look_alikes_of_held_out": {"train": int(tr_leak.sum()), "val": int(va_leak.sum())},
             "distinct_groups_per_class": {str(c): len(np.unique(gid[keep][labels[keep] == c])) for c in sorted(set(labels))},
             "images_per_split": {k: {str(c): int((labels[v] == c).sum()) for c in sorted(set(labels))} for k, v in (("train", tr), ("val", va), ("test", te))}}
    out = {k: (arr[v], labels[v]) for k, v in (("train", tr), ("val", va), ("test", te))}
    out["sources"] = {k: source[v] for k, v in (("train", tr), ("val", va), ("test", te))}
    stats["images_per_dataset"] = {k: {str(n): int((source[v] == n).sum()) for n in sorted(set(source))} for k, v in (("train", tr), ("val", va), ("test", te))}
    out["stats"] = stats
    if with_paths:
        out["paths"] = {k: [rows[ok[i]][0] for i in v] for k, v in (("train", tr), ("val", va), ("test", te))}
        out["indices"] = {"train": tr, "val": va, "test": te, "ok": np.array(ok)}
        out["hashes"], out["all_labels"] = H, labels          # positions line up with the indices above (used by scripts/compare_champion.py)
    del arr
    return out


def load_manifest_images(session: Session, storage: Storage, manifest: dict, img: int) -> tuple[dict, dict[str, list[str]]]:
    """Pixels and labels per split, plus the ids actually used. A photo deleted since the manifest was built is skipped."""
    out = {"train": ([], []), "val": ([], [])}
    used: dict[str, list[str]] = {"train": [], "val": []}
    for item in manifest["items"]:
        row = session.get(Contribution, item["id"])
        if row is None:
            continue                                     # deleted since the manifest was built: it is simply not used
        prepared = prepare_bytes(storage.get(row.storage_key), img)
        if prepared is not None:
            out[item["split"]][0].append(prepared[0])
            out[item["split"]][1].append(item["label"])
            used[item["split"]].append(item["id"])
    return {k: (np.stack(a) if a else np.empty((0, img, img, 3), np.uint8), np.array(b)) for k, (a, b) in out.items()}, used


class Pixels(Dataset):
    def __init__(self, x: np.ndarray, y: np.ndarray, train: bool):
        self.x, self.y, self.train = torch.from_numpy(x).permute(0, 3, 1, 2).contiguous(), torch.from_numpy(y).long(), train

    def __len__(self) -> int:
        return len(self.y)

    def __getitem__(self, i: int):
        x = AUG(self.x[i]) if self.train else self.x[i]
        return (x.float() / 255 - MEAN[0]) / STD[0], self.y[i]


def _epoch(model, loader, criterion, dev, opt=None) -> tuple[float, float]:
    model.train(opt is not None)
    preds, ys, total = [], [], 0.0
    with torch.set_grad_enabled(opt is not None):
        for xb, yb in loader:
            xb, yb = xb.to(dev), yb.to(dev)
            out = model(xb)
            loss = criterion(out, yb)
            if opt is not None:
                opt.zero_grad()
                loss.backward()
                opt.step()
            total += loss.item() * len(yb)
            preds.append(out.argmax(1).cpu())
            ys.append(yb.cpu())
    p, y = torch.cat(preds).numpy(), torch.cat(ys).numpy()
    return total / max(len(y), 1), macro_f1(y, p)


@torch.no_grad()
def predict_logits(model, x: np.ndarray, dev: torch.device, batch: int = 64) -> np.ndarray:
    model.eval().to(dev)
    out = []
    for i in range(0, len(x), batch):
        xb = (torch.from_numpy(x[i:i + batch]).permute(0, 3, 1, 2).float() / 255 - MEAN[0]) / STD[0]
        out.append(model(xb.to(dev)).cpu())
    return torch.cat(out).numpy() if out else np.empty((0, 0))


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)


def fit_temperature(logits: np.ndarray, y: np.ndarray) -> float:
    """The temperature that minimises the validation log-loss. Dividing logits by it (T above 1) softens over-confident
    answers without changing which class wins. 1.0 when there is nothing to fit."""
    if len(y) < 10:
        return 1.0
    best, best_nll = 1.0, float("inf")
    for t in np.arange(0.5, 8.01, 0.05):
        nll = -float(np.log(np.clip(_softmax(logits / t)[np.arange(len(y)), y], 1e-12, 1)).mean())
        if nll < best_nll:
            best, best_nll = float(round(t, 2)), nll
    return best


def calibration(logits: np.ndarray, y: np.ndarray, t: float = 1.0) -> dict:
    """Log-loss, expected calibration error (10 bins) and how confident the model is when it is right and when it is wrong."""
    if len(y) == 0:
        return {}
    p = _softmax(logits / t)
    conf, hit = p.max(1), p.argmax(1) == y
    ece = 0.0
    for lo in np.linspace(0, 0.9, 10):
        m = (conf > lo) & (conf <= lo + 0.1 + (1e-9 if lo > 0.85 else 0))
        if m.any():
            ece += m.mean() * abs(conf[m].mean() - hit[m].mean())
    return {"nll": round(-float(np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1)).mean()), 4), "ece": round(float(ece), 4),
            "mean_confidence_when_right": round(float(conf[hit].mean()), 4) if hit.any() else None,
            "mean_confidence_when_wrong": round(float(conf[~hit].mean()), 4) if (~hit).any() else None}


def per_source_report(logits: np.ndarray, y: np.ndarray, source: np.ndarray, classes: list[str]) -> dict:
    """Scores each dataset's own held-out photos separately: accuracy, recall for the classes it has, and how its photos were answered."""
    pred, out = logits.argmax(1), {}
    for name in sorted(set(source.tolist())):
        m = source == name
        if not m.any():
            continue
        out[name] = {"n": int(m.sum()), "accuracy": round(float((pred[m] == y[m]).mean()), 4),
                     "recall": {classes[c]: round(float((pred[m & (y == c)] == c).mean()), 4) for c in sorted(set(y[m].tolist()))},
                     "answered_as": {classes[c]: round(float((pred[m] == c).mean()), 4) for c in range(len(classes))}}
    return out


def evaluation_report(logits: np.ndarray, y: np.ndarray, classes: list[str], t: float = 1.0) -> dict:
    """Per-class precision, recall and F1, macro-F1, accuracy, confusion matrix and calibration."""
    pred = logits.argmax(1) if len(y) else np.array([], dtype=int)
    per = {}
    for i, c in enumerate(classes):
        tp, fp, fn = int(((pred == i) & (y == i)).sum()), int(((pred == i) & (y != i)).sum()), int(((pred != i) & (y == i)).sum())
        per[c] = {"support": tp + fn, "precision": round(tp / (tp + fp), 4) if tp + fp else None,
                  "recall": round(tp / (tp + fn), 4) if tp + fn else None, "f1": round(2 * tp / (2 * tp + fp + fn), 4) if tp + fp + fn else None}
    cm = np.zeros((len(classes), len(classes)), dtype=int)
    for a, b in zip(y, pred, strict=True):
        cm[a, b] += 1
    return {"n": len(y), "macro_f1": round(macro_f1(y, pred), 4), "accuracy": round(float((pred == y).mean()), 4) if len(y) else None,
            "per_class": per, "confusion": cm.tolist(), "calibration": calibration(logits, y, t)}


def _fit(model, train_dl, val_dl, criterion, dev, params, epochs: int, lr: float, patience: int, stage: str):
    """Trains with early stopping on validation macro-F1 and returns the best weights, the best score and the epoch history."""
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=1e-4)
    best_f1, best, bad, history = -1.0, None, 0, []
    for ep in range(1, epochs + 1):
        tl, _ = _epoch(model, train_dl, criterion, dev, opt)
        vl, vf = _epoch(model, val_dl, criterion, dev)
        history.append({"stage": stage, "epoch": ep, "train_loss": round(tl, 4), "val_loss": round(vl, 4), "val_macro_f1": round(vf, 4)})
        if VERBOSE:
            print(f"{stage} epoch {ep:02d}/{epochs} train loss {tl:.3f} | val loss {vl:.3f} macro-F1 {vf:.3f}", flush=True)
        if vf > best_f1:
            best_f1, bad, best = vf, 0, {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    return best, best_f1, history


def retrain(session: Session, storage: Storage, cfg: Settings, manifest: dict, data_root: Path, base_ckpt: Path | None, base_version: str,
            epochs: int = 8, lr: float = 1e-4, batch: int = 32, patience: int = 4, seed: int = 42, dev: torch.device | None = None,
            *, init: str = "champion", head_epochs: int = 0, head_lr: float = 1e-3, pretrained: bool = True, img_size: int = 224,
            keep_look_alike_pairs: bool = False, tagged_rows: list[tuple[str, str, str]] | None = None, datasets_summary: dict | None = None,
            no_dedupe: set[str] | None = None) -> str:
    """Trains one challenger and registers it. Returns its version id.

    init="champion": fine-tune from base_ckpt (the default). init="imagenet": start from ImageNet weights with a fresh head and
    train in the notebook's two stages (head_epochs with the backbone frozen at head_lr, then everything at lr), which needs no
    champion and so gives an evaluation that is not coloured by the champion's training history."""
    from ml.registry import register_challenger, version_dir

    seed_everything(seed)
    dev = dev or device()
    if init == "champion":
        ck = torch.load(base_ckpt, map_location="cpu")
        old_classes, img = list(ck["classes"]), int(ck["img_size"])
    else:
        ck, old_classes, img = None, [], img_size
    orig = load_original(Path(data_root or "."), img, seed, keep_look_alike_pairs=keep_look_alike_pairs, tagged_rows=tagged_rows, no_dedupe=no_dedupe)
    empty = (np.empty((0, img, img, 3), np.uint8), np.array([], dtype=str))
    new, used_ids = load_manifest_images(session, storage, manifest, img) if manifest else ({"train": empty, "val": empty}, {"train": [], "val": []})
    labels_used = {str(x) for x in (*orig["train"][1], *orig["val"][1], *orig["test"][1], *new["train"][1], *new["val"][1])}   # plain str: numpy strings do not survive a safe torch.load
    classes = merged_classes(old_classes, labels_used)
    if init == "champion" and not {str(x) for x in orig["train"][1]} <= set(old_classes):
        raise ValueError("the original dataset has a label the champion does not know")
    cls = {c: i for i, c in enumerate(classes)}
    enc = lambda y: np.array([cls[v] for v in y], dtype=np.int64)
    xtr = np.concatenate([orig["train"][0], new["train"][0]])
    ytr = enc(np.concatenate([orig["train"][1], new["train"][1]]))
    xva = np.concatenate([orig["val"][0], new["val"][0]])
    yva = enc(np.concatenate([orig["val"][1], new["val"][1]]))

    model = (expand_head(ck["state_dict"], old_classes, classes) if init == "champion" else MobileNetClassifier(len(classes), pretrained=pretrained)).to(dev)
    counts = np.bincount(ytr, minlength=len(classes))
    weights = np.where(counts > 0, len(ytr) / (len(classes) * np.maximum(counts, 1)), 1.0)          # inverse frequency, as in the notebook
    criterion = nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32).to(dev))
    g = torch.Generator().manual_seed(seed)
    train_dl = DataLoader(Pixels(xtr, ytr, True), batch_size=batch, shuffle=True, generator=g)
    val_dl = DataLoader(Pixels(xva, yva, False), batch_size=batch)

    t0, history, best, best_f1 = time.time(), [], None, -1.0
    if head_epochs > 0:                                                       # stage one: only the new head learns
        model.freeze_backbone(True)
        best, best_f1, h = _fit(model, train_dl, val_dl, criterion, dev, [p for p in model.parameters() if p.requires_grad], head_epochs, head_lr, patience, "head")
        history += h
        model.load_state_dict(best)
        model.freeze_backbone(False)
    best2, best_f1_2, h = _fit(model, train_dl, val_dl, criterion, dev, list(model.parameters()), epochs, lr, patience, "all")
    history += h
    best, best_f1 = (best2, best_f1_2) if best2 is not None else (best, best_f1)
    model.load_state_dict(best)

    # calibration: fit one temperature on the validation set, then report on the untouched test set
    val_logits = predict_logits(model, xva, dev)
    temperature = fit_temperature(val_logits, yva)
    test_report = None
    if len(orig["test"][1]):
        test_logits = predict_logits(model, orig["test"][0], dev)
        ytest = enc(orig["test"][1])
        test_report = {**evaluation_report(test_logits, ytest, classes, temperature), "calibration_before": calibration(test_logits, ytest, 1.0),
                       "per_source": per_source_report(test_logits, ytest, orig["sources"]["test"], classes)}

    stamp = datetime.now(UTC).strftime("%Y%m%d")
    mid = manifest["id"] if manifest else "none"
    stem = "mobilenetv2-imagenet" if init == "imagenet" else (Path(base_ckpt).parent.name if Path(base_ckpt).name == "model.pt" else Path(base_ckpt).stem)
    vid = f"{stem}-r{stamp}-{mid[:6]}"
    n = 1
    while version_dir(cfg, vid).exists() or session.get(ModelVersion, vid):
        n += 1
        vid = f"{vid.rsplit('-v', 1)[0]}-v{n}"
    out = version_dir(cfg, vid)
    out.mkdir(parents=True, exist_ok=True)
    ids = used_ids
    meta = {"version": vid, "base_version": base_version, "init": init, "manifest_id": mid, "seed": seed, "epochs_run": len(history), "lr": lr,
            "head_epochs": head_epochs, "classes": classes, "added_classes": sorted(set(classes) - set(old_classes)) if init == "champion" else [],
            "created_at": utcnow().isoformat(), "kept_photo_ids": ids, "original_counts": {k: len(orig[k][1]) for k in ("train", "val", "test")},
            "data_protocol": orig["stats"], "datasets": datasets_summary, "kept_photo_counts": {k: len(v) for k, v in ids.items()}, "temperature": temperature,
            "best_val_macro_f1": round(best_f1, 4), "original_test_macro_f1": None if test_report is None else test_report["macro_f1"],
            "test_report": test_report, "history": history, "seconds": round(time.time() - t0)}
    torch.save({"state_dict": best, "classes": classes, "img_size": img, "temperature": temperature, "meta": meta}, out / "model.pt")
    (out / "run.json").write_text(json.dumps(meta, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    register_challenger(session, vid, out / "model.pt", classes, mid if manifest else None, base_version,
                        notes=f"init={init}; added classes: {meta['added_classes'] or 'none'}; temperature {temperature}")
    return vid


def new_reviewed_count(session: Session, storage: Storage, trainable: set[str]) -> int:
    """Reviewed, consented, existing photos that no earlier training run has seen."""
    used: set[str] = set()
    for m in session.exec(select(Manifest)):
        used |= set(json.loads(m.image_ids))
    withdrawn = {c.id for c in session.exec(select(Consent).where(Consent.withdrawn_at.is_not(None)))}      # type: ignore[union-attr]
    return sum(1 for r in session.exec(select(Contribution).where(Contribution.status == "reviewed"))
               if r.id not in used and r.consent_id not in withdrawn and r.final_label in trainable and storage.exists(r.storage_key))


def retrain_due(session: Session, storage: Storage, cfg: Settings, trainable: set[str], now=None) -> dict:
    """Due when enough new reviewed photos have piled up, or when a month has passed since the last model and there is
    anything new at all. Whichever comes first. Due only means a challenger may be trained, never that anything ships."""
    now = now or utcnow()
    n = new_reviewed_count(session, storage, trainable)
    last = max((v.created_at for v in session.exec(select(ModelVersion))), default=None)
    age_days = (now - last).days if last else None
    by_count = n >= cfg.retrain_min_new
    by_age = n > 0 and (age_days is None or age_days >= cfg.retrain_max_age_days)
    return {"due": by_count or by_age, "new_reviewed": n, "days_since_last_model": age_days,
            "reason": "enough new photos" if by_count else "monthly" if by_age else None}


if __name__ == "__main__":
    import argparse

    from backend.app.db import make_engine, migrate
    from backend.app.storage import make_storage
    from ml import build_manifest, gate
    from ml.registry import champion, ensure_baseline

    ap = argparse.ArgumentParser(description="Train a challenger. It is never promoted automatically.")
    ap.add_argument("--data-root", type=Path, help="the original oral-diseases dataset folder (one dataset)")
    ap.add_argument("--datasets", type=Path, nargs="?", const=DEFAULT_CONFIG, help="train on the datasets listed in a config file instead (default ml/datasets.json)")
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--from-imagenet", action="store_true", help="train from ImageNet weights in two stages instead of fine-tuning the champion")
    ap.add_argument("--head-epochs", type=int, default=0, help="stage one with the backbone frozen (the notebook used 5)")
    ap.add_argument("--keep-look-alike-pairs", action="store_true", help="train on pictures filed as both calculus and gingivitis (train split only)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--if-due", action="store_true", help="exit quietly unless enough new photos or a month has passed")
    ap.add_argument("--no-gate", action="store_true", help="skip scoring the challenger on the golden set")
    a = ap.parse_args()
    if bool(a.data_root) == bool(a.datasets):
        ap.error("give exactly one of --data-root or --datasets")
    tagged, summary, no_dedupe = None, None, set()
    if a.datasets:
        sources = load_config(a.datasets)
        no_dedupe = {x.name for x in sources if x.enabled and not x.dedupe}
        tagged, summary = scan_sources(sources, a.seed)
        print(json.dumps(summary, indent=1))
    cfg = Settings()
    migrate(cfg.database_url)
    store = make_storage(cfg.storage_backend, cfg.storage_dir, cfg.s3_bucket, cfg.s3_endpoint_url, cfg.s3_region, cfg.s3_kms_key_id)
    with Session(make_engine(cfg.database_url)) as s:
        base = ensure_baseline(s, cfg)
        champ = champion(s) or base
        trainable = trainable_labels(json.loads(champ.classes))
        due = retrain_due(s, store, cfg, trainable)
        print(f"due={due['due']} new_reviewed={due['new_reviewed']} reason={due['reason']}")
        if a.if_due and not due["due"]:
            raise SystemExit(0)
        man = build_manifest.build_manifest(s, store, trainable, seed=a.seed)
        if a.from_imagenet:
            vid = retrain(s, store, cfg, man, a.data_root, None, "imagenet", a.epochs, a.lr, patience=6, seed=a.seed, init="imagenet", head_epochs=a.head_epochs, keep_look_alike_pairs=a.keep_look_alike_pairs, tagged_rows=tagged, datasets_summary=summary, no_dedupe=no_dedupe)
        else:
            vid = retrain(s, store, cfg, man, a.data_root, Path(champ.artifact_path), champ.id, a.epochs, a.lr, seed=a.seed, keep_look_alike_pairs=a.keep_look_alike_pairs, tagged_rows=tagged, datasets_summary=summary, no_dedupe=no_dedupe)
        print(f"challenger {vid} trained on manifest {man['id']} ({len(man['items'])} kept photos)")
        if not a.no_gate:
            d = gate.run_gate(s, vid, Path(champ.artifact_path), champ.id, max_recall_drop=cfg.gate_max_recall_drop)
            print(f"gate verdict: {d['comparison']['verdict']} (ml/reports/{vid}.md). Promotion is yours: python -m ml.registry promote {vid}")
