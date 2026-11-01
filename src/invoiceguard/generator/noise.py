"""Turn a rendered PDF into a scan-like image with a chosen noise level."""

import random
from pathlib import Path
from typing import cast

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageEnhance, ImageFilter

# level → (dpi, max rotation in degrees, blur radius, contrast, speckle share, JPEG quality or None)
NOISE_LEVELS: dict[str, tuple[int, float, float, float, float, int | None]] = {
    "clean": (150, 0.0, 0.0, 1.0, 0.0, None),
    "mild": (130, 1.5, 0.6, 0.9, 0.002, 85),
    "heavy": (110, 4.0, 1.2, 0.7, 0.01, 50),
}


def rasterize(pdf_path: Path, dpi: int) -> Image.Image:
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        image = pdf[0].render(scale=dpi / 72).to_pil().convert("L")
    finally:
        pdf.close()
    return cast(Image.Image, image)


def degrade(image: Image.Image, level: str, rng: random.Random) -> Image.Image:
    _, max_rot, blur, contrast, speckle, _ = NOISE_LEVELS[level]
    if max_rot:
        image = image.rotate(
            rng.uniform(-max_rot, max_rot),
            expand=True,
            fillcolor=255,
            resample=Image.Resampling.BICUBIC,
        )
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if contrast != 1.0:
        image = ImageEnhance.Contrast(image).enhance(contrast)
    if speckle:
        pixels = np.array(image)
        noise_rng = np.random.default_rng(rng.randrange(2**32))
        mask = noise_rng.random(pixels.shape) < speckle
        pixels[mask] = noise_rng.integers(0, 256, mask.sum(), dtype=np.uint8)
        image = Image.fromarray(pixels)
    return image


def pdf_to_noisy_image(pdf_path: Path, out_stem: Path, level: str, rng: random.Random) -> Path:
    """Write a PNG (clean) or JPEG (mild/heavy) next to out_stem and return its path."""
    dpi, *_, quality = NOISE_LEVELS[level]
    image = degrade(rasterize(pdf_path, dpi), level, rng)
    if quality is None:
        path = out_stem.with_suffix(".png")
        image.save(path, optimize=True)
    else:
        path = out_stem.with_suffix(".jpg")
        image.save(path, quality=quality)
    return path
