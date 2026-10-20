"""Image hashing, near-duplicate grouping and the original dataset loader. Ported from the course notebook (which is frozen)
so retraining cleans data exactly the way the original model was trained."""
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

HASH_T = 6                       # near-duplicate threshold, bits out of 64 (same as the notebook)
CLASS_KEYWORDS = {"calculus": "calculus", "caries": "caries", "gingivitis": "gingivitis", "ulcer": "ulcer", "discolor": "discoloration"}
SKIP_KEYWORDS = ("yolo", "hypodontia")
EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
T = Image.Transpose
VARIANTS = [None, T.FLIP_LEFT_RIGHT, T.FLIP_TOP_BOTTOM, T.ROTATE_90, T.ROTATE_180, T.ROTATE_270, T.TRANSPOSE, T.TRANSVERSE]
POP = np.array([i.bit_count() for i in range(256)], dtype=np.uint8)


def dhash(im: Image.Image) -> np.uint64:
    g = np.asarray(im.convert("L").resize((9, 8), Image.Resampling.BILINEAR), dtype=np.int16)
    return np.packbits((g[:, 1:] > g[:, :-1]).flatten()).view(np.uint64)[0]


def variant_hashes(im: Image.Image) -> np.ndarray:
    """Hashes of the 8 flips and rotations of an image, so a rotated copy still counts as a duplicate."""
    return np.array([dhash(im if v is None else im.transpose(v)) for v in VARIANTS], dtype=np.uint64)


def min_hamming(Hq: np.ndarray, Hr: np.ndarray, chunk: int = 128) -> np.ndarray:
    """Smallest bit difference between any flip or rotation of each query image and each reference image."""
    n, m = len(Hq), len(Hr)
    out = np.empty((n, m), dtype=np.int16)
    for s in range(0, n, chunk):
        q = Hq[s:s + chunk]
        best = np.full((len(q), m), 64, dtype=np.int16)
        for v in range(q.shape[1]):
            x = np.ascontiguousarray(q[:, v:v + 1] ^ Hr[None, :])
            d = POP[x.view(np.uint8).reshape(len(q), m, 8)].sum(axis=2, dtype=np.int16)
            best = np.minimum(best, d)
        out[s:s + len(q)] = best
    return out


def group_ids(H: np.ndarray, hash_t: int = HASH_T, links: list[tuple[int, int]] | None = None) -> np.ndarray:
    """Union-find over near-duplicate pairs, plus any extra forced links (for example two photos from the same contributor)."""
    n = len(H)
    parent = np.arange(n)

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    if n:
        D = min_hamming(H, H[:, 0])
        D = np.minimum(D, D.T)
        np.fill_diagonal(D, 64)
        for i, j in np.argwhere((D <= hash_t) & np.triu(np.ones_like(D, dtype=bool), 1)):
            union(int(i), int(j))
    for i, j in links or []:
        union(i, j)
    return np.array([find(i) for i in range(n)])


def prepare(im: Image.Image, img_size: int) -> tuple[np.ndarray, np.ndarray]:
    """RGB, squashed to img_size x img_size bilinear (no crop): the same as training and serving. Returns pixels and hashes."""
    small = im.convert("RGB").resize((img_size, img_size), Image.Resampling.BILINEAR)
    return np.asarray(small, dtype=np.uint8), variant_hashes(small)


def prepare_bytes(data: bytes, img_size: int) -> tuple[np.ndarray, np.ndarray] | None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return prepare(im, img_size)
    except Exception:  # noqa: BLE001  (an unreadable file is skipped, and counted by the caller)
        return None


def scan_dataset(root: Path) -> list[tuple[str, str]]:
    """(path, label) for every image under the original dataset's class folders."""
    rows = []
    for p in sorted(Path(root).rglob("*")):
        if p.suffix.lower() not in EXTS:
            continue
        parts = [x.lower() for x in p.relative_to(root).parts[:-1]]
        if any(k in part for part in parts for k in SKIP_KEYWORDS):
            continue
        label = next((c for part in parts for k, c in CLASS_KEYWORDS.items() if k in part), None)
        if label:
            rows.append((str(p), label))
    return rows


def load_files(paths: list[str], img_size: int, workers: int = 8) -> tuple[list[int], np.ndarray, np.ndarray]:
    """Loads and prepares many files. Returns (indices that loaded, pixels, hashes)."""
    def one(p: str):
        try:
            with Image.open(p) as im:
                return prepare(im, img_size)
        except Exception:  # noqa: BLE001
            return None

    with ThreadPoolExecutor(workers) as ex:
        loaded = list(ex.map(one, paths))
    ok = [i for i, r in enumerate(loaded) if r is not None]
    if not ok:
        return [], np.empty((0, img_size, img_size, 3), np.uint8), np.empty((0, 8), np.uint64)
    return ok, np.stack([loaded[i][0] for i in ok]), np.stack([loaded[i][1] for i in ok])
