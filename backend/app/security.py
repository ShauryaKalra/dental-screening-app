"""Hardening: who the client is, rate limits, security headers, and startup checks on the configuration."""
import time
from collections import defaultdict, deque

from fastapi import Request

from .config import Settings

# The API only ever returns JSON or images: nothing may be framed, scripted or embedded.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# The single-page app. Everything is served from our own origin: no third party scripts, styles, fonts or connections.
# style-src-attr allows only the inline style="" attributes React sets for bar widths and heatmap opacity.
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data: blob:; "
           "font-src 'self'; connect-src 'self'; media-src 'none'; object-src 'none'; manifest-src 'self'; "
           "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "geolocation=(self), camera=(self), microphone=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
HSTS = "max-age=31536000; includeSubDomains"


def security_headers(path: str, production: bool) -> dict[str, str]:
    headers = {**BASE_HEADERS, "Content-Security-Policy": API_CSP if path.startswith("/api") else APP_CSP}
    if path.startswith("/api"):
        headers["Cache-Control"] = "no-store"          # results, photos and codes must never sit in a shared cache
    if production:
        headers["Strict-Transport-Security"] = HSTS
    return headers


def client_ip(request: Request, trust_proxy: bool) -> str:
    """The address rate limits are keyed on. X-Forwarded-For is believed only when told a proxy is in front (TRUST_PROXY),
    and then only its last entry, which is the one our own proxy added. Otherwise a visitor could dodge limits by forging it."""
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded.strip():
            return forwarded.split(",")[-1].strip()[:64]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Per-client sliding window kept in memory. One process only: with several workers each has its own counts."""

    MAX_KEYS = 50_000

    def __init__(self, per_minute: int):
        self.per_minute, self.hits = per_minute, defaultdict(deque)

    def allow(self, key: str) -> bool:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        if len(self.hits) > self.MAX_KEYS:                     # forget idle clients so the table cannot grow without bound
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > 60]:
                del self.hits[k]
        return True


def config_problems(cfg: Settings) -> list[str]:
    """What is wrong or weak in the configuration. Always fatal: a wildcard CORS origin. Fatal only in production: the rest."""
    always, prod = [], []
    if "*" in cfg.allowed_origins:
        always.append("ALLOWED_ORIGINS must name the frontend origin, never *")
    if cfg.environment == "production":
        if any("localhost" in o or "127.0.0.1" in o for o in cfg.allowed_origins):
            prod.append("ALLOWED_ORIGINS still points at localhost")
        if "*" in cfg.allowed_hosts:
            prod.append("ALLOWED_HOSTS must list the real host names")
        if cfg.reviewer_password:
            if len(cfg.reviewer_password) < 12:
                prod.append("REVIEWER_PASSWORD must be at least 12 characters")
            if not cfg.session_secret or len(cfg.session_secret) < 32:
                prod.append("SESSION_SECRET must be set to at least 32 random characters when the reviewer page is on")
            if not cfg.cookie_secure:
                prod.append("COOKIE_SECURE must be true")
        if cfg.google_places_api_key and cfg.clinic_provider == "overpass":
            prod.append("a Google key is set but CLINIC_PROVIDER=overpass: remove the key or change the provider")
    return [*always, *prod]
