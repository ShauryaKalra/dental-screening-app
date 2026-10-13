import io

import numpy as np
import pytest
import torch
from PIL import Image

from ml.preprocess import MEAN, STD, open_image, to_tensor

from .conftest import make_jpeg


def _encode(im, fmt, **kw):
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


@pytest.mark.parametrize("mode", ["L", "RGBA", "P", "CMYK"])
def test_any_mode_becomes_rgb_tensor(mode):
    im = Image.new("RGB", (300, 200), (200, 100, 50)).convert(mode)
    data = _encode(im, "PNG" if mode != "CMYK" else "JPEG")
    x = to_tensor(open_image(data), 224)
    assert x.shape == (1, 3, 224, 224) and x.dtype == torch.float32 and torch.isfinite(x).all()


def test_normalisation_matches_imagenet_stats():
    white = Image.new("RGB", (64, 64), (255, 255, 255))
    x = to_tensor(white, 224)
    assert torch.allclose(x, (1 - MEAN) / STD * torch.ones(1, 3, 224, 224), atol=1e-5)


def test_squash_resize_keeps_the_whole_frame():
    """Training squashed the full image to 224x224 (no crop); a centre crop would lose the left and right edges."""
    arr = np.zeros((100, 400, 3), dtype=np.uint8)
    arr[:, :20] = (255, 0, 0)          # red left edge
    arr[:, -20:] = (0, 0, 255)         # blue right edge
    x = to_tensor(Image.fromarray(arr), 224)
    raw = (x * STD + MEAN)[0]
    assert raw[0, 100, 3] > 0.8 and raw[2, 100, -4] > 0.8


def test_exif_orientation_is_applied_and_stripped():
    im = open_image(make_jpeg((640, 480), exif_orientation=6))
    assert im.size == (480, 640) and not im.getexif()


def test_preprocessing_is_deterministic():
    data = make_jpeg((500, 500), seed=9)
    assert torch.equal(to_tensor(open_image(data), 224), to_tensor(open_image(data), 224))


def test_decompression_bomb_is_refused():
    big = Image.new("L", (11000, 10000))     # 110 MP: PIL refuses anything over twice the 50 MP cap
    with pytest.raises(Image.DecompressionBombError):
        open_image(_encode(big, "PNG"))
