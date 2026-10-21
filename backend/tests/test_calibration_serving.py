"""The API and the gate divide logits by the checkpoint's temperature, so the confidence users see is honest."""
import torch
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from ml.gate import predict
from ml.model import read_temperature
from ml.registry import version_dir

from .conftest import make_jpeg
from .test_gate_registry import BASELINE, forced_checkpoint, settings


def analyze(tmp_path, version: str, temperature: float):
    cfg = settings(tmp_path, active_model=version)
    path = forced_checkpoint(cfg, version, [], favour="caries")                # always says caries, with a huge margin
    ck = torch.load(path, map_location="cpu")
    ck["temperature"] = temperature
    torch.save(ck, path)
    with TestClient(create_app(Settings(**{**cfg.__dict__, "min_confidence": 0.0, "min_margin": 0.0}))) as c:
        return c.post("/api/analyze", files={"image": ("p.jpg", make_jpeg(), "image/jpeg")}).json()


def test_a_temperature_softens_the_confidence_but_not_the_answer(tmp_path):
    sure = analyze(tmp_path / "a", "t1", 1.0)
    soft = analyze(tmp_path / "b", "t30", 30.0)
    assert sure["top"]["label"] == soft["top"]["label"] == "caries"
    assert sure["top"]["confidence"] > 0.99 and soft["top"]["confidence"] < 0.95
    assert soft["top"]["confidence"] > soft["predictions"][1]["confidence"]


def test_the_gate_scores_with_the_same_temperature(tmp_path):
    cfg = settings(tmp_path)
    path = forced_checkpoint(cfg, "gt", [], favour="caries")
    img = tmp_path / "i.jpg"
    img.write_bytes(make_jpeg())
    plain, _ = predict(path, [(img, "caries")])
    ck = torch.load(path, map_location="cpu")
    ck["temperature"] = 30.0
    torch.save(ck, path)
    assert read_temperature(path) == 30.0
    soft, _ = predict(path, [(img, "caries")])
    assert plain.max() > 0.99 > soft.max() and plain.argmax() == soft.argmax()


def test_the_original_model_is_served_with_temperature_one():
    assert read_temperature(BASELINE) == 1.0
    assert version_dir  # imported for the registry layout used above
