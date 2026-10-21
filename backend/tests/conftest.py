import io
import os
import tempfile

# Set before the app modules are imported: every Settings() built during the tests writes only under this folder,
# never into the project's own data/ directory.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="dental-test-")
# The tests must not depend on which model is currently promoted: an empty registry means they always use the original checkpoint.
os.environ["MODEL_REGISTRY_DIR"] = tempfile.mkdtemp(prefix="dental-test-registry-")
os.environ.pop("ACTIVE_MODEL", None)
os.environ["RATE_LIMIT_GLOBAL_PER_MIN"] = "100000"      # the global ceiling gets its own tests with explicit values

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter

from backend.app.config import Settings
from backend.app.main import create_app


def make_jpeg(size=(640, 480), blur=0, brightness=1.0, exif_orientation=None, fmt="JPEG", seed=0) -> bytes:
    """Sharp, mid-brightness synthetic photo: smoothed noise plus hard edges."""
    rng = np.random.default_rng(seed)
    arr = rng.integers(60, 200, (size[1], size[0], 3), dtype=np.uint8)
    arr[:, ::16] = 20
    arr[::16, :] = 230
    arr = (arr * brightness).clip(0, 255).astype(np.uint8)
    im = Image.fromarray(arr)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    buf = io.BytesIO()
    kw = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kw["exif"] = exif
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def post(client, data: bytes, name="photo.jpg", mime="image/jpeg", **form):
    return client.post("/api/analyze", files={"image": (name, data, mime)}, data={k: str(v).lower() for k, v in form.items()})


@pytest.fixture(scope="session")
def client():
    # thresholds open wide so the synthetic image always reaches an "ok" result; real thresholds are tested separately
    cfg = Settings(min_confidence=0.0, min_margin=0.0, rate_limit_per_min=10_000)
    with TestClient(create_app(cfg)) as c:
        yield c


@pytest.fixture
def strict_client():
    cfg = Settings(min_confidence=0.999, min_margin=0.999, rate_limit_per_min=10_000)
    with TestClient(create_app(cfg)) as c:
        yield c
