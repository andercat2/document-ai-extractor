from __future__ import annotations

from pathlib import Path

import barcode
from barcode.writer import ImageWriter


def resolve_barcode_font() -> Path | None:
    package_root = Path(barcode.__file__).resolve().parent
    font_path = package_root / "fonts" / "DejaVuSansMono.ttf"
    return font_path if font_path.exists() else None


def generate_code128_png(value: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    code128 = barcode.get("code128", value, writer=ImageWriter())
    font_path = resolve_barcode_font()
    options = {
        "module_height": 14.0,
        "module_width": 0.3,
        "font_size": 10,
        "text_distance": 4,
        "quiet_zone": 3.0,
        "dpi": 300,
    }
    if font_path is not None:
        options["font_path"] = str(font_path)
    else:
        # In a damaged or incomplete bundle we still want the barcode image
        # instead of crashing on missing font resources.
        options["write_text"] = False

    saved_path = code128.save(
        str(output_path.with_suffix("")),
        options=options,
    )
    return Path(saved_path)
