"""Grad-CAM for the MobileNet classifier. Uses autograd.grad so no parameter .grad is touched (safe under concurrent requests)."""
import numpy as np
import torch
import torch.nn.functional as F

from .model import MobileNetClassifier


def gradcam(model: MobileNetClassifier, x: torch.Tensor, target: int) -> np.ndarray:
    """Returns a (H, W) float array in [0, 1] at the input resolution."""
    with torch.enable_grad():
        feats = model.features(x)                      # last block of the backbone
        logit = model.head(feats)[0, target]
        (grad,) = torch.autograd.grad(logit, feats)
    weights = grad.mean((2, 3), keepdim=True)          # gradient-weighted channel average
    cam = F.relu((weights * feats).sum(1, keepdim=True)).detach()
    cam = F.interpolate(cam, size=x.shape[-2:], mode="bilinear", align_corners=False)[0, 0]
    cam = (cam - cam.min()) / (cam.max() - cam.min() + 1e-8)
    return cam.numpy()
