from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium


def render_pdf_first_page_to_image(pdf_path: Path, output_dir: Path, scale: float = 2.0) -> Path | None:
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(pdf_path))
    if len(pdf) == 0:
        return None

    page = pdf[0]
    image = page.render(scale=scale).to_pil()
    image_path = output_dir / "page_01.png"
    image.save(image_path)
    return image_path


def render_pdf_to_images(pdf_path: Path, output_dir: Path, scale: float = 2.0) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(pdf_path))

    image_paths: list[Path] = []
    for page_index in range(len(pdf)):
        page = pdf[page_index]
        image = page.render(scale=scale).to_pil()
        image_path = output_dir / f"page_{page_index + 1:02d}.png"
        image.save(image_path)
        image_paths.append(image_path)

    return image_paths
