from __future__ import annotations

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from passport_automation.models import OCRLine


def _rect_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    overlap_x = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    overlap_y = max(0.0, min(ay2, by2) - max(ay1, by1))
    return overlap_x * overlap_y


def _inflate_rect(rect: tuple[float, float, float, float], padding: float) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = rect
    return (
        max(0.0, x1 - padding),
        max(0.0, y1 - padding),
        min(1.0, x2 + padding),
        min(1.0, y2 + padding),
    )


def _candidate_rectangles() -> list[tuple[str, tuple[float, float, float, float]]]:
    candidates: list[tuple[str, tuple[float, float, float, float]]] = []
    sizes = [
        (0.23, 0.085),
        (0.25, 0.09),
        (0.27, 0.095),
    ]
    anchors = [
        ("нижнее поле слева", 0.035, 0.03),
        ("нижнее поле справа", 0.735, 0.03),
        ("верхнее поле справа", 0.735, 0.88),
        ("верхнее поле слева", 0.035, 0.88),
        ("нижнее поле по центру", 0.385, 0.03),
        ("верхнее поле по центру", 0.385, 0.88),
    ]

    for width, height in sizes:
        for name, x, y in anchors:
            x2 = min(0.98, x + width)
            y2 = min(0.98, y + height)
            candidates.append((name, (x, y, x2, y2)))
    return candidates


def choose_barcode_placement(lines: list[OCRLine]) -> tuple[str, tuple[float, float, float, float]]:
    occupied = [(line.x, line.y, line.x + line.width, line.y + line.height) for line in lines]
    padded = [_inflate_rect(box, 0.012) for box in occupied]

    best_name = "нижнее поле справа"
    best_rect = (0.735, 0.03, 0.985, 0.12)
    best_score = float("inf")
    for name, rect in _candidate_rectangles():
        hard_overlap = sum(_rect_overlap(rect, box) for box in occupied)
        soft_overlap = sum(_rect_overlap(rect, box) for box in padded)
        score = hard_overlap * 10000 + soft_overlap * 1500
        if score < best_score:
            best_name = name
            best_rect = rect
            best_score = score

    return best_name, best_rect


def _normalize_page_rotation(page) -> None:
    if (page.rotation or 0) % 360:
        page.transfer_rotation_to_content()


def stamp_pdf_with_barcode(
    source_pdf: Path,
    barcode_image: Path,
    output_pdf: Path,
    first_page_lines: list[OCRLine],
) -> tuple[Path, str]:
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    placement_name, rect = choose_barcode_placement(first_page_lines)

    reader = PdfReader(str(source_pdf))
    writer = PdfWriter()
    writer.append_pages_from_reader(reader)

    for page in writer.pages:
        _normalize_page_rotation(page)

    first_page = writer.pages[0]
    page_width = float(first_page.mediabox.width)
    page_height = float(first_page.mediabox.height)

    overlay_buffer = BytesIO()
    c = canvas.Canvas(overlay_buffer, pagesize=(page_width, page_height))
    x1, y1, x2, y2 = rect
    width = (x2 - x1) * page_width
    height = (y2 - y1) * page_height
    x = x1 * page_width
    y = y1 * page_height
    c.setFillColorRGB(1, 1, 1)
    c.roundRect(x - 4, y - 4, width + 8, height + 8, 8, stroke=0, fill=1)
    c.drawImage(
        ImageReader(str(barcode_image)),
        x,
        y,
        width=width,
        height=height,
        preserveAspectRatio=True,
        mask="auto",
    )
    c.save()
    overlay_buffer.seek(0)
    overlay_page = PdfReader(overlay_buffer).pages[0]

    first_page.merge_page(overlay_page)

    with output_pdf.open("wb") as fp:
        writer.write(fp)

    return output_pdf, placement_name
