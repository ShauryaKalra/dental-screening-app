"""Image decoding and preprocessing. Matches the notebook: RGB, squash-resize (no crop), ImageNet normalisation."""
import io

import numpy as np
import torch
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 50_000_000      # larger than this raises DecompressionBombError instead of exhausting memory

MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


def open_image(data: bytes) -> Image.Image:
    """Decode in memory, apply EXIF orientation, force RGB. The returned image carries no EXIF."""
    im = Image.open(io.BytesIO(data))
    im.load()
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def to_tensor(im: Image.Image, img_size: int) -> torch.Tensor:
    """PIL RGB image -> normalised (1, 3, img_size, img_size) float tensor."""
    small = im.resize((img_size, img_size), Image.Resampling.BILINEAR)
    x = torch.from_numpy(np.asarray(small, dtype=np.uint8).copy()).permute(2, 0, 1).unsqueeze(0)
    return (x.float() / 255 - MEAN) / STD
