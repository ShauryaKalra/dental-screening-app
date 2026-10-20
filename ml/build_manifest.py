"""Builds the training manifest: which kept photos a retrain may use, and how they are split.

A photo gets in only if all of these hold: reviewers agreed on a trainable label, its consent is not withdrawn, it was not
deleted, and its file still exists. Photos are grouped so near-duplicates and photos from the same contributor (same consent)
always land on the same side of the train and validation split. Anything that looks like a golden-set image is left out.
The manifest holds random ids only, so it stays valid, and auditable, after a photo is deleted."""
import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sqlmodel import Session, select

from backend.app.db import Consent, Contribution, Manifest, Tombstone
from backend.app.storage import Storage
from ml import golden as golden_set
from ml.data import HASH_T, group_ids, min_hamming, prepare_bytes

MANIFEST_DIR = Path(__file__).parent / "manifests"


def eligible(session: Session, storage: Storage, trainable: set[str]) -> tuple[list[Contribution], list[dict], int]:
    """(usable rows, exclusions with reasons, count of photos not yet reviewed)."""
    deleted = {t.contribution_id for t in session.exec(select(Tombstone))}
    withdrawn = {c.id for c in session.exec(select(Consent).where(Consent.withdrawn_at.is_not(None)))}   # type: ignore[union-attr]
    usable, excluded = [], []
    for r in session.exec(select(Contribution).where(Contribution.status == "reviewed").order_by(Contribution.id)):
        if r.id in deleted:
            excluded.append({"id": r.id, "reason": "deleted"})
        elif r.consent_id in withdrawn:
            excluded.append({"id": r.id, "reason": "consent_withdrawn"})
        elif r.final_label not in trainable:
            excluded.append({"id": r.id, "reason": "label_not_trainable"})
        elif not storage.exists(r.storage_key):
            excluded.append({"id": r.id, "reason": "file_missing"})
        else:
            usable.append(r)
    unreviewed = len(session.exec(select(Contribution).where(Contribution.status != "reviewed")).all())
    return usable, excluded, unreviewed


def split_groups(groups: list[str], sizes: dict[str, int], val_fraction: float, seed: int) -> set[str]:
    """Whole groups go to validation, never part of a group. Always leaves at least one group for training."""
    ordered = sorted(groups)
    rng = np.random.RandomState(seed)
    order = [ordered[i] for i in rng.permutation(len(ordered))]
    total, target, val, count = sum(sizes.values()), val_fraction * sum(sizes.values()), set(), 0
    for g in order:
        if count >= target or len(val) >= len(order) - 1 or total < 2:
            break
        val.add(g)
        count += sizes[g]
    return val


def build_manifest(session: Session, storage: Storage, trainable: set[str], out_dir: Path = MANIFEST_DIR, golden_root: Path = golden_set.ROOT,
                   img_size: int = 224, seed: int = 42, val_fraction: float = 0.15, hash_t: int = HASH_T) -> dict:
    usable, excluded, unreviewed = eligible(session, storage, trainable)
    loaded: list[tuple[Contribution, np.ndarray]] = []
    for r in usable:
        prepared = prepare_bytes(storage.get(r.storage_key), img_size)
        if prepared is None:
            excluded.append({"id": r.id, "reason": "unreadable"})
        else:
            loaded.append((r, prepared[1]))

    golden_info = {"version": 0, "hash": None}
    if loaded and golden_set.versions(golden_root):
        g = golden_set.verify(golden_root)
        golden_info = {"version": g["version"], "hash": g["hash"]}
        near = min_hamming(np.stack([h for _, h in loaded]), golden_set.hashes(golden_root, img_size)[:, 0]).min(axis=1) <= hash_t
        for (r, _), bad in zip(loaded, near, strict=True):
            if bad:
                excluded.append({"id": r.id, "reason": "near_golden"})
        loaded = [x for x, bad in zip(loaded, near, strict=True) if not bad]

    items = []
    if loaded:
        H = np.stack([h for _, h in loaded])
        by_contributor = defaultdict(list)
        for i, (r, _) in enumerate(loaded):
            by_contributor[r.consent_id].append(i)
        links = [(idx[0], j) for idx in by_contributor.values() for j in idx[1:]]       # same contributor, same group
        gid = group_ids(H, hash_t, links)
        labels_in_group = defaultdict(set)
        for (r, _), g in zip(loaded, gid, strict=True):
            labels_in_group[g].add(r.final_label)
        kept = []
        for (r, _), g in zip(loaded, gid, strict=True):
            if len(labels_in_group[g]) > 1:
                excluded.append({"id": r.id, "reason": "label_conflict"})       # the same picture, two different labels
            else:
                kept.append((r, g))
        name = {g: min(r.id for r, gg in kept if gg == g) for g in {g for _, g in kept}}
        sizes = defaultdict(int)
        for _, g in kept:
            sizes[name[g]] += 1
        val = split_groups(list(sizes), sizes, val_fraction, seed)
        items = sorted(({"id": r.id, "label": r.final_label, "group": name[g], "split": "val" if name[g] in val else "train"}
                        for r, g in kept), key=lambda i: i["id"])

    config = {"seed": seed, "val_fraction": val_fraction, "hash_t": hash_t, "img_size": img_size, "golden": golden_info,
              "excluded": dict(sorted(_count(excluded).items())), "skipped_unreviewed": unreviewed}
    mid = hashlib.sha256(json.dumps({"items": items, "config": config}, sort_keys=True).encode()).hexdigest()[:16]
    doc = {"id": mid, "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "config": config, "items": items,
           "excluded": sorted(excluded, key=lambda e: e["id"])}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"manifest-{mid}.json"
    path.write_text(json.dumps(doc, indent=1))
    if session.get(Manifest, mid) is None:
        session.add(Manifest(id=mid, path=str(path), n_images=len(items), image_ids=json.dumps([i["id"] for i in items]), config=json.dumps(config)))
        session.commit()
    return doc


def _count(excluded: list[dict]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for e in excluded:
        out[e["reason"]] += 1
    return out


if __name__ == "__main__":
    from backend.app.config import Settings
    from backend.app.db import make_engine, migrate
    from backend.app.storage import make_storage
    from ml.labels import trainable_labels
    from ml.registry import active_classes

    cfg = Settings()
    migrate(cfg.database_url)
    store = make_storage(cfg.storage_backend, cfg.storage_dir, cfg.s3_bucket, cfg.s3_endpoint_url, cfg.s3_region, cfg.s3_kms_key_id)
    with Session(make_engine(cfg.database_url)) as s:
        d = build_manifest(s, store, trainable_labels(active_classes(cfg)))
    print(f"manifest {d['id']}: {len(d['items'])} images, excluded {d['config']['excluded']}, unreviewed {d['config']['skipped_unreviewed']}")
