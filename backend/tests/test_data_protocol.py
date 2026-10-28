"""The corrected data protocol (no chaining, no discarded blob, group-level split, leak exclusion) and confidence calibration.

Why these exist: the course notebook grouped near-duplicates with a loose single-link threshold. Look-alike photos chained into
one 2,354-image group spanning all five classes, which was then dropped as a label conflict, so the model saw only 91 distinct
calculus pictures. A wrong, over-confident calculus answer on a real photo was the visible result."""
import numpy as np
import pytest
import torch

from backend.app.config import Settings
from backend.app.db import make_engine, migrate
from backend.app.storage import LocalStorage
from ml.data import (
    GROUP_T,
    LEAK_T,
    clean_group_ids,
    group_ids,
    group_split,
    leak_mask,
    min_hamming,
)
from ml.model import MobileNetClassifier, load_checkpoint, read_temperature
from ml.retrain import (
    calibration,
    evaluation_report,
    fit_temperature,
    load_original,
    retrain,
)

from .loop_helpers import distinct_image, tiny_checkpoint, write_dataset

CLASSES = ["calculus", "caries", "discoloration", "gingivitis", "ulcer"]


def chain(n: int, step: int = 3) -> np.ndarray:
    """n hashes where each is `step` bits from the next, so neighbours are close but the ends are far apart. All 8 flip and
    rotation columns are equal, so the distance between two images is the plain Hamming distance of their hashes."""
    h = np.array([(1 << (step * i)) - 1 for i in range(n)], dtype=np.uint64)
    return np.repeat(h[:, None], 8, axis=1)


# grouping

def test_a_loose_threshold_chains_look_alikes_into_one_blob_and_the_corrected_one_does_not():
    H = chain(12, step=3)
    assert min_hamming(H[:1], H[1:2, 0])[0, 0] == 3 and min_hamming(H[:1], H[11:12, 0])[0, 0] == 33      # neighbours close, ends far
    assert len(set(group_ids(H, 3))) == 1                                                                # single link at 3 chains all twelve into one blob
    gid, _ = clean_group_ids(H, np.array(["a"] * 12))
    assert GROUP_T < 3 and len(set(gid)) == 12                                                            # at the corrected threshold nothing chains


def test_copies_of_one_picture_are_grouped_together():
    H = chain(6, step=1)                                                         # neighbours differ by one bit: re-saved copies
    gid, conflict = clean_group_ids(H[:2], np.array(["a", "a"]))
    assert gid[0] == gid[1] and not conflict.any()


def test_a_picture_filed_under_two_classes_is_dropped_but_its_neighbours_are_kept():
    H = np.concatenate([chain(2, step=1), chain(5, step=7)[2:]])                  # images 0 and 1 are the same picture; 2, 3, 4 are different pictures
    labels = np.array(["calculus", "gingivitis", "caries", "caries", "ulcer"])
    gid, conflict = clean_group_ids(H, labels)
    assert conflict.tolist() == [True, True, False, False, False] and gid[0] == gid[1]


def test_a_conflict_in_one_place_does_not_swallow_the_dataset():
    """The old behaviour: one chained blob with every label removed 17% of all images. Now only true shared pictures go."""
    H = np.concatenate([chain(20, step=3), chain(2, step=1) + np.uint64(0xFFFFFFFF00000000)])      # a 64-bit hash allows about 21 links of 3 bits
    labels = np.array(["caries"] * 10 + ["calculus"] * 10 + ["calculus", "gingivitis"])
    _, conflict = clean_group_ids(H, labels)
    assert conflict.sum() == 2                                                    # only the pair filed under two classes


# splitting

def split_inputs(n_groups=30, per_group=3, classes=("a", "b", "c")):
    labels, gid = [], []
    for g in range(n_groups):
        labels += [classes[g % len(classes)]] * per_group
        gid += [g] * per_group
    return np.array(labels), np.array(gid)


def test_groups_are_never_split_across_train_validation_and_test():
    labels, gid = split_inputs()
    sp = group_split(labels, gid, 0.2, 0.2, seed=1)
    where = {k: set(gid[v]) for k, v in sp.items()}
    assert not (where["train"] & where["val"] or where["train"] & where["test"] or where["val"] & where["test"])
    assert sum(len(v) for v in sp.values()) == len(labels)                      # every image lands somewhere, none twice
    for c in "abc":
        for k in ("train", "val", "test"):
            assert (labels[sp[k]] == c).any(), f"{c} is missing from {k}"


def test_the_split_keeps_each_class_share_and_is_seeded():
    labels, gid = split_inputs(60, 4)
    sp = group_split(labels, gid, 0.15, 0.15, seed=5)
    for c in "abc":
        share = (labels[sp["test"]] == c).sum() / (labels == c).sum()
        assert 0.1 <= share <= 0.3
    again = group_split(labels, gid, 0.15, 0.15, seed=5)
    assert all((sp[k] == again[k]).all() for k in sp)
    other = group_split(labels, gid, 0.15, 0.15, seed=6)
    assert any(not np.array_equal(sp[k], other[k]) for k in sp)


def test_a_rare_class_with_few_groups_still_reaches_training():
    labels = np.array(["rare"] * 3 + ["common"] * 30)
    gid = np.array([0, 1, 2, *range(3, 33)])
    sp = group_split(labels, gid, 0.15, 0.15, seed=1)
    assert (labels[sp["train"]] == "rare").any()


def test_look_alikes_of_held_out_images_are_removed_from_training_without_merging():
    H = np.concatenate([np.repeat(np.array([[0b0]], dtype=np.uint64), 8, 1),                 # 0: a held-out image
                        np.repeat(np.array([[0b11111]], dtype=np.uint64), 8, 1),             # 1: 5 bits away, a look-alike
                        np.repeat(np.array([[0xFFFFFFFFFFFF]], dtype=np.uint64), 8, 1)])     # 2: far away
    hit = leak_mask(H, np.array([1, 2]), np.array([0]), LEAK_T)
    assert hit.tolist() == [True, False]
    assert leak_mask(H, np.array([], dtype=int), np.array([0])).tolist() == [] and leak_mask(H, np.array([1]), np.array([], dtype=int)).tolist() == [False]


def test_the_original_dataset_loads_with_whole_groups_and_a_stats_record(tmp_path):
    root = write_dataset(tmp_path / "data", CLASSES, per_class=14, size=64)
    d = load_original(root, 64, seed=3, with_paths=True)
    s = d["stats"]
    assert s["raw_images"] == 70 and s["dropped_as_label_conflict"] == 0 and s["kept_images"] == 70
    assert set(s["distinct_groups_per_class"]) == set(CLASSES) and all(v == 14 for v in s["distinct_groups_per_class"].values())
    total = {k: len(d[k][1]) for k in ("train", "val", "test")}
    assert total["train"] > total["val"] > 0 and total["test"] > 0 and sum(total.values()) <= 70
    for k in ("train", "val", "test"):
        assert d[k][0].shape[1:] == (64, 64, 3) and len(d["paths"][k]) == total[k]
    assert not (set(d["paths"]["train"]) & set(d["paths"]["test"])) and not (set(d["paths"]["val"]) & set(d["paths"]["test"]))
    assert {c for c in d["train"][1]} == set(CLASSES)


def test_a_picture_filed_under_two_class_folders_is_dropped_from_the_dataset(tmp_path):
    root = write_dataset(tmp_path / "data", CLASSES, per_class=12, size=64)
    shared = distinct_image(777, 64)
    (root / "Calculus_images" / "shared.jpg").write_bytes(shared)
    (root / "Gingivitis_images" / "shared.jpg").write_bytes(shared)
    d = load_original(root, 64, seed=3, with_paths=True)
    assert d["stats"]["dropped_as_label_conflict"] == 2 and d["stats"]["raw_images"] == 62
    assert not any(p.endswith("shared.jpg") for k in ("train", "val", "test") for p in d["paths"][k])


def test_a_calculus_and_gingivitis_picture_can_be_kept_for_training_only_when_asked(tmp_path):
    root = write_dataset(tmp_path / "data", CLASSES, per_class=12, size=64)
    shared = distinct_image(777, 64)
    (root / "Calculus_images" / "shared.jpg").write_bytes(shared)
    (root / "Gingivitis_images" / "shared.jpg").write_bytes(shared)
    d = load_original(root, 64, seed=3, with_paths=True, keep_look_alike_pairs=True)
    assert d["stats"]["look_alike_pair_images_added_to_train"] == 2
    assert sum(p.endswith("shared.jpg") for p in d["paths"]["train"]) == 2
    assert not any(p.endswith("shared.jpg") for k in ("val", "test") for p in d["paths"][k])


def test_a_picture_filed_under_caries_and_calculus_is_never_kept_as_a_look_alike_pair(tmp_path):
    root = write_dataset(tmp_path / "data", CLASSES, per_class=12, size=64)
    shared = distinct_image(778, 64)
    (root / "Calculus_images" / "other.jpg").write_bytes(shared)
    (root / "Caries_images" / "other.jpg").write_bytes(shared)
    d = load_original(root, 64, seed=3, with_paths=True, keep_look_alike_pairs=True)
    assert d["stats"]["look_alike_pair_images_added_to_train"] == 0
    assert not any(p.endswith("other.jpg") for k in ("train", "val", "test") for p in d["paths"][k])


def test_copies_of_a_picture_stay_together_when_the_dataset_is_split(tmp_path):
    root = write_dataset(tmp_path / "data", CLASSES, per_class=12, size=64)
    base = root / "Caries_images"
    for k in range(3):                                                           # three identical re-saved copies of a picture
        (base / f"copy{k}.jpg").write_bytes((base / "0.jpg").read_bytes())
    d = load_original(root, 64, seed=3, with_paths=True)
    side = {name: k for k in ("train", "val", "test") for name in d["paths"][k] if name.split("/")[-1] in {"0.jpg", "copy0.jpg", "copy1.jpg", "copy2.jpg"} and "Caries" in name}
    assert len(set(side.values())) <= 1


# calibration

def test_temperature_softens_over_confident_logits_and_leaves_calibrated_ones_alone():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 3, 600)
    right = rng.random(600) < 0.7                                                # right 70% of the time...
    logits = np.zeros((600, 3))
    pred = np.where(right, y, (y + 1) % 3)
    logits[np.arange(600), pred] = 9.0                                           # ...but always shouting
    t = fit_temperature(logits, y)
    assert t > 2.5
    before, after = calibration(logits, y, 1.0), calibration(logits, y, t)
    assert after["nll"] < before["nll"] and after["ece"] < before["ece"] / 2
    assert before["mean_confidence_when_wrong"] > 0.99 > after["mean_confidence_when_wrong"] + 0.2
    assert (logits.argmax(1) == (logits / t).argmax(1)).all()                    # the answer never changes, only how sure it sounds
    calm = rng.normal(size=(600, 3))
    calm_y = np.array([rng.choice(3, p=np.exp(r) / np.exp(r).sum()) for r in calm])
    assert 0.8 <= fit_temperature(calm, calm_y) <= 1.3
    assert fit_temperature(np.zeros((3, 3)), np.array([0, 1, 2])) == 1.0         # too little data to fit


def test_evaluation_report_per_class_numbers():
    y = np.array([0, 0, 1, 1, 2])
    logits = np.array([[5, 0, 0], [0, 5, 0], [0, 5, 0], [0, 5, 0], [5, 0, 0]], dtype=float)
    r = evaluation_report(logits, y, ["a", "b", "c"], 1.0)
    assert r["n"] == 5 and r["accuracy"] == 0.6 and r["confusion"] == [[1, 1, 0], [0, 2, 0], [1, 0, 0]]
    assert r["per_class"]["a"] == {"support": 2, "precision": 0.5, "recall": 0.5, "f1": 0.5}
    assert r["per_class"]["b"]["precision"] == pytest.approx(0.6667, abs=1e-3) and r["per_class"]["b"]["recall"] == 1.0
    assert r["per_class"]["c"]["recall"] == 0.0 and r["calibration"]["mean_confidence_when_wrong"] > 0.9


# model plumbing

def test_freezing_the_backbone_trains_only_the_head_and_keeps_batchnorm_still():
    m = MobileNetClassifier(5, pretrained=False)
    m.freeze_backbone(True)
    m.train()
    assert not any(p.requires_grad for p in m.features.parameters()) and all(p.requires_grad for p in m.head.parameters())
    assert not m.features.training and m.head.training
    before = [b.clone() for n, b in m.features.named_buffers() if "running_mean" in n]
    m(torch.randn(4, 3, 64, 64))
    assert all(torch.equal(a, b) for a, b in zip(before, [b for n, b in m.features.named_buffers() if "running_mean" in n], strict=True))
    m.freeze_backbone(False)
    m.train()
    assert all(p.requires_grad for p in m.parameters()) and m.features.training


# a from-ImageNet run, end to end (no download: pretrained off)

def test_training_from_imagenet_weights_needs_no_champion_and_stores_its_temperature(tmp_path):
    from sqlmodel import Session
    cfg = Settings(database_url=f"sqlite:///{tmp_path / 'r.db'}", registry_dir=tmp_path / "registry", storage_dir=tmp_path / "photos")
    migrate(cfg.database_url)
    root = write_dataset(tmp_path / "data", CLASSES, per_class=14, size=64)
    with Session(make_engine(cfg.database_url)) as s:
        vid = retrain(s, LocalStorage(tmp_path / "photos"), cfg, None, root, None, "imagenet", epochs=1, batch=16, dev=torch.device("cpu"),
                      init="imagenet", head_epochs=1, pretrained=False, img_size=64)
        from backend.app.db import ModelVersion
        row = s.get(ModelVersion, vid)
    path = row.artifact_path
    ck = torch.load(path, map_location="cpu")
    _, classes, size = load_checkpoint(path)
    assert classes == sorted(CLASSES) and size == 64 and all(type(c) is str for c in classes)
    assert row.base_version == "imagenet" and row.status == "challenger" and ck["meta"]["init"] == "imagenet"
    assert {h["stage"] for h in ck["meta"]["history"]} == {"head", "all"}
    t = read_temperature(path)
    assert t == ck["temperature"] == ck["meta"]["temperature"] and 0.5 <= t <= 8
    rep = ck["meta"]["test_report"]
    assert set(rep["per_class"]) == set(CLASSES) and rep["n"] > 0 and "calibration_before" in rep
    assert ck["meta"]["data_protocol"]["kept_images"] == 70


def test_the_original_checkpoint_has_no_temperature_so_nothing_changes_for_it(tmp_path):
    assert read_temperature(tiny_checkpoint(tmp_path / "x.pt", CLASSES)) == 1.0


# several datasets behind one config

def _config(tmp_path, items):
    import json
    p = tmp_path / "datasets.json"
    p.write_text(json.dumps({"datasets": items}))
    return p


def _item(name, root, **kw):
    return {"name": name, "kind": "folders", "root": root, "licence": "CC BY 4.0", "url": "https://example.org", **kw}


def test_a_config_without_a_licence_or_source_is_refused(tmp_path):
    from ml.datasets import DatasetConfigError, load_config
    bad = _item("a", "x")
    del bad["licence"]
    with pytest.raises(DatasetConfigError, match="licence"):
        load_config(_config(tmp_path, [bad]), tmp_path)
    with pytest.raises(DatasetConfigError, match="used twice"):
        load_config(_config(tmp_path, [_item("a", "x"), _item("a", "y")]), tmp_path)
    with pytest.raises(DatasetConfigError, match="label"):
        load_config(_config(tmp_path, [_item("a", "x", kind="yolo_boxes")]), tmp_path)
    with pytest.raises(DatasetConfigError, match="max_per_class"):
        load_config(_config(tmp_path, [_item("a", "x", max_per_class=0)]), tmp_path)


def test_a_missing_dataset_folder_stops_before_training(tmp_path):
    from ml.datasets import DatasetConfigError, load_config, scan_sources
    src = load_config(_config(tmp_path, [_item("a", "nope")]), tmp_path)
    with pytest.raises(DatasetConfigError, match="folder not found"):
        scan_sources(src)


def test_every_image_is_tagged_with_its_dataset_and_a_cap_limits_each_class(tmp_path):
    from ml.datasets import load_config, scan_sources
    write_dataset(tmp_path / "one", CLASSES, per_class=6)
    write_dataset(tmp_path / "two", ["caries"], per_class=9)
    src = load_config(_config(tmp_path, [_item("one", "one"), _item("two", "two", max_per_class=4)]), tmp_path)
    rows, summary = scan_sources(src, seed=1)
    assert sum(r[2] == "one" for r in rows) == 30 and sum(r[2] == "two" for r in rows) == 4
    assert summary["two"]["found"] == {"caries": 9} and summary["two"]["used"] == {"caries": 4}
    assert scan_sources(src, seed=1)[0] == rows                                    # same seed, same choice


def test_yolo_images_without_boxes_are_never_used_and_never_called_healthy(tmp_path):
    from ml.datasets import load_config, scan_sources
    for i, boxes in enumerate(["0 0.5 0.5 0.2 0.2\n", "", "0 0.3 0.3 0.1 0.1\n"]):
        (tmp_path / "z" / "train" / "images").mkdir(parents=True, exist_ok=True)
        (tmp_path / "z" / "train" / "yolo").mkdir(parents=True, exist_ok=True)
        (tmp_path / "z" / "train" / "images" / f"p{i}.jpg").write_bytes(distinct_image(50 + i, 64))
        (tmp_path / "z" / "train" / "yolo" / f"p{i}.txt").write_text(boxes)
    rows, _ = scan_sources(load_config(_config(tmp_path, [_item("z", "z", kind="yolo_boxes", label="caries")]), tmp_path))
    assert sorted(r[0].split("/")[-1] for r in rows) == ["p0.jpg", "p2.jpg"] and {r[1] for r in rows} == {"caries"}


def test_each_dataset_gets_its_own_held_out_score(tmp_path):
    from ml.datasets import load_config, scan_sources
    from ml.retrain import per_source_report
    write_dataset(tmp_path / "one", CLASSES, per_class=14)
    (tmp_path / "two" / "Caries_images").mkdir(parents=True)
    for i in range(14):                                                              # different pictures from dataset one
        (tmp_path / "two" / "Caries_images" / f"{i}.jpg").write_bytes(distinct_image(9000 + i, 64))
    rows, _ = scan_sources(load_config(_config(tmp_path, [_item("one", "one"), _item("two", "two")]), tmp_path))
    d = load_original(tmp_path, 64, seed=3, tagged_rows=rows)
    assert set(d["sources"]["test"]) <= {"one", "two"} and len(d["sources"]["test"]) == len(d["test"][1])
    assert d["stats"]["images_per_dataset"]["train"]["two"] > 0
    classes = sorted(CLASSES)
    y = np.array([classes.index(c) for c in d["test"][1]])
    logits = np.zeros((len(y), len(classes)))
    logits[:, classes.index("caries")] = 5                                          # a model that answers caries for everything
    rep = per_source_report(logits, y, d["sources"]["test"], classes)
    assert rep["two"]["accuracy"] == 1.0 and rep["one"]["accuracy"] < 0.5 and rep["one"]["answered_as"]["caries"] == 1.0


def test_a_single_label_dataset_gives_every_image_its_one_label_and_respects_the_cap(tmp_path):
    from ml.datasets import load_config, scan_sources
    for i in range(8):
        d = tmp_path / "healthy" / ("sub" if i % 2 else "")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{i}.jpg").write_bytes(distinct_image(300 + i, 64))
    (tmp_path / "healthy" / ".hidden.jpg").write_bytes(b"x")
    (tmp_path / "healthy" / "notes.txt").write_text("not an image")
    cfg = _config(tmp_path, [_item("h", "healthy", kind="single_label", label="healthy", max_per_class=5)])
    del_label = load_config(cfg, tmp_path)
    rows, summary = scan_sources(del_label, seed=2)
    assert len(rows) == 5 and {r[1] for r in rows} == {"healthy"} and summary["h"]["found"] == {"healthy": 8}


def test_a_single_label_dataset_without_a_label_and_a_folders_dataset_with_one_are_refused(tmp_path):
    from ml.datasets import DatasetConfigError, load_config
    with pytest.raises(DatasetConfigError, match="needs a 'label'"):
        load_config(_config(tmp_path, [_item("a", "x", kind="single_label")]), tmp_path)
    with pytest.raises(DatasetConfigError, match="folder names"):
        load_config(_config(tmp_path, [_item("a", "x", label="caries")]), tmp_path)


def test_the_shipped_dataset_config_is_valid_and_every_dataset_names_a_licence_and_source():
    from ml.datasets import load_config
    sources = load_config()
    assert {s.name for s in sources} >= {"kaggle-oral-diseases", "zenodo-caries-photos", "mio-healthy"}
    assert all(s.licence and s.url for s in sources)
    assert all(s.max_per_class for s in sources if s.name in {"zenodo-caries-photos", "oxford-pets", "kaggle-hypodontia"})   # one-style or non-core data is always capped


# datasets with one photo per subject

def test_a_one_photo_per_subject_dataset_is_never_grouped_or_flagged_as_a_conflict():
    from ml.data import grouped_by_source
    H = chain(4, step=1)                                                         # four photos whose hashes are 1 bit apart
    labels = np.array(["healthy", "gingivitis", "healthy", "gingivitis"])
    source = np.array(["mio", "mio", "other", "other"])
    gid, conflict = grouped_by_source(H, labels, source, {"mio"})
    assert not conflict[:2].any() and gid[0] != gid[1]                           # mio: separate groups, no conflict
    assert conflict[2:].all() and gid[2] == gid[3]                               # other: still grouped, and a real conflict
    assert not set(gid[:2]) & set(gid[2:])


def test_a_one_photo_per_subject_dataset_is_never_removed_as_a_look_alike_of_held_out_images():
    from ml.data import leak_mask_by_source
    H = chain(3, step=1)
    source = np.array(["mio", "other", "other"])
    hit = leak_mask_by_source(H, np.array([0, 1]), np.array([2]), source, {"mio"})
    assert hit.tolist() == [False, True]                                         # image 0 is as close as image 1, but is kept


def test_the_config_marks_mio_as_one_photo_per_subject():
    from ml.datasets import load_config
    by = {s.name: s for s in load_config()}
    assert not by["mio-healthy"].dedupe and not by["mio-gingivitis"].dedupe and by["kaggle-oral-diseases"].dedupe
