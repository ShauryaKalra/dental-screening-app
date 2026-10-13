"""Settings, read from environment variables."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from .quality import Thresholds

ROOT = Path(__file__).resolve().parents[2]


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    model_path: Path = field(default_factory=lambda: Path(os.environ.get("MODEL_PATH", ROOT / "ml/artifacts/mobilenetv2_dental.pt")))
    model_version: str | None = field(default_factory=lambda: os.environ.get("MODEL_VERSION"))
    advice_path: Path = Path(__file__).parent / "content" / "advice.json"
    # Placeholders: to be tuned on validation data.
    min_confidence: float = field(default_factory=lambda: _f("MIN_CONFIDENCE", 0.60))
    min_margin: float = field(default_factory=lambda: _f("MIN_MARGIN", 0.15))
    quality: Thresholds = field(default_factory=lambda: Thresholds(
        min_side=int(_f("QUALITY_MIN_SIDE", 224)), blur_min=_f("QUALITY_BLUR_MIN", 40.0),
        dark_max=_f("QUALITY_DARK_MAX", 50.0), bright_min=_f("QUALITY_BRIGHT_MIN", 215.0)))
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",") if o.strip()))
    max_upload_bytes: int = field(default_factory=lambda: int(_f("MAX_UPLOAD_BYTES", 8 * 1024 * 1024)))
    clinic_radius_m: int = field(default_factory=lambda: int(_f("CLINIC_RADIUS_M", 5000)))
    overpass_url: str = field(default_factory=lambda: os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter"))
    rate_limit_per_min: int = field(default_factory=lambda: int(_f("RATE_LIMIT_PER_MIN", 20)))
