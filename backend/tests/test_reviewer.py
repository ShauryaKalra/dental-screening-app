"""The reviewer area: auth, the labelling flow, and how reviews decide whether a photo may be trained on."""
import time

import pytest
from sqlmodel import select

from backend.app.db import Contribution, Review
from backend.app.reviewer import COOKIE, sign, verify
from ml.labels import review_labels

from .conftest import make_jpeg
from .loop_helpers import distinct_image, make_consent, make_contribution
from .test_privacy import Env

SECRET = "s" * 40


def reviewer_env(tmp_path, **cfg):
    return Env(tmp_path, reviewer_password="pw-123", session_secret=SECRET, cookie_secure=False, **cfg)


def login(e, name="Dr Rao", password="pw-123"):
    return e.client.post("/api/reviewer/login", json={"name": name, "password": password})


def seed(e, n=3, label=None, status="pending"):
    """Kept photos, straight into the database and storage."""
    with e.session() as s:
        cid = make_consent(s)
        return [make_contribution(s, e.client.app.state.storage, cid, distinct_image(i + 50), label, status) for i in range(n)]


# auth

def test_reviewer_area_is_off_without_a_password(tmp_path):
    with Env(tmp_path) as e:
        assert e.client.post("/api/reviewer/login", json={"name": "abc", "password": "x"}).status_code == 503
        assert e.client.get("/api/reviewer/queue").status_code == 503


def test_login_sets_a_locked_down_cookie(tmp_path):
    with Env(tmp_path, reviewer_password="pw-123", session_secret=SECRET, cookie_secure=True) as e:
        r = login(e)
        header = r.headers["set-cookie"].lower()
        assert r.status_code == 200 and COOKIE in header
        assert "httponly" in header and "samesite=strict" in header and "secure" in header and "path=/api/reviewer" in header
        assert r.headers["cache-control"] == "no-store" and "noindex" in r.headers["x-robots-tag"]


def test_wrong_password_and_missing_cookie_are_refused(tmp_path):
    with reviewer_env(tmp_path) as e:
        assert login(e, password="nope").status_code == 401
        for method, path in [("get", "/api/reviewer/me"), ("get", "/api/reviewer/queue"), ("get", "/api/reviewer/overview"),
                             ("get", f"/api/reviewer/photo/{'a' * 32}")]:
            assert getattr(e.client, method)(path).status_code == 401
        assert e.client.post("/api/reviewer/review", json={"contribution_id": "a" * 32, "label": "caries"}).status_code == 401


def test_tampered_and_expired_sessions_are_refused(tmp_path):
    secret = SECRET.encode()
    good = sign(secret, "Dr Rao")
    assert verify(secret, good) == "Dr Rao"
    payload, sig = good.rsplit(".", 1)
    assert verify(secret, f"{payload}.{'0' * len(sig)}") is None
    assert verify(b"another-secret", good) is None
    assert verify(secret, sign(secret, "Dr Rao", now=time.time() - 9 * 3600)) is None        # past the 8 hour limit
    assert verify(secret, "garbage") is None and verify(secret, None) is None
    with reviewer_env(tmp_path) as e:
        e.client.cookies.set(COOKIE, f"{payload}.{'0' * len(sig)}", path="/api/reviewer")
        assert e.client.get("/api/reviewer/me").status_code == 401


def test_login_is_rate_limited(tmp_path):
    with reviewer_env(tmp_path) as e:
        codes = [login(e, password="bad").status_code for _ in range(6)]
        assert codes == [401] * 5 + [429]
        assert login(e).status_code == 429                                    # even the right password waits


def test_logout_ends_the_session(tmp_path):
    with reviewer_env(tmp_path) as e:
        login(e)
        assert e.client.get("/api/reviewer/me").status_code == 200
        e.client.post("/api/reviewer/logout")
        assert e.client.get("/api/reviewer/me").status_code == 401


def test_me_lists_labels_from_the_model_plus_extras(tmp_path):
    with reviewer_env(tmp_path) as e:
        login(e)
        body = e.client.get("/api/reviewer/me").json()
        assert body["labels"] == review_labels(e.client.app.state.classes)
        assert {"healthy", "not_a_teeth_photo", "unclear", "caries"} <= set(body["labels"])
        assert body["name"] == "Dr Rao" and body["reviewers_required"] == 1


# photos

def test_photo_is_served_only_to_reviewers_and_never_cached(tmp_path):
    with reviewer_env(tmp_path) as e:
        (cid,) = seed(e, 1)
        assert e.client.get(f"/api/reviewer/photo/{cid}").status_code == 401
        login(e)
        r = e.client.get(f"/api/reviewer/photo/{cid}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["cache-control"] == "no-store"
        for bad in ("../app.db", "nope", "0" * 32, "%2e%2e%2fapp.db"):
            assert e.client.get(f"/api/reviewer/photo/{bad}").status_code == 404


# labelling

def test_one_reviewer_is_enough_by_default_and_the_photo_leaves_the_queue(tmp_path):
    with reviewer_env(tmp_path) as e:
        ids = seed(e, 2)
        login(e)
        q = e.client.get("/api/reviewer/queue").json()
        assert q["remaining"] == 2 and {i["id"] for i in q["items"]} == set(ids)
        assert "predictions" in q["items"][0] and "consent_id" not in q["items"][0]
        r = e.client.post("/api/reviewer/review", json={"contribution_id": ids[0], "label": "caries", "note": "clear cavity"})
        assert r.json() == {"status": "reviewed", "final_label": "caries"}
        assert e.client.get("/api/reviewer/queue").json()["remaining"] == 1
        with e.session() as s:
            row = s.get(Contribution, ids[0])
            assert row.status == "reviewed" and row.final_label == "caries"


@pytest.mark.parametrize("label,status", [("healthy", "reviewed"), ("not_a_teeth_photo", "reviewed"), ("unclear", "rejected")])
def test_special_labels(tmp_path, label, status):
    with reviewer_env(tmp_path) as e:
        (cid,) = seed(e, 1)
        login(e)
        r = e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": label}).json()
        assert r["status"] == status and r["final_label"] == (None if status == "rejected" else label)


def test_invalid_label_and_unknown_photo(tmp_path):
    with reviewer_env(tmp_path) as e:
        (cid,) = seed(e, 1)
        login(e)
        assert e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": "cancer"}).status_code == 422
        assert e.client.post("/api/reviewer/review", json={"contribution_id": "a" * 32, "label": "caries"}).status_code == 404
        assert e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": "caries", "note": "x" * 501}).status_code == 400


def test_two_reviewers_must_agree_when_two_are_required(tmp_path):
    with reviewer_env(tmp_path, reviewers_required=2) as e:
        (cid,) = seed(e, 1)

        def vote(name, label):
            login(e, name=name)
            return e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": label}).json()

        assert vote("Dr A", "caries")["status"] == "pending"                 # one vote is not enough
        assert vote("Dr B", "calculus")["status"] == "pending"                # a split vote stays pending
        done = vote("Dr C", "caries")                                         # two of three agree: strict majority of at least two
        assert done == {"status": "reviewed", "final_label": "caries"}


def test_a_reviewer_who_changes_their_mind_replaces_their_review(tmp_path):
    with reviewer_env(tmp_path) as e:
        (cid,) = seed(e, 1)
        login(e)
        e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": "caries"})
        r = e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": "calculus", "note": "second look"}).json()
        assert r == {"status": "reviewed", "final_label": "calculus"}
        with e.session() as s:
            reviews = s.exec(select(Review)).all()
            assert len(reviews) == 1 and reviews[0].label == "calculus" and reviews[0].note == "second look"


def test_a_photo_already_reviewed_by_me_is_not_queued_again(tmp_path):
    with reviewer_env(tmp_path, reviewers_required=2) as e:
        (cid,) = seed(e, 1)
        login(e, name="Dr A")
        e.client.post("/api/reviewer/review", json={"contribution_id": cid, "label": "caries"})
        assert e.client.get("/api/reviewer/queue").json()["remaining"] == 0
        login(e, name="Dr B")
        assert e.client.get("/api/reviewer/queue").json()["remaining"] == 1


def test_deleting_a_photo_deletes_its_reviews(tmp_path):
    with reviewer_env(tmp_path) as e:
        cid = e.consent()
        code = e.analyze(make_jpeg(), contribute=True, consent_id=cid).json()["deletion_code"]
        with e.session() as s:
            photo_id = s.exec(select(Contribution)).one().id
        login(e)
        e.client.post("/api/reviewer/review", json={"contribution_id": photo_id, "label": "caries"})
        assert e.client.post("/api/data/delete", json={"code": code}).status_code == 200
        with e.session() as s:
            assert s.exec(select(Review)).all() == [] and s.exec(select(Contribution)).all() == []


def test_overview_reports_counts_and_monitoring(tmp_path):
    with reviewer_env(tmp_path) as e:
        seed(e, 2)
        e.analyze(make_jpeg())
        login(e)
        body = e.client.get("/api/reviewer/overview").json()
        assert body["contributions"] == {"pending": 2, "reviewed": 0, "rejected": 0}
        assert body["model_version"] in body["monitor"] and body["trained_on_since_deleted"] == []
        assert body["monitor"][body["model_version"]]["enough_data"] is False
