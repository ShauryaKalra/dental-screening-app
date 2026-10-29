"""Image-quality gate. Thresholds are placeholders, tunable through environment variables."""
from dataclasses import dataclass

import numpy as np
from PIL import Image

ANALYSIS_SIDE = 512     # blur is measured at a fixed size so the score does not depend on the phone's resolution


@dataclass(frozen=True)
class Thresholds:
    min_side: int = 128
    blur_min: float = 40.0         # variance of the Laplacian below this -> too blurry
    dark_max: float = 50.0         # mean grey level (0-255) below this -> too dark
    bright_min: float = 215.0      # mean grey level above this -> too bright


MESSAGES = {
    "too_small": "The image is too small. Please use a larger photo.",
    "too_blurry": "The photo looks blurry. Hold the phone steady and tap to focus.",
    "too_dark": "The photo is too dark. Try again in better light.",
    "too_bright": "The photo is too bright. Avoid flash glare and direct sunlight.",
}


def laplacian_variance(gray: np.ndarray) -> float:
    g = gray.astype(np.float32)
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    return float(lap.var())


def measure(im: Image.Image) -> dict[str, float]:
    w, h = im.size
    scale = ANALYSIS_SIDE / max(w, h)
    small = im.convert("L")
    if scale < 1:
        small = small.resize((max(3, round(w * scale)), max(3, round(h * scale))), Image.Resampling.BILINEAR)
    gray = np.asarray(small)
    return {"min_side": float(min(w, h)), "blur": laplacian_variance(gray), "brightness": float(gray.mean())}


def check(im: Image.Image, t: Thresholds) -> list[dict[str, str]]:
    m = measure(im)
    codes = []
    if m["min_side"] < t.min_side:
        codes.append("too_small")
    elif m["blur"] < t.blur_min:                 # a tiny image is blurry by construction; report one problem at a time
        codes.append("too_blurry")
    if m["brightness"] < t.dark_max:
        codes.append("too_dark")
    elif m["brightness"] > t.bright_min:
        codes.append("too_bright")
    return [{"code": c, "message": MESSAGES[c]} for c in codes]
