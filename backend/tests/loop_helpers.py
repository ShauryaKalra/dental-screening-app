"""Shared helpers for the learning-loop tests."""
import io
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from sqlmodel import Session, select

from backend.app import contributions
from backend.app.db import Consent, Contribution
from backend.app.storage import Storage
from ml.model import MobileNetClassifier


def distinct_image(seed: int, size: int = 96) -> bytes:
    """A smooth image whose layout depends strongly on the seed, so different seeds are not near-duplicates for dhash."""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(0, 255, (8, 9, 3), dtype=np.uint8)
    im = Image.fromarray(coarse).resize((size, size), Image.Resampling.BICUBIC)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def make_consent(session: Session, purposes=("analysis", "model_improvement")) -> str:
    return contributions.record_consent(session, "draft-0", list(purposes))


def make_contribution(session: Session, storage: Storage, consent_id: str, image: bytes, label: str | None = None, status: str = "reviewed") -> str:
    """Stores a kept photo and sets its review outcome directly (the reviewer API is tested separately)."""
    code = contributions.store_contribution(session, storage, consent_id, image, "ok", "v-test", [{"label": "caries", "confidence": 0.9}], [])
    row = session.exec(select(Contribution).where(Contribution.code_hash == contributions.hash_code(code))).one()
    row.status, row.final_label = status, label if status == "reviewed" else None
    session.add(row)
    session.commit()
    return row.id


def withdraw(session: Session, consent_id: str) -> None:
    from backend.app.db import utcnow
    c = session.get(Consent, consent_id)
    c.withdrawn_at = utcnow()
    session.add(c)
    session.commit()


def tiny_checkpoint(path: Path, classes: list[str], img_size: int = 64, seed: int = 0) -> Path:
    """A small random-weight checkpoint, for tests that must not depend on the real model or on downloads."""
    torch.manual_seed(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": MobileNetClassifier(len(classes), pretrained=False).state_dict(), "classes": classes, "img_size": img_size}, path)
    return path


def write_dataset(root: Path, classes: list[str], per_class: int = 12, size: int = 64) -> Path:
    """Folders named like the real dataset's (the class name appears in the folder name), filled with distinct images."""
    seed = 1000
    for c in classes:
        d = root / f"{c.capitalize()}_images"
        d.mkdir(parents=True, exist_ok=True)
        for i in range(per_class):
            seed += 1
            (d / f"{i}.jpg").write_bytes(distinct_image(seed, size))
    return root
