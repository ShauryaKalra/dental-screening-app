"""The served model must give the same probabilities as the course notebook's own code (tolerance 1e-4)."""
import io
import json
import re
import time
from pathlib import Path

import numpy as np
import pytest
import torch
import torch.nn.functional as F
from PIL import Image
from torch import nn
from torchvision import models

from ml.model import load_checkpoint
from ml.preprocess import open_image, to_tensor

from .conftest import make_jpeg, post

ROOT = Path(__file__).resolve().parents[2]
CKPT = ROOT / "ml/artifacts/mobilenetv2_dental.pt"
NOTEBOOK = next((p for p in (ROOT / "notebooks/dental_cnn_classification.ipynb", ROOT / "dental_cnn_classification.ipynb") if p.exists()), None)


def _cell(nb, needle):
    return next("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code" and needle in "".join(c["source"]))


@pytest.mark.skipif(NOTEBOOK is None, reason="notebook not found")
def test_matches_notebook_code():
    nb = json.loads(NOTEBOOK.read_text())
    ck = torch.load(CKPT, map_location="cpu")
    ns = {"nn": nn, "F": F, "models": models, "torch": torch, "classes": ck["classes"]}
    exec(_cell(nb, "class MobileNetClassifier"), ns)                       # the notebook's own model definition  # noqa: S102
    consts = "\n".join(l for l in _cell(nb, "MEAN = torch.tensor").splitlines() if re.match(r"(MEAN|STD) =", l))
    exec(consts, ns)  # noqa: S102

    ref = ns["MobileNetClassifier"](pretrained=False)
    ref.load_state_dict(ck["state_dict"])
    ref.eval()

    data = make_jpeg((800, 600), seed=3)
    # notebook path: PIL -> RGB -> resize((IMG, IMG), BILINEAR) -> uint8 -> (x/255 - MEAN) / STD
    im = Image.open(io.BytesIO(data)).convert("RGB").resize((ck["img_size"],) * 2, Image.Resampling.BILINEAR)
    x_nb = (torch.from_numpy(np.asarray(im, dtype=np.uint8).copy()).permute(2, 0, 1).float() / 255 - ns["MEAN"]) / ns["STD"]
    with torch.no_grad():
        p_nb = F.softmax(ref(x_nb.unsqueeze(0)), 1)[0]

    model, classes, size = load_checkpoint(CKPT)
    assert classes == ck["classes"] and size == ck["img_size"]
    with torch.no_grad():
        p = F.softmax(model(to_tensor(open_image(data), size)), 1)[0]
    assert torch.allclose(p, p_nb, atol=1e-4), (p, p_nb)


def test_api_probabilities_match_direct_inference(client):
    data = make_jpeg((800, 600), seed=3)
    model, classes, size = load_checkpoint(CKPT)
    with torch.no_grad():
        p = torch.softmax(model(to_tensor(open_image(data), size)), 1)[0]
    got = {x["label"]: x["confidence"] for x in post(client, data).json()["predictions"]}
    for c, v in zip(classes, p.tolist()):
        assert abs(got[c] - v) < 1e-3                      # API rounds to 4 decimals


def test_classes_come_from_checkpoint():
    assert load_checkpoint(CKPT)[1] == ["calculus", "caries", "discoloration", "gingivitis", "ulcer"]


def test_latency_under_5s_for_1280px(client):
    data = make_jpeg((1280, 960))
    post(client, data)                                      # warm-up
    t = time.perf_counter()
    r = post(client, data)
    dt = time.perf_counter() - t
    assert r.status_code == 200 and dt < 5, dt
    print(f"\n1280px analyze latency: {dt * 1000:.0f} ms")
