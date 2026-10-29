import json
import logging
import os
import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app

from .conftest import make_jpeg, post

ADVICE = json.loads((Path(__file__).parents[1] / "app/content/advice.json").read_text())


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["model_version"]


def test_valid_image_shape(client):
    r = post(client, make_jpeg())
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok" and d["quality"] == {"ok": True, "issues": []}
    preds = d["predictions"]
    assert [p["label"] for p in preds] and len(preds) == 5
    assert preds == sorted(preds, key=lambda p: -p["confidence"])
    assert abs(sum(p["confidence"] for p in preds) - 1) < 1e-2
    assert d["top"]["label"] == preds[0]["label"]
    assert d["urgency"] in {"routine", "soon"}          # the model alone never produces "urgent"
    assert d["heatmap"]["mime"] == "image/png" and len(d["heatmap"]["data_base64"]) > 100
    assert d["disclaimer"] and d["advice"]["tips"]


def test_png_and_webp_accepted(client):
    for fmt, mime in (("PNG", "image/png"), ("WEBP", "image/webp")):
        assert post(client, make_jpeg(fmt=fmt), mime=mime).status_code == 200


def test_exif_rotated_phone_photo(client):
    # 640x480 stored with orientation 6 means the real photo is 480x640; must decode and not be rejected
    r = post(client, make_jpeg((640, 480), exif_orientation=6))
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_oversize_413(client):
    assert post(client, b"\xff\xd8\xff" + b"0" * (9 * 1024 * 1024)).status_code == 413


def test_wrong_type_415(client):
    assert post(client, b"hello, this is text", name="a.jpg", mime="image/jpeg").status_code == 415
    assert post(client, b"%PDF-1.4 ...", name="a.pdf", mime="application/pdf").status_code == 415


def test_corrupt_422(client):
    good = make_jpeg()
    r = post(client, good[:60] + b"\x00" * 200)
    assert r.status_code == 422 and r.json()["error"]["code"] == "undecodable"


def test_missing_image_400(client):
    assert client.post("/api/analyze", data={"red_flag": "false"}).status_code == 400


def test_blurry_rejected(client):
    d = post(client, make_jpeg(blur=8)).json()
    assert d["status"] == "poor_quality"
    assert [i["code"] for i in d["quality"]["issues"]] == ["too_blurry"]
    assert d["top"] is None and d["heatmap"] is None and d["advice"] is None and d["urgency"] is None


def test_dark_and_small_rejected(client):
    assert "too_dark" in [i["code"] for i in post(client, make_jpeg(brightness=0.1)).json()["quality"]["issues"]]
    assert "too_small" in [i["code"] for i in post(client, make_jpeg((100, 100))).json()["quality"]["issues"]]


def test_inconclusive(strict_client):
    d = post(strict_client, make_jpeg()).json()
    assert d["status"] == "inconclusive" and len(d["predictions"]) == 5
    assert d["top"] is None and d["heatmap"] is None and d["advice"] is None


def test_red_flag_forces_urgent(client):
    d = post(client, make_jpeg(), red_flag=True).json()
    assert d["urgency"] == "urgent"
    assert d["advice"]["summary"].startswith(ADVICE["urgent"]["summary"])


def test_red_flag_survives_poor_quality_and_inconclusive(client, strict_client):
    for c, img in ((client, make_jpeg(blur=8)), (strict_client, make_jpeg())):
        d = post(c, img, red_flag=True).json()
        assert d["status"] != "ok" and d["urgency"] == "urgent" and d["advice"]["summary"] == ADVICE["urgent"]["summary"]


def test_rate_limit_429():
    c = TestClient(create_app(Settings(min_confidence=0, min_margin=0, rate_limit_per_min=3)))
    with c:
        codes = [post(c, make_jpeg((300, 300))).status_code for _ in range(5)]
    assert codes[:3] == [200] * 3 and codes[3:] == [429] * 2


def test_cors_only_for_configured_origin(client):
    ok = client.options("/api/analyze", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    bad = client.options("/api/analyze", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers


def test_no_uploads_written_to_disk_or_logs(client, tmp_path, monkeypatch, caplog):
    import tempfile
    # TemporaryFile unlinks itself on creation, so a directory listing can't show a spill; watch the rollover instead.
    rollovers = []
    real = tempfile.SpooledTemporaryFile.rollover
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", lambda self: (rollovers.append(1), real(self))[1])
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    cwd_before = set(os.listdir("."))
    big = make_jpeg((2400, 1800))
    assert len(big) > 1024 * 1024                    # over Starlette's default 1 MB in-memory limit
    with caplog.at_level(logging.DEBUG):
        for img in (big, make_jpeg(blur=8), b"junk"):
            post(client, img)
    assert rollovers == [], "an upload spilled to a temp file on disk"
    assert list(tmp_path.iterdir()) == [] and set(os.listdir(".")) == cwd_before
    analysis = [r for r in caplog.records if r.name == "dental" and r.getMessage() == "analysis"]
    assert analysis, "no request logs were written"
    for rec in analysis:
        assert re.fullmatch(r"[0-9a-f]{32}", rec.request_id) and rec.status in {"ok", "inconclusive", "poor_quality"} and isinstance(rec.latency_ms, int)
        assert re.fullmatch(r"\S+", rec.model_version)


def test_advice_copy_rules():
    """No 'you have' anywhere; 'diagnosis' only inside the disclaimer, where it is negated."""
    text = json.dumps({k: v for k, v in ADVICE.items() if k != "disclaimer"}).lower()
    assert "you have" not in text and "diagnos" not in text
    assert "not a diagnosis" in ADVICE["disclaimer"].lower()
    assert {v["urgency"] for v in ADVICE["classes"].values()} <= {"routine", "soon"}


def test_advice_review_matches_text():
    """Fails if the advice text is edited without a new dentist sign-off and re-stamp (python -m backend.app.advice_review --stamp)."""
    from backend.app.advice_review import is_reviewed
    assert is_reviewed(ADVICE), "advice.json changed since the dentist approved it; get it re-reviewed, then re-stamp"
    assert not is_reviewed({**ADVICE, "disclaimer": ADVICE["disclaimer"] + " edited"})


def test_response_says_whether_advice_is_reviewed(client):
    assert post(client, make_jpeg()).json()["advice_reviewed"] is True


def test_look_alike_notes():
    """Tartar and gum inflammation are easy to mix up in photos, so each one's advice says so. The note is plain text, no claims."""
    for label in ("calculus", "gingivitis"):
        note = ADVICE["classes"][label]["look_alike"]
        assert "look alike" in note and "dentist" in note
    assert all("look_alike" not in v for k, v in ADVICE["classes"].items() if k not in ("calculus", "gingivitis"))


def test_look_alike_reaches_the_response(client):
    """The API passes the note through when the class has one, and null otherwise."""
    d = post(client, make_jpeg()).json()
    if d["status"] == "ok":
        assert "look_alike" in d["advice"]


def test_advice_has_no_medicines_or_brands():
    text = json.dumps(ADVICE).lower()
    for word in ("chlorhexidine", "ibuprofen", "paracetamol", "antibiotic", "antiseptic", "gel", "tablet", "prescri"):
        assert word not in text, word


def test_advice_sections_in_response(client):
    a = post(client, make_jpeg()).json()["advice"]
    assert set(a["sections"]) == {"about", "at_home", "avoid", "see_dentist"}
    assert a["tips"] == a["sections"]["at_home"]


def test_decompression_bomb_gets_422(client):
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("L", (11000, 10000)).save(buf, "PNG")
    r = post(client, buf.getvalue(), name="a.png", mime="image/png")
    assert r.status_code == 422


def test_policy_version_and_contribute_field(client):
    assert client.get("/api/policy-version").json() == {"policy_version": "draft-0"}
    body = post(client, make_jpeg(), contribute=True).json()
    assert body["deletion_code"] is None            # storage arrives in phase 4


def test_unhandled_error_uses_error_shape(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import main
    from backend.app.config import Settings
    app = main.create_app(Settings(rate_limit_per_min=10_000))
    with TestClient(app, raise_server_exceptions=False) as c:
        monkeypatch.setattr(main.quality, "check", lambda *a: 1 / 0)
        r = post(c, make_jpeg())
    assert r.status_code == 500 and r.json()["error"]["code"] == "server_error"
