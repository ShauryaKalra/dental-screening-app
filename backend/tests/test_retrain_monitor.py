"""Retraining (added classes, seeds, recorded ids, due logic) and monitoring (aggregates, drift)."""
import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest
import torch
from sqlmodel import Session, select

from backend import app as _app  # noqa: F401
from backend.app import monitor
from backend.app.config import Settings
from backend.app.contributions import delete_by_code, new_deletion_code
from backend.app.db import (
    Contribution,
    Manifest,
    ModelVersion,
    MonitorCount,
    make_engine,
    migrate,
    utcnow,
)
from backend.app.storage import LocalStorage
from ml.build_manifest import build_manifest
from ml.labels import trainable_labels
from ml.model import MobileNetClassifier, load_checkpoint
from ml.registry import ensure_baseline
from ml.retrain import expand_head, macro_f1, retrain, retrain_due, stratified_split

from .loop_helpers import (
    distinct_image,
    make_consent,
    make_contribution,
    tiny_checkpoint,
    withdraw,
    write_dataset,
)

CLASSES = ["calculus", "caries", "discoloration", "gingivitis", "ulcer"]


@pytest.fixture
def rig(tmp_path):
    cfg = Settings(database_url=f"sqlite:///{tmp_path / 'r.db'}", registry_dir=tmp_path / "registry", storage_dir=tmp_path / "photos",
                   model_path=tiny_checkpoint(tmp_path / "base" / "tiny.pt", CLASSES), model_version="base-v1")
    migrate(cfg.database_url)
    storage = LocalStorage(tmp_path / "photos")
    data = write_dataset(tmp_path / "data", CLASSES, per_class=12, size=64)
    with Session(make_engine(cfg.database_url)) as s:
        ensure_baseline(s, cfg)
        yield s, cfg, storage, data, tmp_path


def add_reviewed(s, storage, n, label="healthy", start=0, consent=None):
    return [make_contribution(s, storage, consent or make_consent(s), distinct_image(5000 + start + k, 96), label) for k in range(n)]


def manifest_for(s, storage, tmp, **kw):
    return build_manifest(s, storage, trainable_labels(CLASSES), out_dir=tmp / "manifests", golden_root=tmp / "golden", img_size=64, **kw)


def train(s, cfg, storage, data, tmp, manifest, **kw):
    kw.setdefault("epochs", 1)
    return retrain(s, storage, cfg, manifest, data, cfg.model_path, "base-v1", batch=16, dev=torch.device("cpu"), **kw)


# helpers

def test_stratified_split_keeps_every_class_on_both_sides_and_is_seeded():
    y = np.array(["a"] * 20 + ["b"] * 10 + ["c"] * 3)
    tr, te = stratified_split(y, 0.2, seed=3)
    assert set(y[tr]) == set(y[te]) == {"a", "b", "c"} and set(tr).isdisjoint(te) and len(tr) + len(te) == 33
    tr2, te2 = stratified_split(y, 0.2, seed=3)
    assert (tr == tr2).all() and (te == te2).all()
    assert not (stratified_split(y, 0.2, seed=4)[1] == te).all()


def test_macro_f1():
    y = np.array([0, 0, 1, 1, 2])
    assert macro_f1(y, y) == 1.0
    assert macro_f1(y, np.array([0, 0, 1, 1, 0])) == pytest.approx((0.8 + 1.0 + 0.0) / 3)


# adding a class keeps what the model already knew

def test_expand_head_keeps_each_old_class_where_it_moves_to():
    torch.manual_seed(0)
    old = MobileNetClassifier(5, pretrained=False).eval()
    new_classes = sorted([*CLASSES, "healthy", "not_a_teeth_photo"])
    new = expand_head(old.state_dict(), CLASSES, new_classes).eval()
    x = torch.randn(2, 3, 64, 64)
    with torch.no_grad():
        a, b = old(x), new(x)
    for i, c in enumerate(CLASSES):
        assert torch.allclose(a[:, i], b[:, new_classes.index(c)], atol=1e-5), c      # a class that moved still gives the same score
    assert b.shape[1] == 7 and CLASSES.index("ulcer") == 4 and new_classes.index("ulcer") == 6        # ulcer moved from slot 4 to 6, and its weights moved with it


# retraining

def test_retrain_adds_the_healthy_class_and_records_exactly_which_photos_it_used(rig):
    s, cfg, storage, data, tmp = rig
    ids = add_reviewed(s, storage, 8, "healthy") + add_reviewed(s, storage, 4, "caries", start=100)
    man = manifest_for(s, storage, tmp)
    vid = train(s, cfg, storage, data, tmp, man)
    ck_path = Path(cfg.registry_dir) / "versions" / vid / "model.pt"
    model, classes, size = load_checkpoint(ck_path)                                   # loads through the same code the API uses
    assert classes == sorted([*CLASSES, "healthy"]) and size == 64 and model.head[3].out_features == 6
    assert all(type(c) is str for c in classes)                                       # plain strings, so the safe loader accepts the file
    meta = torch.load(ck_path, map_location="cpu")["meta"]
    run = json.loads((ck_path.parent / "run.json").read_text())
    used = set(meta["kept_photo_ids"]["train"]) | set(meta["kept_photo_ids"]["val"])
    assert used == set(ids) == {i["id"] for i in man["items"]} and meta["kept_photo_ids"] == run["kept_photo_ids"]
    assert meta["manifest_id"] == man["id"] and meta["added_classes"] == ["healthy"] and meta["seed"] == 42 and meta["base_version"] == "base-v1"
    assert meta["original_counts"]["train"] > 0 and meta["classes"] == classes
    row = s.get(ModelVersion, vid)
    assert row.status == "challenger" and row.manifest_id == man["id"] and json.loads(row.classes) == classes and row.base_version == "base-v1"
    assert row.gate_verdict is None                                                   # training never promotes or even gates by itself
    assert [r.status for r in s.exec(select(ModelVersion).where(ModelVersion.status == "champion"))] == ["champion"]


def test_retrain_is_seeded(rig):
    s, cfg, storage, data, tmp = rig
    add_reviewed(s, storage, 6, "healthy")
    man = manifest_for(s, storage, tmp)
    a = train(s, cfg, storage, data, tmp, man, seed=7)
    b = train(s, cfg, storage, data, tmp, man, seed=7)
    c = train(s, cfg, storage, data, tmp, man, seed=8)
    load = lambda v: torch.load(Path(cfg.registry_dir) / "versions" / v / "model.pt", map_location="cpu")["state_dict"]
    sa, sb, sc = load(a), load(b), load(c)
    assert a != b                                                                     # separate versions
    assert all(torch.allclose(sa[k].float(), sb[k].float(), atol=1e-4) for k in sa)
    assert any(not torch.allclose(sa[k].float(), sc[k].float(), atol=1e-4) for k in sa)


def test_a_photo_deleted_after_the_manifest_was_built_is_not_trained_on(rig):
    s, cfg, storage, data, tmp = rig
    keep = add_reviewed(s, storage, 5, "healthy")
    doomed = make_consent(s)
    gone = make_contribution(s, storage, doomed, distinct_image(9999, 96), "healthy")
    code = new_deletion_code()
    from backend.app.contributions import hash_code
    row = s.get(Contribution, gone)
    row.code_hash = hash_code(code)
    s.add(row)
    s.commit()
    man = manifest_for(s, storage, tmp)
    assert gone in {i["id"] for i in man["items"]}                                    # it was in the manifest...
    assert delete_by_code(s, storage, code) == 1                                      # ...then its owner withdrew
    vid = train(s, cfg, storage, data, tmp, man)
    meta = torch.load(Path(cfg.registry_dir) / "versions" / vid / "model.pt", map_location="cpu")["meta"]
    used = set(meta["kept_photo_ids"]["train"]) | set(meta["kept_photo_ids"]["val"])
    assert gone not in used and used == set(keep)


def test_a_manifest_built_after_withdrawal_leaves_the_photo_out(rig):
    s, _, storage, _, tmp = rig
    add_reviewed(s, storage, 4, "healthy")
    c = make_consent(s)
    add_reviewed(s, storage, 3, "healthy", start=50, consent=c)
    withdraw(s, c)
    assert len(manifest_for(s, storage, tmp)["items"]) == 4


def test_unreviewed_photos_and_the_models_own_guesses_are_never_trained_on(rig):
    s, cfg, storage, data, tmp = rig
    c = make_consent(s)
    for k in range(5):
        make_contribution(s, storage, c, distinct_image(7000 + k, 96), None, status="pending")        # the model's guess is stored, but unreviewed
    man = manifest_for(s, storage, tmp)
    assert man["items"] == [] and man["config"]["skipped_unreviewed"] == 5
    vid = train(s, cfg, storage, data, tmp, man)
    meta = torch.load(Path(cfg.registry_dir) / "versions" / vid / "model.pt", map_location="cpu")["meta"]
    assert meta["kept_photo_ids"] == {"train": [], "val": []} and meta["added_classes"] == []


def test_training_refuses_a_dataset_label_the_champion_does_not_know(rig):
    s, cfg, storage, data, tmp = rig
    other = tiny_checkpoint(tmp / "base" / "narrow.pt", ["caries", "ulcer"])
    with pytest.raises(ValueError, match="does not know"):
        retrain(s, storage, cfg, None, data, other, "narrow", epochs=1, batch=16, dev=torch.device("cpu"))


# when a retrain is due

def due(s, cfg, storage, now=None):
    return retrain_due(s, storage, cfg, trainable_labels(CLASSES), now=now)


def test_retrain_is_due_after_enough_new_reviewed_photos(rig):
    s, cfg, storage, _, _ = rig
    cfg = Settings(**{**cfg.__dict__, "retrain_min_new": 5})
    add_reviewed(s, storage, 4)
    assert due(s, cfg, storage) == {"due": False, "new_reviewed": 4, "days_since_last_model": 0, "reason": None}
    add_reviewed(s, storage, 1, start=40)
    d = due(s, cfg, storage)
    assert d["due"] and d["reason"] == "enough new photos" and d["new_reviewed"] == 5


def test_retrain_is_due_monthly_but_only_if_there_is_anything_new(rig):
    s, cfg, storage, _, _ = rig
    later = utcnow() + timedelta(days=31)
    assert due(s, cfg, storage, now=later)["due"] is False                            # a month passed, nothing new: nothing to learn from
    add_reviewed(s, storage, 1)
    d = due(s, cfg, storage, now=later)
    assert d["due"] and d["reason"] == "monthly"
    assert due(s, cfg, storage, now=utcnow() + timedelta(days=29))["due"] is False


def test_photos_already_used_or_withdrawn_or_unreviewed_do_not_count_as_new(rig):
    s, cfg, storage, data, tmp = rig
    cfg = Settings(**{**cfg.__dict__, "retrain_min_new": 3})
    add_reviewed(s, storage, 3)
    assert due(s, cfg, storage)["due"]
    train(s, cfg, storage, data, tmp, manifest_for(s, storage, tmp))                  # a run now uses all three
    assert due(s, cfg, storage)["new_reviewed"] == 0
    c = make_consent(s)
    add_reviewed(s, storage, 2, start=60, consent=c)
    withdraw(s, c)
    make_contribution(s, storage, make_consent(s), distinct_image(8888, 96), None, status="pending")
    assert due(s, cfg, storage)["new_reviewed"] == 0


# monitoring: aggregates only

def test_record_counts_by_version_day_outcome_class_and_confidence(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate(url)
    with Session(make_engine(url)) as s:
        for _ in range(3):
            monitor.record(s, "v1", "ok", "caries", 0.93)
        monitor.record(s, "v1", "ok", "caries", 0.65)
        monitor.record(s, "v1", "inconclusive", "ulcer", 0.41)
        monitor.record(s, "v1", "poor_quality", None, None)
        monitor.record(s, "v2", "ok", "calculus", 0.99)
        rows = s.exec(select(MonitorCount)).all()
        assert sum(r.count for r in rows) == 7 and len(rows) == 5                     # counters, not one row per request
        sm = monitor.summarise(s, "v1")
        assert sm["total"] == 6 and sm["outcomes"] == {"ok": 4, "inconclusive": 1, "poor_quality": 1}
        assert sm["class_mix"] == {"caries": 1.0} and sm["inconclusive_rate"] == round(1 / 6, 4)
        assert sm["confidence_hist"][9] == 3 and sm["confidence_hist"][6] == 1 and sm["confidence_hist"][4] == 1
        assert monitor.summarise(s, "v2")["total"] == 1 and monitor.versions_seen(s) == ["v1", "v2"]
        assert monitor.summarise(s)["total"] == 7                                     # all versions together


def seed_window(s, version, day, mix: dict[str, int], inconclusive=0, conf=0.85):
    for label, n in mix.items():
        for _ in range(n):
            monitor.record(s, version, "ok", label, conf, now=day)
    for _ in range(inconclusive):
        monitor.record(s, version, "inconclusive", "caries", 0.4, now=day)


def test_drift_is_flagged_when_the_class_mix_moves(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    migrate(url)
    now = utcnow()
    with Session(make_engine(url)) as s:
        seed_window(s, "v1", now - timedelta(days=15), {"caries": 60, "calculus": 40})
        seed_window(s, "v1", now - timedelta(days=2), {"caries": 20, "calculus": 20, "ulcer": 60})
        d = monitor.drift(s, "v1", threshold=0.15, now=now)
        assert d["enough_data"] and d["class_mix_distance"] == pytest.approx(0.6, abs=0.01)
        assert [f["kind"] for f in d["flags"]] == ["class_mix"]


def test_a_steady_mix_is_not_flagged(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    migrate(url)
    now = utcnow()
    with Session(make_engine(url)) as s:
        seed_window(s, "v1", now - timedelta(days=15), {"caries": 60, "calculus": 40})
        seed_window(s, "v1", now - timedelta(days=2), {"caries": 58, "calculus": 42})
        d = monitor.drift(s, "v1", now=now)
        assert d["enough_data"] and d["flags"] == []


def test_a_jump_in_the_inconclusive_rate_and_a_fall_in_confidence_are_flagged(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    migrate(url)
    now = utcnow()
    with Session(make_engine(url)) as s:
        seed_window(s, "v1", now - timedelta(days=15), {"caries": 100}, inconclusive=5, conf=0.95)
        seed_window(s, "v1", now - timedelta(days=2), {"caries": 60}, inconclusive=40, conf=0.55)
        kinds = {f["kind"] for f in monitor.drift(s, "v1", now=now)["flags"]}
        assert kinds == {"inconclusive_rate", "mean_confidence"}


def test_too_little_data_never_raises_a_flag(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    migrate(url)
    now = utcnow()
    with Session(make_engine(url)) as s:
        seed_window(s, "v1", now - timedelta(days=15), {"caries": 100})
        seed_window(s, "v1", now - timedelta(days=2), {"ulcer": monitor.MIN_SAMPLES - 1})      # a dramatic shift, but only 49 analyses
        d = monitor.drift(s, "v1", now=now)
        assert d["enough_data"] is False and d["flags"] == []


def test_drift_is_judged_per_model_version(tmp_path):
    url = f"sqlite:///{tmp_path / 'd.db'}"
    migrate(url)
    now = utcnow()
    with Session(make_engine(url)) as s:
        seed_window(s, "v1", now - timedelta(days=15), {"caries": 100})
        seed_window(s, "v2", now - timedelta(days=2), {"ulcer": 100})                    # a new version legitimately differs
        assert monitor.drift(s, "v2", now=now)["enough_data"] is False
        assert monitor.drift(s, "v1", now=now)["enough_data"] is False


def test_the_check_names_model_versions_trained_on_photos_that_were_later_deleted(rig):
    s, cfg, storage, data, tmp = rig
    ids = add_reviewed(s, storage, 4)
    man = manifest_for(s, storage, tmp)
    vid = train(s, cfg, storage, data, tmp, man)
    assert monitor.stale_training_check(s) == []
    victim = s.get(Contribution, ids[0])
    code = new_deletion_code()
    from backend.app.contributions import hash_code
    victim.code_hash = hash_code(code)
    s.add(victim)
    s.commit()
    delete_by_code(s, storage, code)
    report = monitor.stale_training_check(s)
    assert report[0]["version"] == vid and report[0]["deleted_photos_in_training"] >= 1
    assert s.get(Manifest, man["id"]) is not None                                     # the manifest keeps ids only, which is what makes this audit possible
