"""Settings, read from environment variables."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from .quality import Thresholds

ROOT = Path(__file__).resolve().parents[2]


def _data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", ROOT / "data"))


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    model_path: Path = field(default_factory=lambda: Path(os.environ.get("MODEL_PATH", ROOT / "ml/artifacts/mobilenetv2_dental.pt")))
    active_model: str | None = field(default_factory=lambda: os.environ.get("ACTIVE_MODEL") or None)       # a registry version id; rollback is changing this
    registry_dir: Path = field(default_factory=lambda: Path(os.environ.get("MODEL_REGISTRY_DIR", ROOT / "ml/artifacts")))
    model_version: str | None = field(default_factory=lambda: os.environ.get("MODEL_VERSION"))
    advice_path: Path = Path(__file__).parent / "content" / "advice.json"
    # Placeholders: to be tuned on validation data.
    min_confidence: float = field(default_factory=lambda: _f("MIN_CONFIDENCE", 0.60))
    min_margin: float = field(default_factory=lambda: _f("MIN_MARGIN", 0.15))
    quality: Thresholds = field(default_factory=lambda: Thresholds(
        min_side=int(_f("QUALITY_MIN_SIDE", 128)), blur_min=_f("QUALITY_BLUR_MIN", 40.0),
        dark_max=_f("QUALITY_DARK_MAX", 50.0), bright_min=_f("QUALITY_BRIGHT_MIN", 215.0)))
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",") if o.strip()))
    max_upload_bytes: int = field(default_factory=lambda: int(_f("MAX_UPLOAD_BYTES", 8 * 1024 * 1024)))
    clinic_radius_m: int = field(default_factory=lambda: int(_f("CLINIC_RADIUS_M", 5000)))
    clinic_provider: str = field(default_factory=lambda: os.environ.get("CLINIC_PROVIDER", "auto"))      # auto, google, overpass, maps_link
    clinic_cache_ttl_s: float = field(default_factory=lambda: _f("CLINIC_CACHE_TTL_S", 600))
    google_places_api_key: str | None = field(default_factory=lambda: os.environ.get("GOOGLE_PLACES_API_KEY") or None, repr=False)
    geocode_url: str = field(default_factory=lambda: os.environ.get("GEOCODE_URL", "https://nominatim.openstreetmap.org/search"))
    geocode_country: str = field(default_factory=lambda: os.environ.get("GEOCODE_COUNTRY", "in"))
    overpass_url: str = field(default_factory=lambda: os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter"))
    rate_limit_per_min: int = field(default_factory=lambda: int(_f("RATE_LIMIT_PER_MIN", 20)))
    policy_version: str = field(default_factory=lambda: os.environ.get("POLICY_VERSION", "draft-0"))
    # Storage for opted-in photos and the consent / contribution records. Nothing is written unless the user opts in.
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", f"sqlite:///{_data_dir() / 'app.db'}"))
    storage_backend: str = field(default_factory=lambda: os.environ.get("STORAGE_BACKEND", "local"))      # local or s3
    storage_dir: Path = field(default_factory=lambda: _data_dir() / "contributions")
    s3_bucket: str | None = field(default_factory=lambda: os.environ.get("S3_BUCKET") or None)
    s3_endpoint_url: str | None = field(default_factory=lambda: os.environ.get("S3_ENDPOINT_URL") or None)
    s3_region: str | None = field(default_factory=lambda: os.environ.get("S3_REGION") or None)
    s3_kms_key_id: str | None = field(default_factory=lambda: os.environ.get("S3_KMS_KEY_ID") or None)
    # [[PLACEHOLDER]] retention period: 24 months until the owner confirms it
    retention_months: int = field(default_factory=lambda: int(_f("RETENTION_MONTHS", 24)))
    delete_rate_limit_per_min: int = field(default_factory=lambda: int(_f("DELETE_RATE_LIMIT_PER_MIN", 5)))
    # The learning loop. Reviewers needed to agree before a photo may be trained on: 1 for now, 2 later.
    reviewers_required: int = field(default_factory=lambda: int(_f("REVIEWERS_REQUIRED", 1)))
    retrain_min_new: int = field(default_factory=lambda: int(_f("RETRAIN_MIN_NEW", 100)))                 # new reviewed photos that make a retrain due
    retrain_max_age_days: int = field(default_factory=lambda: int(_f("RETRAIN_MAX_AGE_DAYS", 30)))         # or this long since the last model, if there is anything new
    gate_max_recall_drop: float = field(default_factory=lambda: _f("GATE_MAX_RECALL_DROP", 0.05))
    drift_threshold: float = field(default_factory=lambda: _f("DRIFT_THRESHOLD", 0.15))
    # Reviewer page: one admin password for the MVP. Unset means the reviewer routes are off.
    reviewer_password: str | None = field(default_factory=lambda: os.environ.get("REVIEWER_PASSWORD") or None, repr=False)
    session_secret: str | None = field(default_factory=lambda: os.environ.get("SESSION_SECRET") or None, repr=False)
    cookie_secure: bool = field(default_factory=lambda: os.environ.get("COOKIE_SECURE", "true").lower() != "false")
    # Hardening. "dev" is relaxed; "production" turns the warnings below into startup errors and adds HSTS.
    environment: str = field(default_factory=lambda: os.environ.get("ENVIRONMENT", "dev").lower())
    global_rate_limit_per_min: int = field(default_factory=lambda: int(_f("RATE_LIMIT_GLOBAL_PER_MIN", 240)))      # every route, per client
    trust_proxy: bool = field(default_factory=lambda: os.environ.get("TRUST_PROXY", "false").lower() == "true")    # read X-Forwarded-For from a reverse proxy
    allowed_hosts: tuple[str, ...] = field(default_factory=lambda: tuple(
        h.strip() for h in os.environ.get("ALLOWED_HOSTS", "*").split(",") if h.strip()))
    serve_frontend: bool = field(default_factory=lambda: os.environ.get("SERVE_FRONTEND", "false").lower() == "true")
    frontend_dir: Path = field(default_factory=lambda: Path(os.environ.get("FRONTEND_DIR", ROOT / "frontend/dist")))
    log_format: str = field(default_factory=lambda: os.environ.get("LOG_FORMAT", "json"))                          # json or text
    log_level: str = field(default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO").upper())
