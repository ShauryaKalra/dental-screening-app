"""Manifest: who may be trained on, and how the split keeps groups together. Golden set: frozen, add-only, tamper-evident."""
import io
import json

import numpy as np
import pytest
from PIL import Image
from sqlmodel import Session, select

from backend.app import contributions
from backend.app.db import Contribution, Manifest, Tombstone, make_engine, migrate
from backend.app.storage import LocalStorage
from ml import golden
from ml.build_manifest import build_manifest, eligible, split_groups
from ml.data import group_ids, min_hamming, prepare

from .loop_helpers import distinct_image, make_consent, make_contribution, withdraw
from .test_privacy import jpeg_with_gps

TRAINABLE = {"caries", "calculus", "healthy", "not_a_teeth_photo"}


@pytest.fixture
def db(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate(url)
    storage = LocalStorage(tmp_path / "photos")
    with Session(make_engine(url)) as s:
        yield s, storage, tmp_path


def near_copy(image: bytes, noise: int = 2) -> bytes:
    """The same picture, re-saved with a little pixel noise: a different file, a near-duplicate hash."""
    rng = np.random.default_rng(0)
    arr = np.asarray(Image.open(io.BytesIO(image)).convert("RGB"), dtype=np.int16)
    arr = np.clip(arr + rng.integers(-noise, noise + 1, arr.shape), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def build(s, storage, tmp, **kw):
    return build_manifest(s, storage, TRAINABLE, out_dir=tmp / "manifests", golden_root=tmp / "golden", **kw)


# eligibility

def test_only_reviewed_consented_existing_trainable_photos_are_eligible(db):
    s, st, tmp = db
    good, withdrawn_consent, no_file, bad_label, pending, rejected = (make_consent(s) for _ in range(6))
    ok_id = make_contribution(s, st, good, distinct_image(1), "caries")
    w_id = make_contribution(s, st, withdrawn_consent, distinct_image(2), "caries")
    withdraw(s, withdrawn_consent)
    f_id = make_contribution(s, st, no_file, distinct_image(3), "caries")
    st.delete(s.get(Contribution, f_id).storage_key)
    b_id = make_contribution(s, st, bad_label, distinct_image(4), "dragon")
    make_contribution(s, st, pending, distinct_image(5), None, status="pending")
    make_contribution(s, st, rejected, distinct_image(6), None, status="rejected")
    m = build(s, st, tmp)
    assert [i["id"] for i in m["items"]] == [ok_id]
    reasons = {e["id"]: e["reason"] for e in m["excluded"]}
    assert reasons == {w_id: "consent_withdrawn", f_id: "file_missing", b_id: "label_not_trainable"}
    assert m["config"]["skipped_unreviewed"] == 2                              # pending and rejected are not eligible
    assert m["config"]["excluded"] == {"consent_withdrawn": 1, "file_missing": 1, "label_not_trainable": 1}


def test_deleted_photos_never_appear_and_leave_a_tombstone(db):
    s, st, tmp = db
    cid = make_consent(s)
    keep = make_contribution(s, st, cid, distinct_image(1), "caries")
    other = make_consent(s)
    gone = make_contribution(s, st, other, distinct_image(2), "caries")
    code = contributions.new_deletion_code()
    row = s.get(Contribution, gone)
    from backend.app.contributions import hash_code
    row.code_hash = hash_code(code)
    s.add(row)
    s.commit()
    assert contributions.delete_by_code(s, st, code) == 1
    m = build(s, st, tmp)
    assert [i["id"] for i in m["items"]] == [keep]
    assert s.exec(select(Tombstone)).one().contribution_id == gone


def test_healthy_and_not_a_teeth_photo_are_trainable_labels(db):
    s, st, tmp = db
    for i, lab in enumerate(["healthy", "not_a_teeth_photo", "caries"]):
        make_contribution(s, st, make_consent(s), distinct_image(10 + i), lab)
    assert sorted(i["label"] for i in build(s, st, tmp)["items"]) == ["caries", "healthy", "not_a_teeth_photo"]


# grouping and the split

def test_near_duplicates_stay_on_the_same_side_of_the_split(db):
    s, st, tmp = db
    families = {}
    for fam in range(8):
        base = distinct_image(100 + fam)
        families[fam] = [make_contribution(s, st, make_consent(s), base if k == 0 else near_copy(base, 2 + k), "caries") for k in range(3)]
    m = build(s, st, tmp, val_fraction=0.3)
    side = {i["id"]: i["split"] for i in m["items"]}
    assert len(side) == 24 and {"train", "val"} == set(side.values())
    for ids in families.values():
        assert len({side[i] for i in ids}) == 1, "a near-duplicate family was split across train and validation"
    groups = {}
    for i in m["items"]:
        groups.setdefault(i["group"], set()).add(i["split"])
    assert all(len(v) == 1 for v in groups.values())


def test_one_contributors_photos_stay_together(db):
    s, st, tmp = db
    mine = make_consent(s)
    ids = [make_contribution(s, st, mine, distinct_image(200 + k), "caries") for k in range(4)]        # four different pictures, one contributor
    for k in range(10):
        make_contribution(s, st, make_consent(s), distinct_image(300 + k), "calculus")
    m = build(s, st, tmp, val_fraction=0.3)
    by_id = {i["id"]: i for i in m["items"]}
    assert len({by_id[i]["split"] for i in ids}) == 1 and len({by_id[i]["group"] for i in ids}) == 1


def test_same_picture_with_two_labels_is_dropped_entirely(db):
    s, st, tmp = db
    base = distinct_image(400)
    a = make_contribution(s, st, make_consent(s), base, "caries")
    b = make_contribution(s, st, make_consent(s), near_copy(base), "calculus")
    c = make_contribution(s, st, make_consent(s), distinct_image(401), "caries")
    m = build(s, st, tmp)
    assert [i["id"] for i in m["items"]] == [c]
    assert {e["id"]: e["reason"] for e in m["excluded"]} == {a: "label_conflict", b: "label_conflict"}


def test_photos_that_look_like_golden_images_are_kept_out(db):
    s, st, tmp = db
    img = distinct_image(500)
    src = tmp / "g.jpg"
    src.write_bytes(img)
    golden.extend([(src, "caries")], {"caries"}, "test", tmp / "golden")
    leaked = make_contribution(s, st, make_consent(s), near_copy(img), "caries")
    fine = make_contribution(s, st, make_consent(s), distinct_image(501), "caries")
    m = build(s, st, tmp)
    assert [i["id"] for i in m["items"]] == [fine]
    assert {e["id"]: e["reason"] for e in m["excluded"]} == {leaked: "near_golden"}
    assert m["config"]["golden"]["version"] == 1


def test_manifest_is_deterministic_and_recorded(db):
    s, st, tmp = db
    for k in range(12):
        make_contribution(s, st, make_consent(s), distinct_image(600 + k), "caries")
    a, b = build(s, st, tmp, seed=1), build(s, st, tmp, seed=1)
    assert a["id"] == b["id"] and a["items"] == b["items"]
    assert build(s, st, tmp, seed=2)["items"] != a["items"]                     # a different seed gives a different split
    rows = s.exec(select(Manifest)).all()
    assert len(rows) == 2 and {r.id for r in rows} >= {a["id"]}
    assert json.loads(next(r for r in rows if r.id == a["id"]).image_ids) == [i["id"] for i in a["items"]]
    assert (tmp / "manifests" / f"manifest-{a['id']}.json").exists()


def test_empty_manifest_is_fine(db):
    s, st, tmp = db
    m = build(s, st, tmp)
    assert m["items"] == [] and m["config"]["skipped_unreviewed"] == 0


def test_split_groups_never_splits_a_group_and_leaves_training_data():
    sizes = {f"g{i}": 3 for i in range(10)}
    val = split_groups(list(sizes), sizes, 0.3, seed=7)
    assert 0 < len(val) < 10 and sum(sizes[g] for g in val) >= 9
    assert split_groups(["only"], {"only": 5}, 0.5, seed=1) == set()            # a single group is all training


def test_hash_helpers_group_rotated_copies():
    base = distinct_image(700)
    im = Image.open(io.BytesIO(base))
    rotated = io.BytesIO()
    im.transpose(Image.Transpose.ROTATE_90).save(rotated, "JPEG", quality=92)
    H = np.stack([prepare(Image.open(io.BytesIO(x)), 64)[1] for x in (base, rotated.getvalue(), distinct_image(701))])
    assert min_hamming(H[:1], H[1:2, 0])[0, 0] <= 6                              # a rotated copy still matches
    g = group_ids(H)
    assert g[0] == g[1] != g[2]


# golden set

def pics(tmp, n, start=0, size=96):
    out = []
    for k in range(n):
        p = tmp / f"pic{start + k}.jpg"
        p.write_bytes(distinct_image(800 + start + k, size))
        out.append(p)
    return out


def test_golden_only_grows_through_new_versions(tmp_path):
    root = tmp_path / "golden"
    a = pics(tmp_path, 3)
    v1 = golden.extend([(p, "caries") for p in a], {"caries", "healthy"}, "first", root)
    assert v1["version"] == 1 and len(v1["items"]) == 3 and v1["parent"] is None
    b = pics(tmp_path, 2, start=3)
    v2 = golden.extend([(p, "healthy") for p in b], {"caries", "healthy"}, "more", root)
    assert v2["version"] == 2 and len(v2["items"]) == 5 and v2["parent"] == v1["hash"]
    assert {i["sha256"] for i in v1["items"]} <= {i["sha256"] for i in v2["items"]}
    assert golden.verify(root)["version"] == 2
    assert json.loads((root / "versions" / "v1.json").read_text())["hash"] == v1["hash"]      # v1 itself is untouched
    assert len(golden.files(root)) == 5


def test_golden_rejects_unknown_labels_duplicates_and_empty_additions(tmp_path):
    root, (p,) = tmp_path / "golden", pics(tmp_path, 1)
    with pytest.raises(golden.GoldenError, match="unknown label"):
        golden.extend([(p, "dragon")], {"caries"}, "x", root)
    golden.extend([(p, "caries")], {"caries"}, "x", root)
    with pytest.raises(golden.GoldenError, match="nothing new"):
        golden.extend([(p, "caries")], {"caries"}, "again", root)


def test_golden_detects_every_kind_of_tampering(tmp_path):
    root = tmp_path / "golden"
    golden.extend([(p, "caries") for p in pics(tmp_path, 3)], {"caries"}, "v1", root)
    golden.extend([(p, "caries") for p in pics(tmp_path, 2, start=3)], {"caries"}, "v2", root)
    assert golden.verify(root)

    v2 = root / "versions" / "v2.json"
    original = v2.read_text()
    doc = json.loads(original)

    doc["items"][0]["label"] = "healthy"                                         # relabel an item
    v2.write_text(json.dumps(doc))
    with pytest.raises(golden.GoldenError, match="edited"):
        golden.verify(root)

    doc = json.loads(original)
    doc["items"] = doc["items"][1:]                                              # drop an item and re-seal the hash
    doc["hash"] = golden._content_hash(doc["items"], doc["parent"])
    v2.write_text(json.dumps(doc))
    with pytest.raises(golden.GoldenError, match="dropped or relabelled"):
        golden.verify(root)

    v2.write_text(original)
    assert golden.verify(root)
    victim = next((root / "images").glob("*.jpg"))
    data = victim.read_bytes()
    victim.write_bytes(data + b"x")                                              # change an image
    with pytest.raises(golden.GoldenError, match="missing or changed"):
        golden.verify(root)
    victim.unlink()                                                              # remove an image
    with pytest.raises(golden.GoldenError, match="missing or changed"):
        golden.verify(root)


def test_golden_strips_exif_and_gps(tmp_path):
    p = tmp_path / "phone.jpg"
    p.write_bytes(jpeg_with_gps())
    golden.extend([(p, "caries")], {"caries"}, "x", tmp_path / "golden")
    stored = next((tmp_path / "golden" / "images").glob("*.jpg")).read_bytes()
    assert b"Exif" not in stored and b"SecretPhoneMaker" not in stored
    assert len(Image.open(io.BytesIO(stored)).getexif()) == 0


def test_golden_can_be_seeded_from_a_labelled_folder(tmp_path):
    for label in ("caries", "healthy"):
        d = tmp_path / "seed" / label
        d.mkdir(parents=True)
        for k in range(2):
            (d / f"{k}.jpg").write_bytes(distinct_image(900 + k + (5 if label == "healthy" else 0)))
    v = golden.seed_from_folder(tmp_path / "seed", {"caries", "healthy"}, tmp_path / "golden")
    assert sorted(i["label"] for i in v["items"]) == ["caries", "caries", "healthy", "healthy"]
    assert golden.GATE_MINIMUM == 100


def test_eligible_reports_unreviewed_count(db):
    s, st, _ = db
    make_contribution(s, st, make_consent(s), distinct_image(1), None, status="pending")
    usable, excluded, unreviewed = eligible(s, st, TRAINABLE)
    assert (usable, excluded, unreviewed) == ([], [], 1)
