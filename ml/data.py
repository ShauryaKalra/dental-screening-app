"""Image hashing, near-duplicate grouping and the original dataset loader. Ported from the course notebook (which is frozen)
so retraining cleans data exactly the way the original model was trained."""
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

HASH_T = 6                       # the notebook's near-duplicate threshold, bits out of 64. Fine for "is this close to that", too loose to chain.
GROUP_T = 2                      # two images are the SAME picture (a re-saved or augmented copy) at this distance or less
LEAK_T = 6                       # nothing in train or validation may be this close to anything in a held-out set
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


def clean_group_ids(H: np.ndarray, labels: np.ndarray, group_t: int = GROUP_T) -> tuple[np.ndarray, np.ndarray]:
    """Groups copies of the same picture and flags groups whose members carry different labels (the same picture filed under two
    classes: genuinely ambiguous, so it is dropped). Returns (group id per image, True where the image is in a conflicting group).

    Why group_t is small: grouping is single-link, so a loose threshold chains look-alike photos into one blob. At 6 bits the course
    notebook's grouping produced a single 2,354-image group spanning all five classes, which was then thrown away as a "conflict",
    taking most calculus and gingivitis photos with it. Leakage is handled separately and without merging, see leak_mask."""
    gid = group_ids(H, group_t)
    conflict = np.zeros(len(gid), dtype=bool)
    for g in np.unique(gid):
        members = gid == g
        if len(set(labels[members])) > 1:
            conflict |= members
    return gid, conflict


def group_split(labels: np.ndarray, gid: np.ndarray, val_frac: float, test_frac: float, seed: int) -> dict[str, np.ndarray]:
    """Splits whole groups, never part of one, keeping each class's share (by images). Returns index arrays for train, val, test."""
    rng = np.random.RandomState(seed)
    out: dict[str, list[int]] = {"train": [], "val": [], "test": []}
    for c in sorted(set(labels)):
        groups = np.unique(gid[labels == c])
        groups = groups[rng.permutation(len(groups))]
        size = {g: int(((gid == g) & (labels == c)).sum()) for g in groups}
        total = sum(size.values())
        want = {"test": test_frac * total, "val": val_frac * total}
        got = {"test": 0, "val": 0}
        for i, g in enumerate(groups):
            members = np.where((gid == g) & (labels == c))[0].tolist()
            left = len(groups) - i
            if left > 2 and got["test"] < want["test"]:
                out["test"] += members; got["test"] += size[g]
            elif left > 1 and got["val"] < want["val"]:
                out["val"] += members; got["val"] += size[g]
            else:
                out["train"] += members
    return {k: np.array(sorted(v), dtype=int) for k, v in out.items()}


def leak_mask(H: np.ndarray, candidates: np.ndarray, held_out: np.ndarray, leak_t: int = LEAK_T) -> np.ndarray:
    """True for each candidate image that has a look-alike (within leak_t bits, any flip or rotation) among the held-out images.
    Those are removed from training instead of being merged into a group, so held-out data stays clean without chaining."""
    if len(candidates) == 0 or len(held_out) == 0:
        return np.zeros(len(candidates), dtype=bool)
    return (min_hamming(H[candidates], H[held_out, 0]) <= leak_t).any(axis=1)


def grouped_by_source(H: np.ndarray, labels: np.ndarray, source: np.ndarray, no_dedupe: set[str], group_t: int = GROUP_T) -> tuple[np.ndarray, np.ndarray]:
    """clean_group_ids, except that images from a `no_dedupe` dataset are never grouped or flagged as conflicts: each is its own group.

    For a dataset known to hold one photo per subject (MIO: file names are subject numbers), a perceptual hash cannot tell front-on
    bite photos of different people apart, so grouping them only drops good, correctly labelled pictures as "conflicts"."""
    gid = np.zeros(len(labels), dtype=int)
    conflict = np.zeros(len(labels), dtype=bool)
    keep = np.where(~np.isin(source, list(no_dedupe)))[0]
    base = 0
    if len(keep):
        g, c = clean_group_ids(H[keep], labels[keep], group_t)
        gid[keep], conflict[keep], base = g, c, int(g.max()) + 1
    skip = np.where(np.isin(source, list(no_dedupe)))[0]
    gid[skip] = base + np.arange(len(skip))
    return gid, conflict


def leak_mask_by_source(H: np.ndarray, candidates: np.ndarray, held_out: np.ndarray, source: np.ndarray, no_dedupe: set[str], leak_t: int = LEAK_T) -> np.ndarray:
    """leak_mask, except that candidates from a `no_dedupe` dataset are never removed as look-alikes (same reason as grouped_by_source)."""
    hit = leak_mask(H, candidates, held_out, leak_t)
    return hit & ~np.isin(source[candidates], list(no_dedupe))
