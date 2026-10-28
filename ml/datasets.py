"""Several training datasets behind one config file (ml/datasets.json).

Why a config: every dataset has its own folder layout, label meaning, licence and bias. Writing those down in one place lets a
trainer cap how much of a class any one dataset supplies, and lets the report score each dataset on its own, so a shortcut such
as "this camera style means caries" shows up as one dataset scoring very differently from the rest.

Three kinds of dataset are understood:
- "folders": class folders whose names contain the class keyword, like the original Kaggle set (see ml.data.scan_dataset).
- "yolo_boxes": images with a YOLO label file next to them. An image with at least one box gets the dataset's single `label`.
  An image with no boxes is NOT used: no boxes does not mean healthy.
- "single_label": every image under the folder gets the dataset's one `label` (a healthy-teeth set, a set of non-tooth pictures)."""
import json
import random
from dataclasses import dataclass
from pathlib import Path

from ml.data import EXTS, scan_dataset

KINDS = {"folders", "yolo_boxes", "single_label"}
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = Path(__file__).resolve().parent / "datasets.json"


class DatasetConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    name: str
    kind: str
    root: Path
    licence: str
    url: str
    label: str | None = None             # yolo_boxes only: the class every boxed image gets
    max_per_class: int | None = None     # most images this dataset may supply for any one class (None = all)
    enabled: bool = True
    dedupe: bool = True                  # False: one photo per subject, so skip near-duplicate grouping and look-alike removal for it


def load_config(path: Path = DEFAULT_CONFIG, base: Path = ROOT) -> list[Source]:
    """Reads and checks the config. A path in it is relative to `base` (the project folder). Disabled datasets are returned
    but not scanned. Every problem is raised here, not halfway through a training run."""
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise DatasetConfigError(f"cannot read dataset config {path}: {e}") from e
    items = raw.get("datasets") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not items:
        raise DatasetConfigError('the config must be {"datasets": [ ... ]} with at least one dataset')
    out: list[Source] = []
    for i, d in enumerate(items):
        where = f"dataset #{i + 1} ({d.get('name', '?') if isinstance(d, dict) else '?'})"
        if not isinstance(d, dict):
            raise DatasetConfigError(f"{where}: must be an object")
        for key in ("name", "kind", "root", "licence", "url"):
            if not isinstance(d.get(key), str) or not d[key].strip():
                raise DatasetConfigError(f"{where}: '{key}' is required (the licence and source are recorded for every dataset)")
        if d["kind"] not in KINDS:
            raise DatasetConfigError(f"{where}: kind must be one of {sorted(KINDS)}")
        if d["kind"] in ("yolo_boxes", "single_label") and not d.get("label"):
            raise DatasetConfigError(f"{where}: a {d['kind']} dataset needs a 'label'")
        if d["kind"] == "folders" and d.get("label"):
            raise DatasetConfigError(f"{where}: a folders dataset takes its labels from folder names, not a 'label'")
        cap = d.get("max_per_class")
        if cap is not None and (not isinstance(cap, int) or isinstance(cap, bool) or cap < 1):
            raise DatasetConfigError(f"{where}: max_per_class must be a positive whole number or left out")
        if any(s.name == d["name"] for s in out):
            raise DatasetConfigError(f"{where}: the name is used twice")
        out.append(Source(d["name"], d["kind"], (base / d["root"]).resolve(), d["licence"], d["url"], d.get("label"), cap, bool(d.get("enabled", True)), bool(d.get("dedupe", True))))
    return out


def _yolo_rows(src: Source) -> list[tuple[str, str]]:
    rows = []
    for img in sorted(src.root.rglob("*")):
        if img.suffix.lower() not in EXTS or img.parent.name != "images":
            continue
        label_file = img.parent.parent / "yolo" / f"{img.stem}.txt"
        if label_file.is_file() and label_file.stat().st_size > 0:
            rows.append((str(img), src.label))
    return rows


def _single_label_rows(src: Source) -> list[tuple[str, str]]:
    return [(str(p), src.label) for p in sorted(src.root.rglob("*")) if p.suffix.lower() in EXTS and not p.name.startswith(".")]


def cap_per_class(rows: list[tuple[str, str]], cap: int | None, seed: int) -> list[tuple[str, str]]:
    """At most `cap` images per class, chosen with a seeded shuffle so the same seed gives the same choice."""
    if cap is None:
        return rows
    rng = random.Random(seed)
    keep: list[tuple[str, str]] = []
    for c in sorted({lab for _, lab in rows}):
        mine = [r for r in rows if r[1] == c]
        rng.shuffle(mine)
        keep += mine[:cap]
    return sorted(keep)


def _counts(rows: list[tuple[str, str]]) -> dict[str, int]:
    return {c: sum(1 for _, lab in rows if lab == c) for c in sorted({lab for _, lab in rows})}


def scan_sources(sources: list[Source], seed: int = 42) -> tuple[list[tuple[str, str, str]], dict]:
    """(path, label, dataset name) for every usable image of every enabled dataset, plus a summary per dataset."""
    rows: list[tuple[str, str, str]] = []
    summary: dict[str, dict] = {}
    for s in sources:
        if not s.enabled:
            summary[s.name] = {"enabled": False}
            continue
        if not s.root.is_dir():
            raise DatasetConfigError(f"dataset '{s.name}': folder not found: {s.root}")
        found = scan_dataset(s.root) if s.kind == "folders" else _yolo_rows(s) if s.kind == "yolo_boxes" else _single_label_rows(s)
        if not found:
            raise DatasetConfigError(f"dataset '{s.name}': no usable images under {s.root}")
        kept = cap_per_class(found, s.max_per_class, seed)
        rows += [(p, lab, s.name) for p, lab in kept]
        summary[s.name] = {"enabled": True, "licence": s.licence, "url": s.url, "found": _counts(found), "used": _counts(kept)}
    if not rows:
        raise DatasetConfigError("no dataset is enabled")
    return rows, summary
