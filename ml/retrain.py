"""Retrain: fine-tune from the champion on the original dataset plus approved new photos, and produce a CHALLENGER.

It never promotes anything. It can add classes (for example healthy): the label list is stored in the checkpoint and the
classifier head is remapped so every class the champion already knew keeps its learned weights. Runs are seeded, and each
one records the id of every kept photo it used (in the checkpoint and in run.json), so a later deletion can be traced."""
import json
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
from ml.data import HASH_T, group_ids, load_files, prepare_bytes, scan_dataset
from ml.labels import merged_classes, trainable_labels
from ml.model import MobileNetClassifier
from ml.preprocess import MEAN, STD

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


def load_original(data_root: Path, img: int, hash_t: int, seed: int, with_paths: bool = False):
    """The original dataset, cleaned like the notebook (near-duplicate groups, one image per group, conflicts dropped) and
    split the same way. Returns pixel arrays and labels for train, val and test (plus the file paths of each split under "paths"
    when asked, which is how a held-out sample can be drawn without ever touching training data)."""
    rows = scan_dataset(data_root)
    ok, arr, H = load_files([p for p, _ in rows], img)
    labels = np.array([rows[i][1] for i in ok])
    gid = group_ids(H, hash_t)
    conflict = {g for g in set(gid) if len(set(labels[gid == g])) > 1}
    seen, keep = set(), []
    for i, g in enumerate(gid):
        if g in conflict or g in seen:
            continue
        seen.add(g)
        keep.append(i)
    arr, labels = arr[keep], labels[keep]
    kept_paths = [rows[ok[i]][0] for i in keep]
    pos = np.arange(len(keep))
    tv_i, te_i = stratified_split(labels, 0.15, seed)
    tr_i, va_i = stratified_split(labels[tv_i], 0.15 / 0.85, seed)
    te, tr, va = pos[te_i], pos[tv_i][tr_i], pos[tv_i][va_i]
    out = {k: (arr[v], labels[v]) for k, v in (("train", tr), ("val", va), ("test", te))}
    if with_paths:
        out["paths"] = {k: [kept_paths[i] for i in v] for k, v in (("train", tr), ("val", va), ("test", te))}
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


def retrain(session: Session, storage: Storage, cfg: Settings, manifest: dict, data_root: Path, base_ckpt: Path, base_version: str,
            epochs: int = 8, lr: float = 1e-4, batch: int = 32, patience: int = 4, seed: int = 42, dev: torch.device | None = None) -> str:
    """Trains one challenger and registers it. Returns its version id."""
    from ml.registry import register_challenger, version_dir

    seed_everything(seed)
    dev = dev or device()
    ck = torch.load(base_ckpt, map_location="cpu")
    old_classes, img = list(ck["classes"]), int(ck["img_size"])
    orig = load_original(Path(data_root), img, manifest["config"]["hash_t"] if manifest else HASH_T, seed)
    new, used_ids = load_manifest_images(session, storage, manifest, img) if manifest else ({"train": ([], []), "val": ([], [])}, {"train": [], "val": []})
    labels_used = {str(x) for x in (*orig["train"][1], *new["train"][1], *new["val"][1])}      # plain str: numpy strings do not survive a safe torch.load
    classes = merged_classes(old_classes, labels_used)
    if not {str(x) for x in orig["train"][1]} <= set(old_classes):
        raise ValueError("the original dataset has a label the champion does not know")
    cls = {c: i for i, c in enumerate(classes)}
    enc = lambda y: np.array([cls[v] for v in y], dtype=np.int64)
    xtr = np.concatenate([orig["train"][0], new["train"][0]])
    ytr = enc(np.concatenate([orig["train"][1], new["train"][1]]))
    xva = np.concatenate([orig["val"][0], new["val"][0]])
    yva = enc(np.concatenate([orig["val"][1], new["val"][1]]))

    model = expand_head(ck["state_dict"], old_classes, classes).to(dev)
    counts = np.bincount(ytr, minlength=len(classes))
    weights = np.where(counts > 0, len(ytr) / (len(classes) * np.maximum(counts, 1)), 1.0)          # inverse frequency, as in the notebook
    criterion = nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32).to(dev))
    g = torch.Generator().manual_seed(seed)
    train_dl = DataLoader(Pixels(xtr, ytr, True), batch_size=batch, shuffle=True, generator=g)
    val_dl = DataLoader(Pixels(xva, yva, False), batch_size=batch)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)

    best_f1, best, bad, history, t0 = -1.0, None, 0, [], time.time()
    for ep in range(1, epochs + 1):
        tl, _ = _epoch(model, train_dl, criterion, dev, opt)
        vl, vf = _epoch(model, val_dl, criterion, dev)
        history.append({"epoch": ep, "train_loss": round(tl, 4), "val_loss": round(vl, 4), "val_macro_f1": round(vf, 4)})
        if vf > best_f1:
            best_f1, bad, best = vf, 0, {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    model.load_state_dict(best)

    test_f1 = None
    if len(orig["test"][1]):
        _, test_f1 = _epoch(model, DataLoader(Pixels(orig["test"][0], enc(orig["test"][1]), False), batch_size=batch), criterion, dev)

    stamp = datetime.now(UTC).strftime("%Y%m%d")
    mid = manifest["id"] if manifest else "none"
    vid = f"{Path(base_ckpt).parent.name if Path(base_ckpt).name == 'model.pt' else Path(base_ckpt).stem}-r{stamp}-{mid[:6]}"
    n = 1
    while version_dir(cfg, vid).exists() or session.get(ModelVersion, vid):
        n += 1
        vid = f"{vid.rsplit('-v', 1)[0]}-v{n}"
    out = version_dir(cfg, vid)
    out.mkdir(parents=True, exist_ok=True)
    ids = used_ids
    meta = {"version": vid, "base_version": base_version, "manifest_id": mid, "seed": seed, "epochs_run": len(history), "lr": lr,
            "classes": classes, "added_classes": sorted(set(classes) - set(old_classes)), "created_at": utcnow().isoformat(),
            "kept_photo_ids": ids, "original_counts": {k: len(v[1]) for k, v in orig.items()}, "kept_photo_counts": {k: len(v) for k, v in ids.items()},
            "best_val_macro_f1": round(best_f1, 4), "original_test_macro_f1": None if test_f1 is None else round(test_f1, 4),
            "history": history, "seconds": round(time.time() - t0)}
    torch.save({"state_dict": best, "classes": classes, "img_size": img, "meta": meta}, out / "model.pt")
    (out / "run.json").write_text(json.dumps(meta, indent=1))
    register_challenger(session, vid, out / "model.pt", classes, mid if manifest else None, base_version, notes=f"added classes: {meta['added_classes'] or 'none'}")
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
    ap.add_argument("--data-root", type=Path, required=True, help="the original oral-diseases dataset folder")
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--if-due", action="store_true", help="exit quietly unless enough new photos or a month has passed")
    ap.add_argument("--no-gate", action="store_true", help="skip scoring the challenger on the golden set")
    a = ap.parse_args()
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
        vid = retrain(s, store, cfg, man, a.data_root, Path(champ.artifact_path), champ.id, a.epochs, a.lr, seed=a.seed)
        print(f"challenger {vid} trained on manifest {man['id']} ({len(man['items'])} kept photos)")
        if not a.no_gate:
            d = gate.run_gate(s, vid, Path(champ.artifact_path), champ.id, max_recall_drop=cfg.gate_max_recall_drop)
            print(f"gate verdict: {d['comparison']['verdict']} (ml/reports/{vid}.md). Promotion is yours: python -m ml.registry promote {vid}")
