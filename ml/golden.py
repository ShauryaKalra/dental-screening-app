"""The golden set: dentist-labelled phone photos that are never trained on and only ever added to.

Layout (ml/golden/):  images/<sha256>.jpg   versions/v1.json, v2.json, ...
Each version file lists every item and carries the hash of its parent, so a removed, swapped or edited item is detected.
Adding is the only operation: `extend` writes a new version that contains all the old items plus the new ones."""
import hashlib
import io
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from ml.preprocess import open_image

REPO = Path(__file__).resolve().parents[1]
# GOLDEN_DIR lets a dev set live somewhere else (ml/golden-dev) so it can never mix into the real, add-only golden set.
ROOT = Path(os.environ["GOLDEN_DIR"]) if os.environ.get("GOLDEN_DIR") else Path(__file__).parent / "golden"
if not ROOT.is_absolute():
    ROOT = REPO / ROOT
GATE_MINIMUM = 100          # below this many images the gate can only recommend


class GoldenError(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _content_hash(items: list[dict], parent: str | None) -> str:
    return _sha(json.dumps({"items": sorted(items, key=lambda i: i["sha256"]), "parent": parent}, sort_keys=True).encode())


def versions(root: Path = ROOT) -> list[Path]:
    return sorted((Path(root) / "versions").glob("v*.json"), key=lambda p: int(p.stem[1:])) if (Path(root) / "versions").exists() else []


def load(root: Path = ROOT, version: int | None = None) -> dict:
    files = versions(root)
    if not files:
        return {"version": 0, "items": [], "parent": None, "hash": None}
    path = files[-1] if version is None else Path(root) / "versions" / f"v{version}.json"
    return json.loads(path.read_text())


def verify(root: Path = ROOT) -> dict:
    """Checks the whole chain: hashes of every version, parent links, nothing removed, every image intact. Raises GoldenError."""
    previous: dict | None = None
    for path in versions(root):
        v = json.loads(path.read_text())
        if v["hash"] != _content_hash(v["items"], v["parent"]):
            raise GoldenError(f"{path.name} was edited")
        if previous is not None:
            if v["parent"] != previous["hash"]:
                raise GoldenError(f"{path.name} does not follow {previous['version']}")
            kept = {(i["sha256"], i["label"]) for i in v["items"]}
            if not {(i["sha256"], i["label"]) for i in previous["items"]} <= kept:
                raise GoldenError(f"{path.name} dropped or relabelled an earlier item")
        elif v["parent"] is not None:
            raise GoldenError("the first version must have no parent")
        previous = v
    latest = load(root)
    for item in latest["items"]:
        f = Path(root) / "images" / f"{item['sha256']}.jpg"
        if not f.exists() or _sha(f.read_bytes()) != item["sha256"]:
            raise GoldenError(f"image {item['sha256'][:10]} is missing or changed")
    return latest


def extend(new_items: list[tuple[Path, str]], allowed_labels: set[str], note: str, root: Path = ROOT) -> dict:
    """Adds photos as a new version. Images are re-encoded from decoded pixels, so EXIF and GPS never enter the set."""
    root = Path(root)
    current = verify(root) if versions(root) else load(root)
    have = {i["sha256"] for i in current["items"]}
    fresh = []
    for path, label in new_items:
        if label not in allowed_labels:
            raise GoldenError(f"unknown label {label!r}")
        buf = io.BytesIO()
        open_image(Path(path).read_bytes()).save(buf, "JPEG", quality=95)
        data = buf.getvalue()
        sha = _sha(data)
        if sha in have or any(f["sha256"] == sha for f in fresh):
            continue
        fresh.append({"sha256": sha, "label": label, "data": data})
    if not fresh:
        raise GoldenError("nothing new to add")
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "versions").mkdir(parents=True, exist_ok=True)
    for f in fresh:
        (root / "images" / f"{f['sha256']}.jpg").write_bytes(f.pop("data"))
    items = [*current["items"], *fresh]
    parent = current["hash"]
    version = current["version"] + 1
    doc = {"version": version, "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "note": note, "parent": parent,
           "hash": _content_hash(items, parent), "items": items}
    (root / "versions" / f"v{version}.json").write_text(json.dumps(doc, indent=1))
    return doc


def seed_from_folder(src: Path, allowed_labels: set[str], root: Path = ROOT, note: str = "seed") -> dict:
    """src/<label>/*.jpg. For the first 30 to 50 phone photos."""
    items = [(p, d.name) for d in sorted(Path(src).iterdir()) if d.is_dir() for p in sorted(d.iterdir())
             if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
    return extend(items, allowed_labels, note, root)


def files(root: Path = ROOT) -> list[tuple[Path, str]]:
    """(image path, label) for the latest verified version."""
    return [(Path(root) / "images" / f"{i['sha256']}.jpg", i["label"]) for i in verify(root)["items"]]


def hashes(root: Path = ROOT, img_size: int = 224):
    """Near-duplicate hashes of the golden images, used to keep look-alikes out of training."""
    import numpy as np

    from ml.data import prepare
    out = [prepare(Image.open(p), img_size)[1] for p, _ in files(root)]
    return np.stack(out) if out else np.empty((0, 8), np.uint64)


if __name__ == "__main__":
    import argparse

    from ml.labels import review_labels
    from ml.model import load_checkpoint
    ap = argparse.ArgumentParser(description="Golden set tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed", help="add photos from a folder laid out as <folder>/<label>/*.jpg")
    s.add_argument("folder", type=Path); s.add_argument("--checkpoint", type=Path, required=True); s.add_argument("--note", default="seed")
    sub.add_parser("verify")
    sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "seed":
        classes = load_checkpoint(a.checkpoint)[1]
        d = seed_from_folder(a.folder, set(review_labels(classes)) - {"unclear"}, note=a.note)
        print(f"golden v{d['version']}: {len(d['items'])} images")
    elif a.cmd == "verify":
        d = verify()
        print(f"ok: v{d['version']}, {len(d['items'])} images")
    else:
        d = load()
        print(f"v{d['version']}: {len(d['items'])} images (gate can pass from {GATE_MINIMUM})")
