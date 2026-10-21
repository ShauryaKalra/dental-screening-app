"""The reviewer area: a password-protected page where dental reviewers label kept photos.

MVP auth: one admin password from the environment, a signed cookie (HttpOnly, SameSite=Strict, Secure unless turned off for
local http), and a tight rate limit on login. Everything here is off when REVIEWER_PASSWORD is not set. Upgrade this later."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ml.labels import review_labels

from . import contributions, monitor
from .config import Settings
from .db import Contribution, Review
from .security import client_ip

COOKIE = "reviewer_session"
SESSION_SECONDS = 8 * 3600
ID_RE = re.compile(r"^[0-9a-f]{32}$")


class LoginRequest(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class ReviewRequest(BaseModel):
    contribution_id: str = Field(min_length=32, max_length=32)
    label: str = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=500)


def sign(secret: bytes, name: str, now: float | None = None) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"n": name, "e": int((now or time.time()) + SESSION_SECONDS)}).encode()).decode()
    return f"{payload}.{hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()}"


def verify(secret: bytes, token: str | None, now: float | None = None) -> str | None:
    if not token or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload.encode()))
    except ValueError:
        return None
    return data["n"] if data.get("e", 0) > (now or time.time()) else None


def register(app: FastAPI, cfg: Settings, api_error, login_limiter) -> None:
    secret = (cfg.session_secret or secrets.token_hex(32)).encode()      # without SESSION_SECRET, sessions end when the server restarts

    def guard(request: Request) -> tuple[str | None, JSONResponse | None]:
        if not cfg.reviewer_password:
            return None, api_error(503, "reviewer_disabled", "The reviewer area is not switched on.")
        who = verify(secret, request.cookies.get(COOKIE))
        return (who, None) if who else (None, api_error(401, "not_signed_in", "Please sign in."))

    def quiet(resp):                       # reviewer responses show photos and labels: never cache, never index
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    @app.post("/api/reviewer/login")
    def login(request: Request, body: LoginRequest):
        if not cfg.reviewer_password:
            return quiet(api_error(503, "reviewer_disabled", "The reviewer area is not switched on."))
        if not login_limiter.allow(client_ip(request, cfg.trust_proxy)):
            return quiet(api_error(429, "rate_limited", "Too many attempts. Please wait a minute and try again."))
        if not hmac.compare_digest(hashlib.sha256(body.password.encode()).digest(), hashlib.sha256(cfg.reviewer_password.encode()).digest()):
            return quiet(api_error(401, "wrong_password", "That password is not right."))
        resp = JSONResponse({"name": body.name.strip()})
        resp.set_cookie(COOKIE, sign(secret, body.name.strip()), max_age=SESSION_SECONDS, httponly=True, samesite="strict",
                        secure=cfg.cookie_secure, path="/api/reviewer")
        return quiet(resp)

    @app.post("/api/reviewer/logout")
    def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/api/reviewer")
        return quiet(resp)

    @app.get("/api/reviewer/me")
    def me(request: Request):
        who, err = guard(request)
        if err:
            return quiet(err)
        return quiet(JSONResponse({"name": who, "labels": review_labels(app.state.classes), "reviewers_required": cfg.reviewers_required}))

    @app.get("/api/reviewer/queue")
    def queue(request: Request):
        who, err = guard(request)
        if err:
            return quiet(err)
        with Session(app.state.engine) as s:
            mine = {r.contribution_id for r in s.exec(select(Review).where(Review.reviewer == who))}
            pending = [c for c in s.exec(select(Contribution).where(Contribution.status == "pending").order_by(Contribution.created_at)) if c.id not in mine]
            items = [{"id": c.id, "outcome": c.outcome, "model_version": c.model_version, "predictions": json.loads(c.prediction)[:3],
                      "quality": json.loads(c.quality), "reviews": len(s.exec(select(Review).where(Review.contribution_id == c.id)).all())}
                     for c in pending[:5]]
        return quiet(JSONResponse({"remaining": len(pending), "items": items}))

    @app.get("/api/reviewer/photo/{cid}")
    def photo(request: Request, cid: str):
        _, err = guard(request)
        if err:
            return quiet(err)
        if not ID_RE.match(cid):
            return quiet(api_error(404, "not_found", "No such photo."))
        with Session(app.state.engine) as s:
            row = s.get(Contribution, cid)
            key = row.storage_key if row else None
        if key is None:
            return quiet(api_error(404, "not_found", "No such photo."))
        return quiet(Response(app.state.storage.get(key), media_type="image/jpeg"))

    @app.post("/api/reviewer/review")
    def review(request: Request, body: ReviewRequest):
        who, err = guard(request)
        if err:
            return quiet(err)
        if body.label not in review_labels(app.state.classes):
            return quiet(api_error(422, "invalid_label", "That is not a label you can use."))
        with Session(app.state.engine) as s:
            row = s.get(Contribution, body.contribution_id)
            if row is None:
                return quiet(api_error(404, "not_found", "No such photo."))
            existing = s.exec(select(Review).where(Review.contribution_id == row.id, Review.reviewer == who)).first()
            if existing:
                existing.label, existing.note = body.label, body.note.strip()
                s.add(existing)
            else:
                s.add(Review(id=uuid.uuid4().hex, contribution_id=row.id, reviewer=who, label=body.label, note=body.note.strip()))
            s.commit()
            status = contributions.apply_reviews(s, row, cfg.reviewers_required)
            return quiet(JSONResponse({"status": status, "final_label": row.final_label}))

    @app.get("/api/reviewer/overview")
    def overview(request: Request):
        _, err = guard(request)
        if err:
            return quiet(err)
        with Session(app.state.engine) as s:
            counts = {st: len(s.exec(select(Contribution).where(Contribution.status == st)).all()) for st in ("pending", "reviewed", "rejected")}
            versions = monitor.versions_seen(s)
            return quiet(JSONResponse({"contributions": counts, "model_version": app.state.version,
                                       "monitor": {v: monitor.drift(s, v, cfg.drift_threshold) for v in versions},
                                       "trained_on_since_deleted": monitor.stale_training_check(s)}, ))
