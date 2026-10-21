"""FastAPI inference service. Uploads are processed in memory and never written to disk or logs."""
import base64
import io
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
import numpy as np
import starlette.formparsers
import torch
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlmodel import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ml.gradcam import gradcam
from ml.labels import NO_ADVICE
from ml.model import load_checkpoint, read_temperature
from ml.preprocess import open_image, to_tensor
from ml.registry import ensure_baseline, resolve_model

from . import contributions, monitor, quality, reviewer
from .advice_review import is_reviewed
from .clinics import ClinicService, choose_provider
from .config import Settings
from .db import make_engine, migrate
from .frontend import mount_frontend
from .geocode import GeocodeError, Geocoder
from .logs import setup_logging
from .security import RateLimiter, client_ip, config_problems, security_headers
from .storage import make_storage

log = logging.getLogger("dental")
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MULTIPART_OVERHEAD = 64 * 1024
JSON_BODY_MAX = 4096


class ClinicRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_m: int = Field(default=5000, ge=500, le=25_000)
    limit: int = Field(default=10, ge=1, le=20)


class ConsentRequest(BaseModel):
    policy_version: str = Field(min_length=1, max_length=40)
    purposes: list[str] = Field(min_length=1, max_length=4)


class DeleteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class GeocodeRequest(BaseModel):
    query: str = Field(min_length=2, max_length=100)


def api_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def sniff_mime(data: bytes) -> str | None:
    """Identify the format from magic bytes; the client-supplied content type is not trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def heatmap_png(cam: np.ndarray) -> str:
    """Jet-coloured RGBA layer whose opacity follows the activation, so the frontend can fade it over the photo."""
    jet = lambda c: np.clip(1.5 - np.abs(4 * cam - c), 0, 1)       # standard closed-form approximation of "jet"
    rgba = np.stack([jet(3), jet(2), jet(1), np.clip(cam * 1.2, 0, 1) * 0.9], axis=-1)
    buf = io.BytesIO()
    Image.fromarray((rgba * 255).astype(np.uint8), "RGBA").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def create_app(settings: Settings | None = None, http_client: httpx.AsyncClient | None = None) -> FastAPI:
    cfg = settings or Settings()
    setup_logging(cfg.log_level, cfg.log_format)
    if problems := config_problems(cfg):
        raise RuntimeError("Unsafe configuration: " + "; ".join(problems))
    production = cfg.environment == "production"
    # Keep uploads (max 8 MB) in memory: Starlette would otherwise spill anything over 1 MB to a temp file.
    starlette.formparsers.MultiPartParser.spool_max_size = cfg.max_upload_bytes + MULTIPART_OVERHEAD
    advice = json.loads(cfg.advice_path.read_text())
    advice_reviewed = is_reviewed(advice)          # false the moment the advice text differs from what a dentist approved
    limiter = RateLimiter(cfg.rate_limit_per_min)
    delete_limiter = RateLimiter(cfg.delete_rate_limit_per_min)      # much tighter: deletion codes must not be guessable by trial
    logging.getLogger("httpx").setLevel(logging.WARNING)      # httpx logs full request URLs, which can carry a typed place name

    def advice_for(label: str) -> dict:
        entry = advice["classes"][label]
        return {"summary": entry["summary"], "tips": entry["sections"]["at_home"], "sections": entry["sections"],
                "look_alike": entry.get("look_alike")}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ckpt_path, version = resolve_model(cfg)          # ACTIVE_MODEL, else the registry pointer, else the original checkpoint
        model, classes, img_size = load_checkpoint(ckpt_path)
        app.state.temperature = read_temperature(ckpt_path)      # 1.0 for the original model
        for p in model.parameters():
            p.requires_grad_(True)       # required by Grad-CAM; the prediction path runs under no_grad
        missing = set(classes) - set(advice["classes"]) - NO_ADVICE
        if missing:
            raise RuntimeError(f"advice.json has no entry for: {sorted(missing)}")
        app.state.model, app.state.classes, app.state.img_size = model, classes, img_size
        migrate(cfg.database_url)
        app.state.engine = make_engine(cfg.database_url)
        app.state.storage = make_storage(cfg.storage_backend, cfg.storage_dir, cfg.s3_bucket, cfg.s3_endpoint_url, cfg.s3_region, cfg.s3_kms_key_id)
        client = http_client or httpx.AsyncClient(timeout=12, headers={"User-Agent": "dental-screening/0.1 (educational project)"})
        app.state.clinics = ClinicService(choose_provider(cfg.clinic_provider, client, cfg.google_places_api_key, cfg.overpass_url),
                                          cfg.clinic_cache_ttl_s)
        app.state.geocoder = Geocoder(client, cfg.geocode_url, cfg.geocode_country)
        app.state.version = version
        with Session(app.state.engine) as s:
            ensure_baseline(s, cfg)
        yield
        app.state.engine.dispose()
        if http_client is None:
            await client.aclose()

    app = FastAPI(title="Dental Screening API", lifespan=lifespan, docs_url=None if production else "/api/docs",
                  openapi_url=None if production else "/api/openapi.json")
    # CORS: only the named frontend origin(s), only the methods and header the app uses, no cookies across origins.
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.allowed_origins), allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type"], allow_credentials=False, max_age=600)

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # Refuse oversized bodies before they are parsed, so nothing larger than the in-memory spool is ever read.
        if request.method == "POST":
            length = request.headers.get("content-length")
            if length is None or not length.isdigit():
                return api_error(400, "length_required", "The request must declare its size.")
            if request.url.path != "/api/analyze":
                if int(length) > JSON_BODY_MAX:
                    return api_error(413, "too_large", "That request is too large.")
            elif int(length) > cfg.max_upload_bytes + MULTIPART_OVERHEAD:
                return api_error(413, "too_large", f"The image is larger than {cfg.max_upload_bytes // (1024 * 1024)} MB.")
        return await call_next(request)

    global_limiter = RateLimiter(cfg.global_rate_limit_per_min)

    @app.middleware("http")
    async def limit_everything(request: Request, call_next):
        # A ceiling on every route (health, policy, reviewer, static files), on top of the stricter per-route limits.
        if not global_limiter.allow(client_ip(request, cfg.trust_proxy)):
            resp = api_error(429, "rate_limited", "Too many requests. Please wait a minute and try again.")
            resp.headers["Retry-After"] = "60"
            return resp
        return await call_next(request)

    if "*" not in cfg.allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(cfg.allowed_hosts))

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        # Outermost, so even a 413, 429 or crash response carries the headers.
        resp = await call_next(request)
        for k, v in security_headers(request.url.path, production).items():
            resp.headers.setdefault(k, v)
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return api_error(400, "bad_request", "The request was missing the image or was malformed.")

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.error("unhandled", extra={"error_type": type(exc).__name__})      # type only: messages could echo user data
        resp = api_error(500, "server_error", "Something went wrong on our side. Please try again.")
        # Starlette builds this response outside the middleware stack, so the security headers are added here as well.
        for k, v in security_headers(request.url.path, production).items():
            resp.headers.setdefault(k, v)
        return resp

    @app.get("/api/policy-version")
    def policy_version():
        return {"policy_version": cfg.policy_version}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "model_version": app.state.version}

    @app.post("/api/analyze")
    def analyze(request: Request, image: UploadFile, red_flag: Annotated[bool, Form()] = False,
                contribute: Annotated[bool, Form()] = False, consent_id: Annotated[str | None, Form()] = None):
        t0, rid = time.perf_counter(), uuid.uuid4().hex
        ip = client_ip(request, cfg.trust_proxy)

        def keep_photo(outcome: str, predictions: list[dict], quality_codes: list[str]) -> str | None:
            """Only with the opt-in flag AND a live consent record that includes model improvement. Failure never breaks the result."""
            if not contribute:
                return None
            try:
                with Session(app.state.engine) as session:
                    if not contributions.may_store(session, consent_id):
                        return None
                    jpeg = io.BytesIO()
                    im.save(jpeg, "JPEG", quality=90)      # re-encoded from decoded pixels: EXIF and GPS are gone
                    return contributions.store_contribution(session, app.state.storage, consent_id, jpeg.getvalue(), outcome,
                                                            app.state.version, predictions, quality_codes)
            except Exception as e:  # noqa: BLE001  (a storage problem must never break the screening result)
                log.error("could not keep contributed photo", extra={"error_type": type(e).__name__})
                return None

        def done(status: str, body: dict, label: str | None = None, conf: float | None = None):
            log.info("analysis", extra={"request_id": rid, "status": status, "latency_ms": int((time.perf_counter() - t0) * 1000),
                                        "model_version": app.state.version})
            try:                                 # aggregate counts only: no image, no request id, no time finer than a day
                with Session(app.state.engine) as session:
                    monitor.record(session, app.state.version, status, label, conf)
            except Exception as e:  # noqa: BLE001  (monitoring must never break a result)
                log.error("monitor failed", extra={"error_type": type(e).__name__})
            return JSONResponse(body)

        if not limiter.allow(ip):
            return api_error(429, "rate_limited", "Too many requests. Please wait a minute and try again.")
        data = image.file.read(cfg.max_upload_bytes + 1)
        if len(data) > cfg.max_upload_bytes:
            return api_error(413, "too_large", f"The image is larger than {cfg.max_upload_bytes // (1024 * 1024)} MB.")
        if sniff_mime(data) not in ALLOWED_MIME:
            return api_error(415, "unsupported_type", "Please upload a JPEG, PNG or WebP image.")
        try:
            im = open_image(data)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            return api_error(422, "undecodable", "That image could not be read. Please try another photo.")
        finally:
            del data

        base = {"request_id": rid, "model_version": app.state.version, "disclaimer": advice["disclaimer"],
                "see_a_dentist": advice["see_a_dentist"], "advice_reviewed": advice_reviewed, "red_flag": red_flag,
                "deletion_code": None}      # set in phase 4, only when `contribute` is true and the photo is stored
        urgent_advice = {"summary": advice["urgent"]["summary"], "tips": advice["urgent"]["tips"]}
        empty = {"top": None, "urgency": "urgent" if red_flag else None,
                 "advice": urgent_advice if red_flag else None, "heatmap": None}

        issues = quality.check(im, cfg.quality)
        if issues:
            base["deletion_code"] = keep_photo("poor_quality", [], [i["code"] for i in issues])
            return done("poor_quality", {**base, **empty, "status": "poor_quality", "predictions": [],
                                         "quality": {"ok": False, "issues": issues},
                                         "message": "This photo is hard to read. Please retake it."})

        model, classes = app.state.model, app.state.classes
        x = to_tensor(im, app.state.img_size)
        with torch.no_grad():
            probs = torch.softmax(model(x) / app.state.temperature, 1)[0]
        order = torch.argsort(probs, descending=True).tolist()
        predictions = [{"label": classes[i], "confidence": round(float(probs[i]), 4)} for i in order]
        top_p, margin = float(probs[order[0]]), float(probs[order[0]] - probs[order[1]])

        if top_p < cfg.min_confidence or margin < cfg.min_margin:
            base["deletion_code"] = keep_photo("inconclusive", predictions, [])
            return done("inconclusive", {**base, **empty, "status": "inconclusive", "predictions": predictions,
                                         "quality": {"ok": True, "issues": []},
                                         "message": "The tool could not tell what this photo shows. Try a closer, brighter, sharper photo of one area."},
                        label=classes[order[0]], conf=top_p)

        label = classes[order[0]]
        if label in NO_ADVICE:                   # the model is confident this is not a photo of teeth: no finding, ask for a retake
            base["deletion_code"] = keep_photo("poor_quality", predictions, ["not_teeth"])
            return done("poor_quality", {**base, **empty, "status": "poor_quality", "predictions": [],
                                         "quality": {"ok": False, "issues": [{"code": "not_teeth", "message": "This does not look like a photo of teeth."}]},
                                         "message": "This does not look like a photo of teeth. Please retake it."}, label=label, conf=top_p)

        base["deletion_code"] = keep_photo("ok", predictions, [])
        entry, own = advice["classes"][label], advice_for(label)
        cam = gradcam(model, x, order[0])
        body = {**base, "status": "ok", "predictions": predictions, "quality": {"ok": True, "issues": []},
                "top": {"label": label, "display_name": entry["display_name"], "confidence": predictions[0]["confidence"]},
                "urgency": "urgent" if red_flag else entry["urgency"],
                "advice": {**own, "summary": advice["urgent"]["summary"] + " " + own["summary"]} if red_flag else own,
                "heatmap": {"mime": "image/png", "data_base64": heatmap_png(cam)}, "message": None}
        return done("ok", body, label=label, conf=top_p)

    def limited(request: Request) -> JSONResponse | None:
        if limiter.allow(client_ip(request, cfg.trust_proxy)):
            return None
        return api_error(429, "rate_limited", "Too many requests. Please wait a minute and try again.")

    @app.post("/api/consent")
    def consent(request: Request, body: ConsentRequest):
        if (blocked := limited(request)) is not None:
            return blocked
        if not set(body.purposes) <= contributions.PURPOSES or "analysis" not in body.purposes:
            return api_error(422, "invalid_purposes", "The consent must include analysis, and only known purposes.")
        with Session(app.state.engine) as session:
            return {"consent_id": contributions.record_consent(session, body.policy_version, body.purposes)}

    @app.post("/api/data/delete")
    def delete_data(request: Request, body: DeleteRequest):
        if not delete_limiter.allow(client_ip(request, cfg.trust_proxy)):
            return api_error(429, "rate_limited", "Too many attempts. Please wait a minute and try again.")
        with Session(app.state.engine) as session:
            removed = contributions.delete_by_code(session, app.state.storage, body.code)
        if removed is None:
            return api_error(422, "code_not_found", "That deletion code was not recognised.")
        return {"deleted": removed, "consent_withdrawn": True}

    # Coordinates travel in the POST body so they never reach an access log, and nothing here logs a body.
    @app.post("/api/clinics")
    async def clinics(request: Request, body: ClinicRequest):
        return limited(request) or await app.state.clinics.nearby(body.lat, body.lng, body.radius_m, body.limit)

    @app.post("/api/geocode")
    async def geocode(request: Request, body: GeocodeRequest):
        if (blocked := limited(request)) is not None:
            return blocked
        try:
            hit = await app.state.geocoder.find(body.query.strip())
        except GeocodeError:
            return api_error(500, "geocoder_unavailable", "The place lookup is not available right now.")
        if hit is None:
            return api_error(422, "place_not_found", "We could not find that place.")
        return hit

    reviewer.register(app, cfg, api_error, RateLimiter(5))      # login: 5 attempts a minute per client
    if cfg.serve_frontend:
        mount_frontend(app, cfg.frontend_dir, api_error)         # last, so it never shadows an API route

    return app


app = create_app() if Path(Settings().model_path).exists() else None
