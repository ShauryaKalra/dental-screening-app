"""The gate blocks worse challengers and can only recommend on a small golden set; promotion is manual; rollback is one change."""
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.config import Settings
from backend.app.db import ModelVersion, make_engine, migrate
from backend.app.main import create_app
from ml import gate, golden
from ml.gate import compare, metrics
from ml.model import load_checkpoint
from ml.registry import (
    RegistryError,
    active_classes,
    champion,
    check_servable,
    ensure_baseline,
    promote,
    read_pointer,
    register_challenger,
    resolve_model,
    rollback,
    version_dir,
)
from ml.retrain import expand_head

from .conftest import make_jpeg
from .loop_helpers import distinct_image

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "ml/artifacts/mobilenetv2_dental.pt"


def settings(tmp_path, **kw):
    return Settings(database_url=f"sqlite:///{tmp_path / 'r.db'}", registry_dir=tmp_path / "registry", storage_dir=tmp_path / "photos",
                    rate_limit_per_min=10_000, min_confidence=0.0, min_margin=0.0, **kw)


@pytest.fixture
def reg(tmp_path):
    cfg = settings(tmp_path)
    migrate(cfg.database_url)
    with Session(make_engine(cfg.database_url)) as s:
        ensure_baseline(s, cfg)
        yield s, cfg, tmp_path


def forced_checkpoint(cfg, version_id: str, extra: list[str], favour: str | None = None) -> Path:
    """The baseline's weights with extra classes added. `favour` makes that class win every prediction."""
    ck = torch.load(BASELINE, map_location="cpu")
    classes = sorted({*ck["classes"], *extra})
    model = expand_head(ck["state_dict"], ck["classes"], classes)
    if favour:
        with torch.no_grad():
            model.head[3].bias[classes.index(favour)] = 60.0
    path = version_dir(cfg, version_id) / "model.pt"
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "classes": classes, "img_size": ck["img_size"]}, path)
    return path


# metrics and compare (pure)

def test_metrics_per_class_values():
    classes = ["a", "b", "c"]
    probs = np.array([[.9, .05, .05], [.8, .1, .1], [.1, .8, .1], [.2, .2, .6], [.1, .1, .8]])
    truth = ["a", "b", "b", "c", "c"]
    m = metrics(probs, classes, truth)
    assert m["n"] == 5 and m["accuracy"] == 0.8
    a, b, c = (m["per_class"][x] for x in classes)
    assert (a["precision"], a["recall"], a["support"]) == (0.5, 1.0, 1)
    assert (b["precision"], b["recall"]) == (1.0, 0.5)
    assert (c["precision"], c["recall"], c["specificity"]) == (1.0, 1.0, 1.0)
    assert a["specificity"] == 0.75                                               # one of four non-a photos was called a
    assert m["confusion"] == [[1, 0, 0], [1, 1, 0], [0, 0, 2]]
    assert abs(m["macro_f1"] - np.mean([a["f1"], b["f1"], c["f1"]])) < 1e-3
    h = m["confidence_hist"]
    assert sum(h["all"]) == 5 and sum(h["correct"]) == 4 and sum(h["wrong"]) == 1 and len(h["bins"]) == 11


def test_a_golden_label_the_model_has_no_class_for_is_always_missed():
    m = metrics(np.array([[.9, .1], [.8, .2]]), ["a", "b"], ["healthy", "a"])
    assert m["per_class"]["healthy"]["recall"] == 0.0 and m["per_class"]["healthy"]["support"] == 1
    assert "healthy" in m["labels"]


def synth(macro, recalls):
    return {"macro_f1": macro, "per_class": {c: {"recall": r, "support": 10} for c, r in recalls.items()}}


def test_gate_verdicts():
    champ = synth(0.70, {"a": 0.7, "b": 0.7})
    assert compare(champ, synth(0.60, {"a": 0.7, "b": 0.7}), 200)["verdict"] == "reject"          # worse challenger is blocked
    assert compare(champ, synth(0.70, {"a": 0.7, "b": 0.7}), 200)["verdict"] == "reject"          # a tie is not an improvement
    assert compare(champ, synth(0.80, {"a": 0.95, "b": 0.62}), 200)["verdict"] == "reject"        # b's recall fell by more than 0.05
    assert compare(champ, synth(0.80, {"a": 0.95, "b": 0.66}), 200)["verdict"] == "pass"          # a drop of 0.04 is allowed
    assert compare(champ, synth(0.80, {"a": 0.9, "b": 0.8}), 99)["verdict"] == "recommend"        # under 100 photos it can only recommend
    assert compare(champ, synth(0.80, {"a": 0.9, "b": 0.8}), 100)["verdict"] == "pass"
    assert compare(champ, synth(0.80, {"a": 0.9, "b": 0.8}), 0)["verdict"] == "no_data"
    assert compare(champ, synth(0.60, {"a": 0.9, "b": 0.8}), 50)["verdict"] == "reject"           # a small set cannot rescue a worse model
    assert compare(champ, synth(0.80, {"a": 0.9, "b": 0.8}), 500, max_recall_drop=0.0)["verdict"] == "pass"


def test_a_dev_golden_set_can_never_earn_a_pass():
    champ, chall = synth(0.70, {"a": 0.7, "b": 0.7}), synth(0.80, {"a": 0.9, "b": 0.8})
    assert compare(champ, chall, 500)["verdict"] == "pass"
    c = compare(champ, chall, 500, dev_set=True)
    assert c["verdict"] == "recommend" and c["dev_set"] is True
    assert compare(champ, synth(0.60, {"a": 0.9, "b": 0.8}), 500, dev_set=True)["verdict"] == "reject"      # but it can still reject


def test_recall_drop_allowance_is_configurable():
    champ = synth(0.70, {"a": 0.9})
    chall = synth(0.80, {"a": 0.8})
    assert compare(champ, chall, 200, max_recall_drop=0.05)["verdict"] == "reject"
    assert compare(champ, chall, 200, max_recall_drop=0.15)["verdict"] == "pass"


def test_a_class_new_to_the_challenger_does_not_count_as_a_recall_drop():
    champ = {"macro_f1": 0.5, "per_class": {"a": {"recall": 0.8, "support": 5}}}
    chall = {"macro_f1": 0.7, "per_class": {"a": {"recall": 0.8, "support": 5}, "healthy": {"recall": 0.9, "support": 5}}}
    assert compare(champ, chall, 200)["verdict"] == "pass"


# gate end to end on real models

def golden_labelled_by(tmp_path, ckpt: Path, n: int, force: str | None = None):
    """n photos labelled with what `ckpt` predicts (so that model scores perfectly), or all `force` if given."""
    paths = []
    for k in range(n):
        p = tmp_path / f"g{k}.jpg"
        p.write_bytes(make_jpeg((300, 300), seed=k) if k % 2 else distinct_image(2000 + k, 300))
        paths.append(p)
    labels = [force] * n if force else [load_checkpoint(ckpt)[1][int(i)] for i in gate.predict(ckpt, [(p, "") for p in paths])[0].argmax(1)]
    return golden.extend(list(zip(paths, labels, strict=True)), set(labels), "test", tmp_path / "golden")


def make_champion(s, cfg, version_id: str, favour: str) -> Path:
    """Replaces the champion with a model that always says `favour`, so the outcome of a comparison is certain."""
    ck = forced_checkpoint(cfg, version_id, [], favour=favour)
    for row in s.exec(select(ModelVersion).where(ModelVersion.status == "champion")):
        row.status = "retired"
        s.add(row)
    register_challenger(s, version_id, ck, load_checkpoint(ck)[1], None, None)
    row = s.get(ModelVersion, version_id)
    row.status = "champion"
    s.add(row)
    s.commit()
    return ck


def test_gate_blocks_a_worse_challenger_and_writes_a_full_report(reg):
    s, cfg, tmp = reg
    champ_ck = Path(champion(s).artifact_path)
    golden_labelled_by(tmp, champ_ck, 8)                                          # the champion is perfect on these
    ck = forced_checkpoint(cfg, "worse", [], favour="ulcer")                      # always says ulcer
    register_challenger(s, "worse", ck, load_checkpoint(ck)[1], None, "baseline")
    champ = champion(s)
    doc = gate.run_gate(s, "worse", Path(champ.artifact_path), champ.id, golden_root=tmp / "golden", out_dir=tmp / "reports")
    assert doc["champion_metrics"]["macro_f1"] == 1.0 and doc["challenger_metrics"]["macro_f1"] < 1.0
    assert doc["comparison"]["verdict"] == "reject" and doc["comparison"]["n_golden"] == 8
    v = s.get(ModelVersion, "worse")
    assert v.status == "rejected" and v.gate_verdict == "reject" and json.loads(v.metrics)["golden"]["verdict"] == "reject"
    md = (tmp / "reports" / "worse.md").read_text().lower()
    for needle in ("verdict: reject", "precision", "recall", "specificity", "confusion matrix", "confidence histogram", "golden photos: 8"):
        assert needle in md
    saved = json.loads((tmp / "reports" / "worse.json").read_text())
    assert {"champion_metrics", "challenger_metrics", "comparison", "golden_version"} <= set(saved)
    assert set(saved["challenger_metrics"]) >= {"per_class", "confusion", "confidence_hist", "macro_f1"}
    with pytest.raises(RegistryError):                                            # and a rejected model still cannot be promoted without a reason
        promote(s, cfg, "worse")


def test_a_better_challenger_on_a_small_golden_set_is_only_recommended(reg):
    s, cfg, tmp = reg
    make_champion(s, cfg, "always-ulcer", "ulcer")
    golden_labelled_by(tmp, tmp, 6, force="caries")                               # six photos, all caries
    ck = forced_checkpoint(cfg, "better", [], favour="caries")                    # perfect on them; the champion gets none right
    register_challenger(s, "better", ck, load_checkpoint(ck)[1], None, "always-ulcer")
    champ = champion(s)
    doc = gate.run_gate(s, "better", Path(champ.artifact_path), champ.id, golden_root=tmp / "golden", out_dir=tmp / "reports")
    assert doc["champion_metrics"]["macro_f1"] == 0.0 and doc["challenger_metrics"]["macro_f1"] == 1.0
    c = doc["comparison"]
    assert c["verdict"] == "recommend" and c["n_golden"] == 6 and c["minimum_for_pass"] == 100       # better, but never a pass
    assert s.get(ModelVersion, "better").status == "challenger" and s.get(ModelVersion, "better").gate_verdict == "recommend"
    assert "too few golden photos" in (tmp / "reports" / "better.md").read_text()


def test_the_same_challenger_passes_once_there_are_a_hundred_golden_photos(reg):
    s, cfg, tmp = reg
    make_champion(s, cfg, "always-ulcer", "ulcer")
    golden_labelled_by(tmp, tmp, 100, force="caries")
    ck = forced_checkpoint(cfg, "better", [], favour="caries")
    register_challenger(s, "better", ck, load_checkpoint(ck)[1], None, "always-ulcer")
    champ = champion(s)
    doc = gate.run_gate(s, "better", Path(champ.artifact_path), champ.id, golden_root=tmp / "golden", out_dir=tmp / "reports")
    assert doc["comparison"]["verdict"] == "pass" and doc["comparison"]["n_golden"] == 100
    promote(s, cfg, "better")                                                     # a pass needs no override, but a person still runs the command
    assert champion(s).id == "better"


def test_gate_with_no_golden_photos_measures_nothing(reg):
    s, cfg, tmp = reg
    ck = forced_checkpoint(cfg, "c1", ["healthy"])
    register_challenger(s, "c1", ck, load_checkpoint(ck)[1], None, "baseline")
    champ = champion(s)
    doc = gate.run_gate(s, "c1", Path(champ.artifact_path), champ.id, golden_root=tmp / "none", out_dir=tmp / "reports")
    assert doc["comparison"]["verdict"] == "no_data" and s.get(ModelVersion, "c1").status == "challenger"


# registry

def test_baseline_is_registered_as_champion_once(reg):
    s, cfg, _ = reg
    rows = s.exec(select(ModelVersion)).all()
    assert len(rows) == 1 and rows[0].status == "champion" and json.loads(rows[0].classes) == load_checkpoint(BASELINE)[1]
    ensure_baseline(s, cfg)
    assert len(s.exec(select(ModelVersion)).all()) == 1


def test_promotion_is_manual_and_needs_a_pass_or_a_written_reason(reg):
    s, cfg, _ = reg
    ck = forced_checkpoint(cfg, "v2", ["healthy"])
    register_challenger(s, "v2", ck, load_checkpoint(ck)[1], None, "baseline")
    with pytest.raises(RegistryError, match="gate verdict is missing"):
        promote(s, cfg, "v2")
    row = s.get(ModelVersion, "v2")
    row.gate_verdict = "recommend"
    s.add(row)
    s.commit()
    with pytest.raises(RegistryError, match="gate verdict is recommend"):
        promote(s, cfg, "v2", override_reason="   ")
    assert champion(s).id != "v2" and read_pointer(cfg.registry_dir) is None      # nothing changed
    before = champion(s).id
    old = promote(s, cfg, "v2", override_reason="dentist reviewed the report")
    assert old == before
    s.expire_all()
    assert champion(s).id == "v2" and read_pointer(cfg.registry_dir) == "v2"
    assert "dentist reviewed the report" in s.get(ModelVersion, "v2").notes
    assert s.get(ModelVersion, old).status == "retired"


def test_a_passing_gate_needs_no_override(reg):
    s, cfg, _ = reg
    ck = forced_checkpoint(cfg, "v2", ["healthy"])
    register_challenger(s, "v2", ck, load_checkpoint(ck)[1], None, "baseline")
    row = s.get(ModelVersion, "v2")
    row.gate_verdict = "pass"
    s.add(row)
    s.commit()
    promote(s, cfg, "v2")
    assert champion(s).id == "v2"
    with pytest.raises(RegistryError, match="already the champion"):
        promote(s, cfg, "v2")


def test_nothing_is_promoted_automatically(reg):
    """Training, the manifest and the gate never touch champion or the pointer."""
    s, cfg, tmp = reg
    golden_labelled_by(tmp, tmp, 4, force="caries")
    ck = forced_checkpoint(cfg, "auto", [], favour="caries")
    register_challenger(s, "auto", ck, load_checkpoint(ck)[1], None, "baseline")
    before = champion(s).id
    champ = champion(s)
    gate.run_gate(s, "auto", Path(champ.artifact_path), champ.id, golden_root=tmp / "golden", out_dir=tmp / "reports")
    s.expire_all()
    assert champion(s).id == before and read_pointer(cfg.registry_dir) is None


def test_a_model_the_api_cannot_serve_is_refused(reg, tmp_path):
    s, cfg, _ = reg
    ck = forced_checkpoint(cfg, "odd", ["mystery"])
    register_challenger(s, "odd", ck, load_checkpoint(ck)[1], None, "baseline")
    row = s.get(ModelVersion, "odd")
    row.gate_verdict = "pass"
    s.add(row)
    s.commit()
    with pytest.raises(RegistryError, match="no entry for: \\['mystery'\\]"):
        promote(s, cfg, "odd")
    check_servable(cfg, ["caries", "healthy", "not_a_teeth_photo"])               # healthy has advice; not-teeth needs none
    assert champion(s).id != "odd"


def test_promote_refuses_a_missing_or_unloadable_file(reg):
    s, cfg, _ = reg
    ck = forced_checkpoint(cfg, "broken", ["healthy"])
    register_challenger(s, "broken", ck, ["caries"], None, "baseline")
    row = s.get(ModelVersion, "broken")
    row.gate_verdict = "pass"
    s.add(row)
    s.commit()
    ck.write_bytes(b"not a checkpoint")
    with pytest.raises(Exception):  # noqa: B017  (the checkpoint cannot be loaded)
        promote(s, cfg, "broken")
    ck.unlink()
    with pytest.raises(RegistryError, match="missing"):
        promote(s, cfg, "broken")


def test_rollback_restores_the_previous_champion_with_one_command(reg):
    s, cfg, _ = reg
    base = champion(s).id
    ck = forced_checkpoint(cfg, "v2", ["healthy"])
    register_challenger(s, "v2", ck, load_checkpoint(ck)[1], None, base)
    promote(s, cfg, "v2", override_reason="test")
    assert read_pointer(cfg.registry_dir) == "v2"
    assert rollback(s, cfg) == base
    s.expire_all()
    assert champion(s).id == base and read_pointer(cfg.registry_dir) == base
    assert s.get(ModelVersion, "v2").status == "retired"
    with pytest.raises(RegistryError, match="no earlier version"):
        rollback(s, cfg, to=base)


# serving follows the configuration

def test_resolution_order_env_then_pointer_then_baseline(reg):
    _, cfg, tmp = reg
    base_path, base_id = resolve_model(cfg)
    assert base_path == cfg.model_path
    forced_checkpoint(cfg, "from-pointer", ["healthy"])
    forced_checkpoint(cfg, "from-env", ["healthy"])
    from ml.registry import write_pointer
    write_pointer(cfg.registry_dir, "from-pointer")
    assert resolve_model(cfg)[1] == "from-pointer"
    cfg_env = settings(tmp, active_model="from-env")
    assert resolve_model(cfg_env)[1] == "from-env"                                # rollback by configuration alone
    assert resolve_model(settings(tmp, active_model="baseline"))[1] == base_id
    with pytest.raises(RuntimeError, match="not found"):
        resolve_model(settings(tmp, active_model="no-such-version"))              # never silently serves something else
    assert active_classes(cfg_env) == load_checkpoint(version_dir(cfg, "from-env") / "model.pt")[1]


def health(cfg):
    with TestClient(create_app(cfg)) as c:
        return c.get("/api/health").json()["model_version"]


def test_the_api_serves_whatever_promote_and_rollback_chose(reg):
    s, cfg, tmp = reg
    base = champion(s).id
    assert health(cfg) == base
    ck = forced_checkpoint(cfg, "v2", ["healthy"])
    register_challenger(s, "v2", ck, load_checkpoint(ck)[1], None, base)
    promote(s, cfg, "v2", override_reason="test")
    assert health(settings(tmp)) == "v2"                                          # a restart picks up the pointer
    rollback(s, cfg)
    assert health(settings(tmp)) == base
    assert health(settings(tmp, active_model="v2")) == "v2"                        # or one config change, no commands


def test_every_response_carries_the_model_version(reg):
    _, cfg, tmp = reg
    forced_checkpoint(cfg, "v9", ["healthy"], favour="caries")
    with TestClient(create_app(settings(tmp, active_model="v9"))) as c:
        r = c.post("/api/analyze", files={"image": ("p.jpg", make_jpeg(), "image/jpeg")}).json()
    assert r["model_version"] == "v9"


# new classes in the live API

def serve(tmp_path, favour: str, **kw):
    cfg = settings(tmp_path, active_model="forced", **kw)
    forced_checkpoint(cfg, "forced", ["healthy", "not_a_teeth_photo"], favour=favour)
    return TestClient(create_app(cfg))


def post(c, **form):
    return c.post("/api/analyze", files={"image": ("p.jpg", make_jpeg(), "image/jpeg")}, data={k: str(v).lower() for k, v in form.items()}).json()


def test_a_confident_not_a_teeth_photo_gets_no_finding_and_a_retake_request(tmp_path):
    with serve(tmp_path, "not_a_teeth_photo") as c:
        r = post(c)
    assert r["status"] == "poor_quality" and r["top"] is None and r["heatmap"] is None and r["advice"] is None
    assert [i["code"] for i in r["quality"]["issues"]] == ["not_teeth"]


def test_a_not_a_teeth_photo_with_a_red_flag_still_gets_the_urgent_message(tmp_path):
    with serve(tmp_path, "not_a_teeth_photo") as c:
        r = post(c, red_flag=True)
    assert r["urgency"] == "urgent" and r["advice"] and r["top"] is None


def test_healthy_is_a_routine_finding_that_never_claims_good_health(tmp_path):
    with serve(tmp_path, "healthy") as c:
        r = post(c)
    assert r["status"] == "ok" and r["top"]["label"] == "healthy" and r["urgency"] == "routine" and r["heatmap"]
    assert r["top"]["display_name"] == "No clear signs found"
    text = json.dumps(r["advice"]).lower()
    assert "does not mean everything is fine" in text and "you have" not in text and "diagnos" not in text


def test_not_teeth_outcomes_can_be_kept_for_review_when_the_user_opts_in(tmp_path):
    with serve(tmp_path, "not_a_teeth_photo") as c:
        cid = c.post("/api/consent", json={"policy_version": "v", "purposes": ["analysis", "model_improvement"]}).json()["consent_id"]
        r = post(c, contribute=True, consent_id=cid)
        assert r["deletion_code"]
        with Session(c.app.state.engine) as s:
            from backend.app.db import Contribution
            row = s.exec(select(Contribution)).one()
            assert row.outcome == "poor_quality" and json.loads(row.quality) == ["not_teeth"]
