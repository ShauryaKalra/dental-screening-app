"""FastAPI inference service. Uploads are processed in memory and never written to disk or logs."""
import base64
import io
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

import httpx
import numpy as np
import starlette.formparsers
import torch
from fastapi import FastAPI, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError

from ml.gradcam import gradcam
from ml.model import load_checkpoint
from ml.preprocess import open_image, to_tensor

from . import quality
from .clinics import ClinicLocator
from .config import Settings

log = logging.getLogger("dental")
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MULTIPART_OVERHEAD = 64 * 1024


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


class RateLimiter:
    """Per-client sliding window kept in memory. Behind a reverse proxy, configure it to pass the real client IP."""

    def __init__(self, per_minute: int):
        self.per_minute, self.hits = per_minute, defaultdict(deque)

    def allow(self, key: str) -> bool:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


def create_app(settings: Settings | None = None, http_client: httpx.AsyncClient | None = None) -> FastAPI:
    cfg = settings or Settings()
    # Keep uploads (max 8 MB) in memory: Starlette would otherwise spill anything over 1 MB to a temp file.
    starlette.formparsers.MultiPartParser.spool_max_size = cfg.max_upload_bytes + MULTIPART_OVERHEAD
    advice = json.loads(cfg.advice_path.read_text())
    limiter = RateLimiter(cfg.rate_limit_per_min)

    def advice_for(label: str) -> dict:
        entry = advice["classes"][label]
        return {"summary": entry["summary"], "tips": entry["sections"]["at_home"], "sections": entry["sections"]}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        model, classes, img_size = load_checkpoint(cfg.model_path)
        for p in model.parameters():
            p.requires_grad_(True)       # required by Grad-CAM; the prediction path runs under no_grad
        missing = set(classes) - set(advice["classes"])
        if missing:
            raise RuntimeError(f"advice.json has no entry for: {sorted(missing)}")
        app.state.model, app.state.classes, app.state.img_size = model, classes, img_size
        client = http_client or httpx.AsyncClient(timeout=12, headers={"User-Agent": "dental-screening/0.1 (educational project)"})
        app.state.clinics = ClinicLocator(client, cfg.overpass_url)
        app.state.version = cfg.model_version or (
            f"{cfg.model_path.stem}-{datetime.fromtimestamp(cfg.model_path.stat().st_mtime):%Y-%m}")
        yield
        if http_client is None:
            await client.aclose()

    app = FastAPI(title="Dental Screening API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.allowed_origins), allow_methods=["GET", "POST"],
                       allow_headers=["*"])

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # Refuse oversized bodies before they are parsed, so nothing larger than the in-memory spool is ever read.
        if request.method == "POST":
            length = request.headers.get("content-length")
            if length is None or not length.isdigit():
                return api_error(400, "length_required", "The request must declare its size.")
            if int(length) > cfg.max_upload_bytes + MULTIPART_OVERHEAD:
                return api_error(413, "too_large", f"The image is larger than {cfg.max_upload_bytes // (1024 * 1024)} MB.")
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return api_error(400, "bad_request", "The request was missing the image or was malformed.")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "model_version": app.state.version}

    @app.post("/api/analyze")
    def analyze(request: Request, image: UploadFile, red_flag: Annotated[bool, Form()] = False):
        t0, rid = time.perf_counter(), uuid.uuid4().hex
        ip = request.client.host if request.client else "unknown"

        def done(status: str, body: dict, code: int = 200):
            log.info("request_id=%s status=%s latency_ms=%d model_version=%s", rid, status,
                     (time.perf_counter() - t0) * 1000, app.state.version)
            return JSONResponse(body, status_code=code)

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
                "see_a_dentist": advice["see_a_dentist"], "red_flag": red_flag}
        urgent_advice = {"summary": advice["urgent"]["summary"], "tips": advice["urgent"]["tips"]}
        empty = {"top": None, "urgency": "urgent" if red_flag else None,
                 "advice": urgent_advice if red_flag else None, "heatmap": None}

        issues = quality.check(im, cfg.quality)
        if issues:
            return done("poor_quality", {**base, **empty, "status": "poor_quality", "predictions": [],
                                         "quality": {"ok": False, "issues": issues},
                                         "message": "This photo is hard to read. Please retake it."})

        model, classes = app.state.model, app.state.classes
        x = to_tensor(im, app.state.img_size)
        with torch.no_grad():
            probs = torch.softmax(model(x), 1)[0]
        order = torch.argsort(probs, descending=True).tolist()
        predictions = [{"label": classes[i], "confidence": round(float(probs[i]), 4)} for i in order]
        top_p, margin = float(probs[order[0]]), float(probs[order[0]] - probs[order[1]])

        if top_p < cfg.min_confidence or margin < cfg.min_margin:
            return done("inconclusive", {**base, **empty, "status": "inconclusive", "predictions": predictions,
                                         "quality": {"ok": True, "issues": []},
                                         "message": "The tool could not tell what this photo shows. Try a closer, brighter, sharper photo of one area."})

        label = classes[order[0]]
        entry, own = advice["classes"][label], advice_for(label)
        cam = gradcam(model, x, order[0])
        body = {**base, "status": "ok", "predictions": predictions, "quality": {"ok": True, "issues": []},
                "top": {"label": label, "display_name": entry["display_name"], "confidence": predictions[0]["confidence"]},
                "urgency": "urgent" if red_flag else entry["urgency"],
                "advice": {**own, "summary": advice["urgent"]["summary"] + " " + own["summary"]} if red_flag else own,
                "heatmap": {"mime": "image/png", "data_base64": heatmap_png(cam)}, "message": None}
        return done("ok", body)

    @app.get("/api/nearby-clinics")
    async def nearby_clinics(
        request: Request,
        lat: Annotated[float, Query(ge=-90, le=90)],
        lng: Annotated[float, Query(ge=-180, le=180)],
        radius_m: Annotated[int, Query(ge=500, le=20000)] = cfg.clinic_radius_m,
    ):
        if not limiter.allow(request.client.host if request.client else "unknown"):
            return api_error(429, "rate_limited", "Too many requests. Please wait a minute and try again.")
        # Coordinates are deliberately not logged. Run uvicorn with --no-access-log, which would print the query string.
        return await app.state.clinics.nearby(lat, lng, radius_m)

    return app


app = create_app() if Path(Settings().model_path).exists() else None
