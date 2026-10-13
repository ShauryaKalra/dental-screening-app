"""MobileNetV2 classifier. Must match the course notebook exactly or the checkpoint will not load."""
from pathlib import Path

import torch
from torch import nn
from torchvision import models


class MobileNetClassifier(nn.Module):
    def __init__(self, n_cls: int, pretrained: bool = False):
        super().__init__()
        weights = models.MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
        self.features = models.mobilenet_v2(weights=weights).features
        self.head = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(1280, n_cls))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.head(self.features(x))


def load_checkpoint(path: str | Path) -> tuple[MobileNetClassifier, list[str], int]:
    """Returns (model in eval mode, class names, input size). Never downloads anything."""
    ck = torch.load(path, map_location="cpu")
    classes: list[str] = list(ck["classes"])
    model = MobileNetClassifier(len(classes), pretrained=False)
    model.load_state_dict(ck["state_dict"])
    return model.eval(), classes, int(ck["img_size"])
