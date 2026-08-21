from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from passport_automation.extractors import extract_manufacturer, normalize_text
from passport_automation.models import OCRLine, PageOCR, PartRegistryRecord


DETAIL_KEYWORDS = ("днищ", "заглуш", "фланец", "зш")

CERTIFICATE_RE = re.compile(
    r"(?:ПС|ПАСПОРТ(?:\s+КАЧЕСТВА)?|СЕРТИФИКАТ(?:\s+КАЧЕСТВА)?)\s*(?:№|N[º°ОO]?)?\s*([A-ZА-ЯЁ0-9-]+)",
    re.IGNORECASE,
)
STANDARD_RE = re.compile(
    r"\b(?:ГОСТ\s*\d{3,6}(?:[-.]\d{2,4})+|ОСТ\s*\d+(?:[-.]\d+)+|ТУ\s*\d+(?:[-.]\d+)+|АТК\s*\d+(?:[-.]\d+)+)\b",
    re.IGNORECASE,
)
STEEL_RE = re.compile(r"\b(?:К\d{2}/)?(?:0?9Г2С|12Х18Н10Т)(?:-[IVXІV]+)?\b", re.IGNORECASE)
DIAMETER_THICKNESS_RE = re.compile(r"\b(\d{2,4})\s*[xхXХ]\s*(\d{1,3}(?:[,.]\d+)?)\b")
DISH_SIZE_RE = re.compile(r"\b(?:ДШ\s*)?(\d{3,4})\s*\(\s*(\d{1,3}(?:[,.]\d+)?)\s*\)")
MARKING_HEAT_RE = re.compile(r"(?:№|N[º°ОO]?)\s*([A-ZА-ЯЁ0-9-]{4,})", re.IGNORECASE)


@dataclass(frozen=True)
class _PlacedText:
    page_number: int
    line: OCRLine
    text: str


def extract_part_registry_records(source_file: Path, pages: list[PageOCR]) -> list[PartRegistryRecord]:
    placed_lines = _placed_lines(pages)
    text_lines = [item.text for item in placed_lines]
    full_text = "\n".join(text_lines)
    if not _looks_like_detail_passport(source_file, full_text):
        return []

    manufacturer = _normalize_manufacturer(full_text, extract_manufacturer(text_lines))
    certificate_number = _extract_certificate_number(source_file, text_lines)
    product_name = (
        _extract_marker_value_from_placed(placed_lines, "наименование изделия")
        or _extract_marker_value_from_placed(placed_lines, "наименование товара")
        or _extract_marker_value(text_lines, "наименование изделия")
        or _extract_marker_value(text_lines, "наименование товара")
    )
    material_value = (
        _extract_marker_value_from_placed(placed_lines, "марка стали")
        or _extract_marker_value(text_lines, "марка стали")
        or _extract_marker_value_from_placed(placed_lines, "материал:")
        or _extract_marker_value(text_lines, "материал:")
    )
    standard_value = (
        _extract_marker_value_from_placed(placed_lines, "стандарт")
        or _extract_marker_value(text_lines, "стандарт")
    )
    header_positions = _detect_header_positions(placed_lines)
    semifinished_heat = _extract_semifinished_heat_or_batch(placed_lines)
    marked_records = _extract_marked_detail_records(
        source_file=source_file,
        pages=pages,
        placed_lines=placed_lines,
        product_name=product_name,
        material_value=material_value,
        standard_value=standard_value,
        manufacturer=manufacturer,
        certificate_number=certificate_number,
        quantity_x=header_positions.get("quantity"),
    )
    if marked_records:
        return marked_records

    row_groups = _extract_table_row_groups(placed_lines)

    if not row_groups:
        row_groups = [_fallback_row_group(source_file, placed_lines)]

    records: list[PartRegistryRecord] = []
    for position, row_group in enumerate(row_groups, start=1):
        row_text = " ".join(item.text for item in row_group)
        designation = _extract_designation(source_file, row_group, product_name)
        if not designation:
            continue

        detail_name = _extract_detail_name(designation, product_name, full_text)
        outer_diameter, wall_thickness = _extract_dimensions(source_file, designation, detail_name)
        quantity = _extract_quantity(row_group, header_positions.get("quantity"), designation) or "1"
        heat_or_batch = semifinished_heat or _extract_heat_or_batch(row_group, header_positions.get("heat")) or "-"
        steel = _extract_steel(row_group, header_positions.get("steel"), material_value, designation)
        manufacture_standard = _extract_manufacture_standard(
            designation,
            row_text,
            product_name,
            source_file.name,
            material_value,
            standard_value,
        )

        records.append(
            PartRegistryRecord(
                source_name=source_file.name,
                source_file=str(source_file),
                drawing_position=str(position),
                detail_designation=designation,
                detail_name=detail_name or "-",
                outer_diameter_mm=outer_diameter or "-",
                wall_thickness_mm=wall_thickness or "-",
                quantity=quantity,
                manufacturer=manufacturer or "-",
                certificate_number=certificate_number or "-",
                heat_or_batch_number=heat_or_batch,
                steel_grade_standard=steel or "-",
                manufacture_standard=manufacture_standard or "-",
                extraction_status=_build_status(
                    designation=designation,
                    detail_name=detail_name,
                    quantity=quantity,
                    manufacturer=manufacturer,
                    certificate_number=certificate_number,
                    steel=steel,
                    manufacture_standard=manufacture_standard,
                ),
            )
        )

    return records


def _extract_marked_detail_records(
    source_file: Path,
    pages: list[PageOCR],
    placed_lines: list[_PlacedText],
    product_name: str,
    material_value: str,
    standard_value: str,
    manufacturer: str,
    certificate_number: str,
    quantity_x: float | None,
) -> list[PartRegistryRecord]:
    rows = [item for item in placed_lines if _is_marked_detail_row(item.text)]
    if len(rows) < 2:
        return []

    page_images = {page.page_number: page.image_path for page in pages}
    rows.sort(key=lambda item: (item.page_number, -item.line.y))
    quantities = _extract_marked_row_quantities(
        page_image=page_images.get(rows[0].page_number),
        row_items=rows,
        quantity_x=quantity_x,
    )

    base_designation = _designation_from_filename(source_file)
    detail_name = _extract_detail_name(base_designation or product_name, product_name, "\n".join(item.text for item in placed_lines))
    outer_diameter, wall_thickness = _extract_dimensions(source_file, base_designation, detail_name)
    steel = _extract_steel([], None, material_value, "") or _extract_steel([], None, "", base_designation)
    manufacture_standard = _extract_manufacture_standard(base_designation, product_name, standard_value, source_file.name, material_value)

    records: list[PartRegistryRecord] = []
    for index, row in enumerate(rows, start=1):
        heat = _extract_heat_from_marking(row.text) or _nearby_heat_value(placed_lines, row)
        quantity = quantities.get(id(row), "")
        records.append(
            PartRegistryRecord(
                source_name=source_file.name,
                source_file=str(source_file),
                drawing_position=str(index),
                detail_designation=base_designation or _cleanup_designation(row.text),
                detail_name=detail_name or "-",
                outer_diameter_mm=outer_diameter or "-",
                wall_thickness_mm=wall_thickness or "-",
                quantity=quantity or "1",
                manufacturer=manufacturer or "-",
                certificate_number=certificate_number or "-",
                heat_or_batch_number=heat or "-",
                steel_grade_standard=steel or "-",
                manufacture_standard=manufacture_standard or "-",
                extraction_status=_build_status(
                    designation=base_designation or row.text,
                    detail_name=detail_name,
                    quantity=quantity,
                    manufacturer=manufacturer,
                    certificate_number=certificate_number,
                    steel=steel,
                    manufacture_standard=manufacture_standard,
                ),
            )
        )
    return records


def _placed_lines(pages: list[PageOCR]) -> list[_PlacedText]:
    placed: list[_PlacedText] = []
    for page in pages:
        for line in page.lines:
            text = normalize_text(line.text)
            if text:
                placed.append(_PlacedText(page.page_number, line, text))
    return placed


def _looks_like_detail_passport(source_file: Path, full_text: str) -> bool:
    haystack = normalize_text(f"{source_file.name}\n{full_text}").lower()
    return any(keyword in haystack for keyword in DETAIL_KEYWORDS)


def _normalize_manufacturer(full_text: str, extracted: str) -> str:
    lower = normalize_text(full_text).lower()
    if "комплект" in lower and "92" in lower:
        return "ООО «Комплект-92»"
    if "сибкомстрой" in lower:
        return "ООО «СИБКОМСТРОЙ»"
    if "талнах" in lower:
        return "ЗАО «Талнахский механический завод»"
    if "вагант" in lower:
        return "ЗАО Промышленная группа «ВАГАНТ»"
    if "трубо" in lower and "детал" in lower:
        return "УралТрубоДеталь"
    return _cleanup_spaces(extracted)


def _is_marked_detail_row(text: str) -> bool:
    lower = normalize_text(text).lower()
    if not DIAMETER_THICKNESS_RE.search(text):
        return False
    if not MARKING_HEAT_RE.search(text):
        return False
    return "pn" in lower or "рn" in lower or "ту" in lower or "еас" in lower or "ас к" in lower


def _extract_heat_from_marking(text: str) -> str:
    match = MARKING_HEAT_RE.search(normalize_text(text))
    return _cleanup_identifier(match.group(1)) if match else ""


def _nearby_heat_value(placed_lines: list[_PlacedText], row: _PlacedText) -> str:
    candidates = [
        item
        for item in placed_lines
        if item.page_number == row.page_number
        and item.line.x < row.line.x
        and abs(item.line.y - row.line.y) <= 0.018
        and _looks_like_heat_value(item.text)
    ]
    candidates.sort(key=lambda item: abs(item.line.y - row.line.y))
    return _cleanup_identifier(candidates[0].text) if candidates else ""


def _extract_marked_row_quantities(
    page_image: Path | None,
    row_items: list[_PlacedText],
    quantity_x: float | None,
) -> dict[int, str]:
    quantities: dict[int, str] = {}
    if quantity_x is None:
        quantity_x = 0.16

    if page_image is None or not page_image.exists():
        return quantities

    try:
        from PIL import Image
        from passport_automation.rapid_ocr import RapidOCREngine
    except Exception:
        return quantities

    try:
        image = Image.open(page_image)
    except Exception:
        return quantities

    try:
        engine = RapidOCREngine()
    except Exception:
        return quantities

    best: dict[int, str] = {}
    best_score = -1
    for invert_y in (False, True):
        candidate_quantities = _extract_quantities_from_crop(
            image=image,
            row_items=row_items,
            quantity_x=quantity_x,
            invert_y=invert_y,
            engine=engine,
        )
        score = len(candidate_quantities)
        if score > best_score:
            best = candidate_quantities
            best_score = score

    quantities.update(best)
    return quantities


def _extract_quantities_from_crop(
    image: object,
    row_items: list[_PlacedText],
    quantity_x: float,
    invert_y: bool,
    engine: object,
) -> dict[int, str]:
    from PIL import Image as PILImage

    if not isinstance(image, PILImage.Image):
        return {}

    width, height = image.size
    row_image_ys = {
        id(row): (1.0 - row.line.y if invert_y else row.line.y)
        for row in row_items
    }
    min_y = max(0.0, min(row_image_ys.values()) - 0.035)
    max_y = min(1.0, max(row_image_ys.values()) + 0.055)
    left = max(0, int((quantity_x - 0.005) * width))
    right = min(width, int((quantity_x + 0.035) * width))
    top = max(0, int(min_y * height))
    bottom = min(height, int(max_y * height))
    if right <= left or bottom <= top:
        return {}

    crop = image.crop((left, top, right, bottom))
    with NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        crop.save(tmp_path)
        recognized = engine.recognize(tmp_path)
    finally:
        try:
            tmp_path.unlink()
        except OSError:
            pass

    digits: list[tuple[float, str]] = []
    crop_height = max(bottom - top, 1)
    for line in recognized:
        value = normalize_text(line.text).strip().rstrip(".")
        if not re.fullmatch(r"\d{1,3}", value):
            continue
        digit_y = (top / height) + ((line.y + line.height / 2) * crop_height / height)
        digits.append((digit_y, value))

    quantities: dict[int, str] = {}
    for row in row_items:
        row_y = row_image_ys[id(row)]
        nearest = sorted(digits, key=lambda item: abs(item[0] - row_y))
        if nearest and abs(nearest[0][0] - row_y) <= 0.04:
            quantities[id(row)] = nearest[0][1]
    return quantities


def _extract_certificate_number(source_file: Path, text_lines: list[str]) -> str:
    for source in (source_file.stem, *text_lines):
        normalized = normalize_text(source).upper()
        for match in CERTIFICATE_RE.finditer(normalized):
            value = _cleanup_identifier(match.group(1))
            if value and not value.startswith(("RU", "ЕАЭС", "ЕАС", "РОСС")):
                return value
    return ""


def _extract_marker_value(text_lines: list[str], marker: str) -> str:
    marker_lower = marker.lower()
    for index, line in enumerate(text_lines):
        lower = line.lower()
        if marker_lower not in lower:
            continue
        if ":" in line:
            tail = _cleanup_spaces(line.split(":", 1)[1])
            if tail:
                return tail
        tail = _cleanup_spaces(line[lower.find(marker_lower) + len(marker_lower):].lstrip(":- "))
        if tail:
            return tail
        if index + 1 < len(text_lines):
            return _cleanup_spaces(text_lines[index + 1])
    return ""


def _extract_marker_value_from_placed(placed_lines: list[_PlacedText], marker: str) -> str:
    marker_lower = marker.lower()
    for item in placed_lines:
        lower = item.text.lower()
        if marker_lower not in lower:
            continue
        if ":" in item.text:
            tail = _cleanup_spaces(item.text.split(":", 1)[1])
            if tail:
                return tail

        right_side = [
            candidate
            for candidate in placed_lines
            if candidate.page_number == item.page_number
            and candidate.line.x > item.line.x + 0.03
            and abs(candidate.line.y - item.line.y) <= 0.012
            and candidate.text.lower() != item.text.lower()
        ]
        right_side.sort(key=lambda candidate: candidate.line.x)
        value = _cleanup_spaces(" ".join(candidate.text for candidate in right_side))
        if value:
            return value
    return ""


def _detect_header_positions(placed_lines: list[_PlacedText]) -> dict[str, float]:
    positions: dict[str, float] = {}
    for item in placed_lines:
        lower = item.text.lower()
        x = item.line.x
        if "кол-" in lower or "количество" in lower:
            positions.setdefault("quantity", x)
        if "плавк" in lower or "парт" in lower:
            positions.setdefault("heat", x)
        if "марка" in lower and "металла" not in lower:
            positions.setdefault("steel", x)
        if "марка стали" in lower:
            positions["steel"] = x
    return positions


def _extract_table_row_groups(placed_lines: list[_PlacedText]) -> list[list[_PlacedText]]:
    seeds = [
        item
        for item in placed_lines
        if _is_table_seed(item)
    ]
    seeds.sort(key=lambda item: (item.page_number, item.line.y), reverse=True)

    groups: list[list[_PlacedText]] = []
    centers: list[tuple[int, float]] = []
    for seed in seeds:
        if any(seed.page_number == page and abs(seed.line.y - center) <= 0.035 for page, center in centers):
            continue
        group = [
            item
            for item in placed_lines
            if item.page_number == seed.page_number and -0.032 <= item.line.y - seed.line.y <= 0.014
        ]
        group.sort(key=lambda item: (item.line.x, item.line.y))
        groups.append(group)
        centers.append((seed.page_number, seed.line.y))
    return groups


def _is_table_seed(item: _PlacedText) -> bool:
    text = item.text
    lower = text.lower()
    if item.line.x > 0.22 or not 0.25 <= item.line.y <= 0.72:
        return False
    if any(
        marker in lower
        for marker in (
            "наименование изделия",
            "наименование материала",
            "изготов",
            "заказчик",
            "сертификат",
            "декларация",
            "свидетельство",
            "условия",
            "материал:",
            "внимание",
        )
    ):
        return False
    if any(keyword in lower for keyword in DETAIL_KEYWORDS):
        return True
    return bool(re.match(r"^\d+-\d+(?:[-,.]\d+)*", text))


def _fallback_row_group(source_file: Path, placed_lines: list[_PlacedText]) -> list[_PlacedText]:
    fake_line = OCRLine(
        text=source_file.stem,
        confidence=1.0,
        x=0.0,
        y=0.0,
        width=1.0,
        height=0.0,
    )
    return [_PlacedText(1, fake_line, normalize_text(source_file.stem)), *placed_lines]


def _extract_designation(source_file: Path, row_group: list[_PlacedText], product_name: str) -> str:
    row_texts = [item.text for item in row_group]
    seed_candidates = [
        item.text
        for item in row_group
        if item.line.x <= 0.22 and _is_designation_fragment(item.text)
    ]

    base = _choose_designation_base(seed_candidates)
    if not base:
        base = _designation_from_filename(source_file)
    if not base and product_name:
        base = product_name
    if not base:
        return ""

    extras = [item.text for item in row_group if item.line.x <= 0.22 and _is_designation_extra(base, item.text)]
    designation = _cleanup_designation(" ".join([base, *extras]))
    return designation


def _is_designation_fragment(text: str) -> bool:
    lower = text.lower()
    if any(keyword in lower for keyword in DETAIL_KEYWORDS):
        return True
    if re.match(r"^\d+-\d+(?:[-,.]\d+)*$", text):
        return True
    if "гост" in lower and "воротников" in lower:
        return True
    if re.match(r"^\d+(?:[.-]\d+)+", text) and "воротников" in lower:
        return True
    if lower.startswith("зш") and DIAMETER_THICKNESS_RE.search(text):
        return True
    return False


def _choose_designation_base(candidates: list[str]) -> str:
    if not candidates:
        return ""
    for candidate in candidates:
        if any(keyword in candidate.lower() for keyword in DETAIL_KEYWORDS):
            return candidate
    return candidates[0]


def _designation_from_filename(source_file: Path) -> str:
    stem = normalize_text(source_file.stem)
    stem = re.sub(r"\s*ПС\s*№?\s*[A-ZА-ЯЁ0-9-]+.*$", "", stem, flags=re.IGNORECASE)
    return _cleanup_designation(stem)


def _is_designation_extra(base: str, text: str) -> bool:
    if text == base:
        return False
    lower_base = base.lower()
    lower_text = text.lower()
    if len(text) > 80:
        return False
    standard_fragment = bool(STANDARD_RE.search(text) or re.match(r"^\d{2,6}(?:[.-]\d{2,4})+", text))
    if lower_base.endswith(("атк", "гост", "ту", "ост")) and standard_fragment:
        return True
    if "фланец" in lower_base and ("гост" in lower_text or STANDARD_RE.search(text)):
        return True
    return False


def _extract_detail_name(designation: str, product_name: str, full_text: str) -> str:
    lower = designation.lower()
    if "днищ" in lower:
        return "Днище"
    if "фланец" in lower:
        if "воротников" in lower or "воротников" in full_text.lower():
            return "Фланец воротниковый"
        return "Фланец"
    if "заглуш" in lower:
        return "Заглушка"
    if lower.startswith("зш"):
        return "Заглушка"
    if re.match(r"^\d+-\d+", designation) and product_name:
        return _cleanup_spaces(product_name)
    return ""


def _extract_dimensions(source_file: Path, designation: str, detail_name: str) -> tuple[str, str]:
    source = f"{source_file.stem} {designation}"
    for pattern in (DIAMETER_THICKNESS_RE, DISH_SIZE_RE):
        match = pattern.search(source)
        if match:
            return _cleanup_number(match.group(1)), _cleanup_number(match.group(2))
    return "", ""


def _extract_quantity(row_group: list[_PlacedText], target_x: float | None, designation: str) -> str:
    if target_x is None:
        return ""
    center_y = _designation_center_y(row_group, designation)
    candidates = [
        item
        for item in row_group
        if abs(item.line.x - target_x) <= 0.06 and re.fullmatch(r"\d{1,4}", item.text)
    ]
    if not candidates:
        match = re.search(r"заглушка.*?\b(\d+)-\d+-\d+(?:[,.]\d+)?\s+АТК\s+24[.]200[.]02-90", designation, re.IGNORECASE)
        return match.group(1) if match else ""
    candidates.sort(key=lambda item: (abs(item.line.x - target_x), abs(item.line.y - center_y), len(item.text)))
    return candidates[0].text


def _extract_heat_or_batch(row_group: list[_PlacedText], target_x: float | None) -> str:
    if target_x is None:
        return ""
    candidates = [
        item
        for item in row_group
        if abs(item.line.x - target_x) <= 0.055 and _looks_like_heat_value(item.text)
    ]
    candidates.sort(key=lambda item: (item.text.startswith("("), item.line.x))
    return _cleanup_spaces(" ".join(item.text for item in candidates))


def _extract_semifinished_heat_or_batch(placed_lines: list[_PlacedText]) -> str:
    for header in placed_lines:
        lower = header.text.lower()
        if "номер плавки" not in lower and "номер партии" not in lower:
            continue
        candidates = [
            item
            for item in placed_lines
            if item.page_number == header.page_number
            and abs(item.line.x - header.line.x) <= 0.055
            and -0.05 <= item.line.y - header.line.y <= 0.02
            and _looks_like_heat_value(item.text)
        ]
        candidates.sort(key=lambda item: (abs(item.line.x - header.line.x), abs(item.line.y - header.line.y)))
        for candidate in candidates:
            if re.search(r"[A-ZА-ЯЁ]", candidate.text, re.IGNORECASE) and re.search(r"\d", candidate.text):
                return _cleanup_spaces(candidate.text)
        if candidates:
            return _cleanup_spaces(candidates[0].text)
    return ""


def _looks_like_heat_value(text: str) -> bool:
    if not re.search(r"\d", text):
        return False
    if STANDARD_RE.search(text):
        return False
    if re.fullmatch(r"\d{1,2}", text):
        return False
    return bool(re.fullmatch(r"[A-ZА-ЯЁ0-9(),./ -]+", text.strip(), re.IGNORECASE))


def _extract_steel(
    row_group: list[_PlacedText],
    target_x: float | None,
    material_value: str,
    designation: str,
) -> str:
    designation_match = STEEL_RE.search(designation)
    if designation_match and ("-" in designation_match.group(0) or "/" in designation_match.group(0)):
        return _normalize_steel(designation_match.group(0))

    if target_x is not None:
        candidates = [
            item.text
            for item in row_group
            if abs(item.line.x - target_x) <= 0.07 and STEEL_RE.search(item.text)
        ]
        if candidates:
            return _normalize_steel(candidates[0])

    for source in (designation, material_value):
        match = STEEL_RE.search(source)
        if match:
            steel = _normalize_steel(match.group(0))
            material_standard = _first_standard(material_value)
            if source == material_value and material_standard:
                return f"{steel} {material_standard}"
            return steel
    return ""


def _designation_center_y(row_group: list[_PlacedText], designation: str) -> float:
    designation_lower = designation.lower()
    candidates = [
        item.line.y
        for item in row_group
        if item.line.x <= 0.22
        and (
            any(keyword in item.text.lower() for keyword in DETAIL_KEYWORDS)
            or re.match(r"^\d+-\d+", item.text)
        )
    ]
    if candidates:
        return sum(candidates) / len(candidates)
    return sum(item.line.y for item in row_group) / max(len(row_group), 1)


def _extract_manufacture_standard(*sources: str) -> str:
    preferred: list[str] = []
    fallback: list[str] = []
    for source in sources:
        for standard in STANDARD_RE.findall(source):
            normalized = _normalize_standard(standard)
            if normalized.startswith(("АТК", "ОСТ", "ТУ")) or "33259" in normalized:
                preferred.append(normalized)
            else:
                fallback.append(normalized)
    return (preferred or fallback or [""])[0]


def _first_standard(source: str) -> str:
    match = STANDARD_RE.search(source)
    return _normalize_standard(match.group(0)) if match else ""


def _build_status(**values: str) -> str:
    missing = [
        label
        for key, label in (
            ("designation", "обозначение"),
            ("detail_name", "наименование"),
            ("quantity", "количество"),
            ("manufacturer", "изготовитель"),
            ("certificate_number", "номер паспорта/сертификата"),
            ("steel", "марка стали"),
            ("manufacture_standard", "НТД изготовления"),
        )
        if not values.get(key) or values.get(key) == "-"
    ]
    if not missing:
        return "Автоматически извлечено"
    return "Требуется проверка: " + ", ".join(missing)


def _cleanup_identifier(value: str) -> str:
    value = value.strip(" .,:;№Nº")
    value = re.sub(r"\s+", "", value)
    value = value.upper()
    if re.search(r"[A-Z]", value):
        value = value.translate(str.maketrans({
            "А": "A",
            "В": "B",
            "Е": "E",
            "К": "K",
            "М": "M",
            "Н": "H",
            "О": "O",
            "Р": "P",
            "С": "C",
            "Т": "T",
            "У": "Y",
            "Х": "X",
        }))
    return value


def _cleanup_number(value: str) -> str:
    return value.replace(".", ",").strip()


def _cleanup_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" .,:;")


def _cleanup_designation(value: str) -> str:
    value = normalize_text(value)
    value = value.replace("ДІІ", "ДШ")
    value = re.sub(r"\bст\.?\s*", "ст.", value, flags=re.IGNORECASE)
    value = re.sub(r"\s*-\s*", "-", value)
    value = re.sub(r"\s*,\s*", ",", value)
    value = _cleanup_spaces(value)
    return value


def _normalize_steel(value: str) -> str:
    value = normalize_text(value).upper()
    value = value.replace("І", "I")
    value = value.replace("СТ.", "").replace("СТ ", "")
    value = value.replace("09Г2СIV", "09Г2С-IV")
    value = value.replace("12Х18Н10Т", "12Х18Н10Т")
    return _cleanup_spaces(value)


def _normalize_standard(value: str) -> str:
    value = normalize_text(value).upper()
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s*-\s*", "-", value)
    value = re.sub(r"\s*\.\s*", ".", value)
    return value.strip(" .,:;")
