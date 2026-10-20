"""Privacy guarantees: nothing is kept without the opt-in, EXIF and GPS never reach storage, deletion codes work,
retention works. These are the tests that back the promises in the privacy policy."""
import hashlib
import io
import json
import sqlite3
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlmodel import Session, select

from backend.app import contributions
from backend.app.config import Settings
from backend.app.contributions import (
    hash_code,
    new_deletion_code,
    normalise_code,
    purge_expired,
)
from backend.app.db import (
    Consent,
    Contribution,
    Tombstone,
    make_engine,
    migrate,
    utcnow,
)
from backend.app.main import create_app
from backend.app.storage import LocalStorage, S3Storage

from .conftest import make_jpeg

UA = {"User-Agent": "PrivacyTest/1.0 (secret-agent-string)"}


class Env:
    def __init__(self, root: Path, **cfg):
        self.root = root
        self.db = root / "app.db"
        self.photos = root / "photos"
        base = {"database_url": f"sqlite:///{self.db}", "storage_dir": self.photos, "min_confidence": 0.0, "min_margin": 0.0,
                "rate_limit_per_min": 10_000, "delete_rate_limit_per_min": 5}
        self.settings = Settings(**{**base, **cfg})
        self.client: TestClient | None = None

    def __enter__(self):
        self.client = TestClient(create_app(self.settings))
        self.client.__enter__()
        return self

    def __exit__(self, *a):
        self.client.__exit__(*a)

    def consent(self, purposes=("analysis", "model_improvement"), version="draft-0") -> str:
        r = self.client.post("/api/consent", json={"policy_version": version, "purposes": list(purposes)})
        assert r.status_code == 200, r.text
        return r.json()["consent_id"]

    def analyze(self, data: bytes | None = None, **form):
        data = data or make_jpeg()
        return self.client.post("/api/analyze", files={"image": ("p.jpg", data, "image/jpeg")}, headers=UA,
                                data={k: str(v).lower() for k, v in form.items() if v is not None})

    def session(self) -> Session:
        return Session(make_engine(self.settings.database_url))

    def photo_files(self) -> list[Path]:
        return sorted(self.photos.glob("*")) if self.photos.exists() else []

    def counts(self) -> tuple[int, int, int]:
        with self.session() as s:
            return (len(s.exec(select(Contribution)).all()), len(s.exec(select(Tombstone)).all()), len(s.exec(select(Consent)).all()))


@pytest.fixture
def env(tmp_path):
    with Env(tmp_path) as e:
        yield e


def personal_tables(db: Path) -> str:
    """Every table that could hold something about a person. monitor_counts (anonymous running totals) is checked separately."""
    con = sqlite3.connect(db)
    return "\n".join(line for line in con.iterdump() if any(line.startswith(f'INSERT INTO "{t}"') for t in ("consents", "contributions", "tombstones", "reviews")))


def tree_snapshot(*roots: Path) -> dict[str, str]:
    out = {}
    for root in roots:
        for p in sorted(root.rglob("*")) if root.exists() else []:
            if p.is_file():
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# nothing is kept without the opt-in

@pytest.mark.parametrize("case", ["flag_off_with_consent", "flag_on_no_consent_id", "flag_on_unknown_consent", "flag_on_analysis_only_consent",
                                  "flag_on_withdrawn_consent", "flag_missing"])
def test_nothing_written_without_opt_in(env, case):
    full = env.consent()
    analysis_only = env.consent(purposes=("analysis",))
    withdrawn = env.consent()
    with env.session() as s:
        c = s.get(Consent, withdrawn)
        c.withdrawn_at = utcnow()
        s.add(c)
        s.commit()
    form = {
        "flag_off_with_consent": {"contribute": False, "consent_id": full},
        "flag_on_no_consent_id": {"contribute": True},
        "flag_on_unknown_consent": {"contribute": True, "consent_id": "nope"},
        "flag_on_analysis_only_consent": {"contribute": True, "consent_id": analysis_only},
        "flag_on_withdrawn_consent": {"contribute": True, "consent_id": withdrawn},
        "flag_missing": {"consent_id": full},
    }[case]
    tmp_listing = set(Path(tempfile.gettempdir()).iterdir())
    before_files = {k: v for k, v in tree_snapshot(env.root).items() if not k.endswith("app.db")}
    before_counts, before_personal = env.counts(), personal_tables(env.db)
    r = env.analyze(**form)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["deletion_code"] is None
    assert {k: v for k, v in tree_snapshot(env.root).items() if not k.endswith("app.db")} == before_files     # no new or changed file
    assert personal_tables(env.db) == before_personal                  # no row added to any table that could hold personal data
    assert env.counts() == before_counts and env.photo_files() == []
    assert not env.photos.exists()
    assert set(Path(tempfile.gettempdir()).iterdir()) <= tmp_listing    # nothing new in the temp folder either


def test_opt_in_stores_photo_and_record(env):
    cid = env.consent()
    r = env.analyze(contribute=True, consent_id=cid)
    body = r.json()
    code = body["deletion_code"]
    assert code and len(normalise_code(code)) == 16
    files = env.photo_files()
    assert len(files) == 1
    with env.session() as s:
        row = s.exec(select(Contribution)).one()
    assert row.consent_id == cid and row.status == "pending" and row.outcome == "ok" and row.model_version == body["model_version"]
    assert [p["label"] for p in json.loads(row.prediction)] == [p["label"] for p in body["predictions"]]
    assert files[0].name == row.storage_key and files[0].stat().st_mode & 0o777 == 0o600


def test_database_holds_no_ip_user_agent_location_or_the_code_itself(env):
    cid = env.consent()
    code = env.analyze(contribute=True, consent_id=cid).json()["deletion_code"]
    con = sqlite3.connect(env.db)
    dump = "\n".join(con.iterdump())
    for forbidden in ("testclient", "127.0.0.1", "secret-agent-string", "PrivacyTest", code, normalise_code(code)):
        assert forbidden not in dump
    assert hash_code(code) in dump                                    # only the hash is stored
    cols = {c for t in ("consents", "contributions", "tombstones") for (_, c, *_) in con.execute(f"PRAGMA table_info({t})")}
    assert not cols & {"ip", "ip_address", "user_agent", "lat", "lng", "latitude", "longitude", "location", "name", "email", "code"}


def test_poor_quality_photos_can_be_kept_too_and_get_a_code(env):
    cid = env.consent()
    r = env.analyze(make_jpeg(brightness=0.1), contribute=True, consent_id=cid)      # too dark
    assert r.json()["status"] == "poor_quality" and r.json()["deletion_code"]
    with env.session() as s:
        row = s.exec(select(Contribution)).one()
        assert row.outcome == "poor_quality" and "too_dark" in row.quality


def test_inconclusive_photos_can_be_kept_too_and_get_a_code(tmp_path):
    with Env(tmp_path, min_confidence=0.999, min_margin=0.999) as e:
        cid = e.consent()
        r = e.analyze(contribute=True, consent_id=cid)
        assert r.json()["status"] == "inconclusive" and r.json()["deletion_code"]
        with e.session() as s:
            assert s.exec(select(Contribution)).one().outcome == "inconclusive"


def test_storage_failure_never_breaks_the_result(env, monkeypatch):
    cid = env.consent()
    monkeypatch.setattr(env.client.app.state.storage, "put", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    r = env.analyze(contribute=True, consent_id=cid)
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["deletion_code"] is None
    assert env.counts()[0] == 0


def test_orphan_file_is_removed_if_the_record_cannot_be_saved(tmp_path):
    migrate(f"sqlite:///{tmp_path / 'a.db'}")
    storage = LocalStorage(tmp_path / "p")
    with Session(make_engine(f"sqlite:///{tmp_path / 'a.db'}")) as s, pytest.raises(Exception):  # noqa: B017  (no such consent)
        contributions.store_contribution(s, storage, "no-such-consent", b"x", "ok", "v", [], [])
    assert list((tmp_path / "p").glob("*")) == []


# EXIF and GPS

def jpeg_with_gps(orientation=6) -> bytes:
    im = Image.new("RGB", (640, 480), (120, 90, 80))
    for x in range(0, 640, 16):
        for y in range(480):
            im.putpixel((x, y), (20, 20, 20))
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "SecretPhoneMaker"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (12.0, 58.0, 30.0), "E", (77.0, 35.0, 15.0)
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_exif_and_gps_are_stripped_and_orientation_applied(env):
    original = jpeg_with_gps()
    assert b"SecretPhoneMaker" in original and Image.open(io.BytesIO(original)).getexif().get_ifd(0x8825)
    cid = env.consent()
    env.analyze(original, contribute=True, consent_id=cid)
    stored = env.photo_files()[0].read_bytes()
    img = Image.open(io.BytesIO(stored))
    assert len(img.getexif()) == 0 and not img.getexif().get_ifd(0x8825) and b"Exif" not in stored and b"SecretPhoneMaker" not in stored
    assert img.size == (480, 640)                                       # rotated upright (orientation 6), then the tag is gone


# deletion

def test_deletion_code_removes_file_and_row_and_withdraws_consent(env):
    cid = env.consent()
    code = env.analyze(contribute=True, consent_id=cid).json()["deletion_code"]
    assert len(env.photo_files()) == 1
    r = env.client.post("/api/data/delete", json={"code": code.lower().replace("-", " ")})      # forgiving about case and spacing
    assert r.status_code == 200 and r.json() == {"deleted": 1, "consent_withdrawn": True}
    assert env.photo_files() == []
    with env.session() as s:
        assert s.exec(select(Contribution)).all() == []
        assert s.get(Consent, cid).withdrawn_at is not None
        tomb = s.exec(select(Tombstone)).one()
    assert tomb.reason == "user"
    assert env.client.post("/api/data/delete", json={"code": code}).status_code == 422             # one use only


def test_withdrawing_removes_every_photo_given_under_that_consent(env):
    cid = env.consent()
    codes = [env.analyze(make_jpeg(seed=i), contribute=True, consent_id=cid).json()["deletion_code"] for i in range(3)]
    assert len(env.photo_files()) == 3
    assert env.client.post("/api/data/delete", json={"code": codes[1]}).json()["deleted"] == 3
    assert env.photo_files() == []
    with env.session() as s:
        assert sorted(t.reason for t in s.exec(select(Tombstone))) == ["consent_withdrawn", "consent_withdrawn", "user"]
    # and the withdrawn consent cannot be used to keep another photo
    assert env.analyze(contribute=True, consent_id=cid).json()["deletion_code"] is None


def test_other_consents_are_untouched_by_a_deletion(env):
    a, b = env.consent(), env.consent()
    code_a = env.analyze(contribute=True, consent_id=a).json()["deletion_code"]
    env.analyze(make_jpeg(seed=9), contribute=True, consent_id=b)
    env.client.post("/api/data/delete", json={"code": code_a})
    assert len(env.photo_files()) == 1
    with env.session() as s:
        assert s.get(Consent, b).withdrawn_at is None


@pytest.mark.parametrize("code", ["", "x", "ABCD-EFGH", "0000-0000-0000-0000", "A" * 200])
def test_bad_codes_are_rejected(env, code):
    env.client.post("/api/consent", json={"policy_version": "v", "purposes": ["analysis"]})
    r = env.client.post("/api/data/delete", json={"code": code})
    assert r.status_code in (400, 422)


def test_delete_endpoint_is_rate_limited(env):
    codes = [env.client.post("/api/data/delete", json={"code": "0000-0000-0000-0000"}).status_code for _ in range(6)]
    assert codes == [422] * 5 + [429]


def test_codes_are_random_and_formatted():
    codes = {new_deletion_code() for _ in range(200)}
    assert len(codes) == 200 and all(len(c) == 19 and c.count("-") == 3 for c in codes)
    assert hash_code("abcd-efgh-jkmn-pqrs") == hash_code("ABCD EFGH JKMN PQRS")


# consent records

def test_consent_record_has_version_purposes_timestamp_only(env):
    cid = env.consent(version="2026-10-draft")
    with env.session() as s:
        c = s.get(Consent, cid)
    assert c.policy_version == "2026-10-draft" and c.purpose_list == ["analysis", "model_improvement"]
    assert abs((utcnow() - c.created_at).total_seconds()) < 60 and c.withdrawn_at is None
    assert set(Consent.model_fields) == {"id", "policy_version", "purposes", "created_at", "withdrawn_at"}


@pytest.mark.parametrize("body", [{"policy_version": "v", "purposes": ["model_improvement"]}, {"policy_version": "v", "purposes": ["analysis", "ads"]},
                                  {"policy_version": "", "purposes": ["analysis"]}, {"policy_version": "v", "purposes": []}, {"purposes": ["analysis"]}])
def test_invalid_consent_is_refused(env, body):
    assert env.client.post("/api/consent", json=body).status_code in (400, 422)
    assert env.counts()[2] == 0


# retention

def test_retention_job_deletes_only_expired_photos(env):
    cid = env.consent()
    for i in range(3):
        env.analyze(make_jpeg(seed=i), contribute=True, consent_id=cid)
    with env.session() as s:
        rows = list(s.exec(select(Contribution).order_by(Contribution.id)))
        rows[0].created_at = utcnow() - timedelta(days=24 * 30.4375 + 1)      # just past 24 months
        rows[1].created_at = utcnow() - timedelta(days=24 * 30.4375 - 1)      # just inside
        s.add_all(rows[:2])
        s.commit()
        ids = [r.id for r in rows]
        old_id, young_id, fresh_id = ids
    with env.session() as s:
        assert purge_expired(s, env.client.app.state.storage, retention_months=24) == 1
    assert sorted(p.name for p in env.photo_files()) == sorted(f"{i}.jpg" for i in (young_id, fresh_id))
    with env.session() as s:
        assert s.exec(select(Tombstone)).one().contribution_id == old_id
        assert purge_expired(s, env.client.app.state.storage, retention_months=24) == 0     # idempotent


def test_retention_period_is_configurable(env):
    cid = env.consent()
    env.analyze(contribute=True, consent_id=cid)
    with env.session() as s:
        assert purge_expired(s, env.client.app.state.storage, retention_months=1, now=utcnow() + timedelta(days=40)) == 1
    assert env.photo_files() == []


# storage and migrations

def test_local_storage_rejects_path_traversal(tmp_path):
    st = LocalStorage(tmp_path)
    for key in ("../x.jpg", "a/b.jpg", "x.jpg", "g" * 32 + ".jpg", "0" * 32 + ".png"):
        with pytest.raises(ValueError):
            st.put(key, b"x")


class FakeS3:
    def __init__(self):
        self.objects, self.calls = {}, []

    def put_object(self, **kw):
        self.calls.append(kw)
        self.objects[kw["Key"]] = kw["Body"]

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            err = Exception("404")
            err.response = {"Error": {"Code": "404"}}
            raise err


def test_s3_storage_encrypts_at_rest_and_round_trips():
    fake, key = FakeS3(), "a" * 32 + ".jpg"
    st = S3Storage("bucket", client=fake)
    st.put(key, b"data")
    assert fake.calls[0]["ServerSideEncryption"] == "AES256" and fake.calls[0]["Bucket"] == "bucket"
    assert st.get(key) == b"data" and st.exists(key)
    st.delete(key)
    assert not st.exists(key)
    kms = S3Storage("bucket", client=fake, kms_key_id="kid")
    kms.put(key, b"x")
    assert fake.calls[-1]["ServerSideEncryption"] == "aws:kms" and fake.calls[-1]["SSEKMSKeyId"] == "kid"


def test_app_can_run_on_s3_storage(tmp_path):
    fake = FakeS3()
    with Env(tmp_path) as e:
        e.client.app.state.storage = S3Storage("bucket", client=fake)
        cid = e.consent()
        code = e.analyze(contribute=True, consent_id=cid).json()["deletion_code"]
        assert len(fake.objects) == 1 and e.photo_files() == []
        assert e.client.post("/api/data/delete", json={"code": code}).json()["deleted"] == 1
        assert fake.objects == {}


def test_migrations_build_the_same_schema_as_the_models(tmp_path):
    from sqlalchemy import create_engine, inspect
    from sqlmodel import SQLModel
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate(url)
    insp = inspect(create_engine(url))
    for table in ("consents", "contributions", "tombstones", "reviews", "manifests", "model_versions", "monitor_counts"):
        assert {c["name"] for c in insp.get_columns(table)} == {c.name for c in SQLModel.metadata.tables[table].columns}
    migrate(url)                                                         # upgrading twice is harmless


def test_fresh_install_creates_its_data_folder(tmp_path):
    """Regression: the first start on a machine with no data folder used to fail."""
    url = f"sqlite:///{tmp_path / 'does' / 'not' / 'exist' / 'app.db'}"
    migrate(url)
    assert (tmp_path / "does" / "not" / "exist" / "app.db").exists()


def test_monitoring_keeps_only_anonymous_running_totals(env):
    cid = env.consent()
    for i in range(3):
        env.analyze(make_jpeg(seed=i), contribute=False, consent_id=cid)
    env.analyze(make_jpeg(brightness=0.1))
    con = sqlite3.connect(env.db)
    cols = [c for (_, c, *_) in con.execute("PRAGMA table_info(monitor_counts)")]
    assert cols == ["model_version", "day", "status", "label", "conf_bin", "count"]       # nothing that identifies a request
    rows = con.execute("SELECT status, SUM(count) FROM monitor_counts GROUP BY status").fetchall()
    assert dict(rows) == {"ok": 3, "poor_quality": 1}
    assert con.execute("SELECT COUNT(*) FROM monitor_counts").fetchone()[0] <= 4         # one row per distinct bucket, not per request
    dump = "\n".join(con.iterdump())
    assert "request_id" not in dump and "PrivacyTest" not in dump and "127.0.0.1" not in dump
