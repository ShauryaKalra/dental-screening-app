"""Draws pictures that are clearly not teeth (charts, patterns, screens, noise, plain colours) for the not_a_teeth_photo class.

Why: the model once answered a pie chart and a checkerboard with a confident finding. These are made here from scratch, so there is
no licence to track. Real-world photos of other things come from a separate dataset (see ml/datasets.json).
Usage: python scripts/make_non_tooth.py external-datasets/synthetic-non-tooth 600"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SIZE = 320


def _canvas(rng: np.random.Generator) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    im = Image.new("RGB", (SIZE, SIZE), tuple(int(v) for v in rng.integers(180, 256, 3)))
    return im, ImageDraw.Draw(im)


def _color(rng: np.random.Generator) -> tuple[int, int, int]:
    return tuple(int(v) for v in rng.integers(0, 256, 3))


def bar_chart(rng):
    im, d = _canvas(rng)
    n = int(rng.integers(3, 9))
    w = SIZE // (n + 1)
    for i in range(n):
        h = int(rng.integers(30, SIZE - 40))
        d.rectangle([20 + i * w, SIZE - 20 - h, 20 + i * w + w - 8, SIZE - 20], fill=_color(rng))
    d.line([15, SIZE - 20, SIZE - 10, SIZE - 20], fill=(0, 0, 0), width=2)
    return im


def pie_chart(rng):
    im, d = _canvas(rng)
    cuts = np.sort(rng.uniform(0, 360, int(rng.integers(2, 7))))
    prev = 0.0
    for c in [*cuts, 360.0]:
        d.pieslice([30, 30, SIZE - 30, SIZE - 30], prev, c, fill=_color(rng))
        prev = float(c)
    return im


def line_chart(rng):
    im, d = _canvas(rng)
    for _ in range(int(rng.integers(1, 4))):
        pts = [(x, int(rng.integers(30, SIZE - 30))) for x in range(10, SIZE, SIZE // 10)]
        d.line(pts, fill=_color(rng), width=3)
    d.rectangle([8, 8, SIZE - 8, SIZE - 8], outline=(0, 0, 0))
    return im


def checkerboard(rng):
    n = int(rng.integers(4, 17))
    cell = SIZE // n
    a, b = _color(rng), _color(rng)
    im = Image.new("RGB", (SIZE, SIZE))
    d = ImageDraw.Draw(im)
    for i in range(n):
        for j in range(n):
            d.rectangle([i * cell, j * cell, (i + 1) * cell, (j + 1) * cell], fill=a if (i + j) % 2 == 0 else b)
    return im


def stripes(rng):
    im, d = _canvas(rng)
    k = int(rng.integers(4, 30))
    for i in range(k):
        x = i * SIZE // k
        d.rectangle([x, 0, x + SIZE // k // 2, SIZE], fill=_color(rng)) if rng.random() < 0.5 else d.rectangle([0, x, SIZE, x + SIZE // k // 2], fill=_color(rng))
    return im


def gradient(rng):
    a, b = np.array(_color(rng), float), np.array(_color(rng), float)
    t = np.linspace(0, 1, SIZE)[None, :, None]
    arr = (a * (1 - t) + b * t).repeat(SIZE, 0)
    return Image.fromarray(arr.astype(np.uint8))


def noise(rng):
    return Image.fromarray(rng.integers(0, 256, (SIZE // 4, SIZE // 4, 3), dtype=np.uint8)).resize((SIZE, SIZE), Image.Resampling.NEAREST)


def blobs(rng):
    im, d = _canvas(rng)
    for _ in range(int(rng.integers(5, 25))):
        x, y, r = (int(v) for v in (rng.integers(0, SIZE), rng.integers(0, SIZE), rng.integers(10, 80)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=_color(rng))
    return im.filter(ImageFilter.GaussianBlur(float(rng.integers(0, 6))))


def text_screen(rng):
    im, d = _canvas(rng)
    d.rectangle([0, 0, SIZE, 24], fill=_color(rng))
    for row in range(int(rng.integers(6, 18))):
        y = 34 + row * 16
        for x in range(10, SIZE - 20, 18):
            if rng.random() < 0.8:
                d.rectangle([x, y, x + int(rng.integers(6, 16)), y + 6], fill=(30, 30, 30))
    return im


MAKERS = [bar_chart, pie_chart, line_chart, checkerboard, stripes, gradient, noise, blobs, text_screen]


def main(out: Path, n: int, seed: int = 7) -> int:
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    for i in range(n):
        MAKERS[i % len(MAKERS)](rng).save(out / f"synthetic_{i:04d}.jpg", quality=90)
    return n


if __name__ == "__main__":
    print(main(Path(sys.argv[1]), int(sys.argv[2])), "pictures written")
