from __future__ import annotations

import hashlib
import re
from pathlib import Path

from passport_automation.cabinet import build_digital_key_route
from passport_automation.models import DocumentResult, OCRLine, PageOCR
from passport_automation.semantic_blocks import SemanticBlocks, classify_semantic_blocks


MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

NOISE_PATTERNS = (
    "окпд",
    "тн вэд",
    "eac",
    "москва",
    "россия",
    "телефон",
    "e-mail",
    "http://",
    "https://",
)

COMPANY_RE = re.compile(r"\b(?:АО|ООО|ПАО|ОАО|ЗАО)\s*[«\"A-Za-zА-Яа-яЁё0-9 ._-]+")
DOC_NUMBER_RE = re.compile(
    r"\b(?:[A-ZА-ЯЁ0-9]+[.-]){1,}[A-ZА-ЯЁ0-9-]*\s?(?:ПС|РЭ|ТУ)(?:-[A-ZА-ЯЁ]+)?\b"
)
SHORT_DOC_NUMBER_RE = re.compile(r"\b[A-ZА-ЯЁ0-9.-]{6,}\s?(?:ПС|РЭ|ТУ)\b")
DATE_RE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b")
TEXT_DATE_RE = re.compile(
    r"\b\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\s+\d{4}\s*г?\.?\b",
    re.IGNORECASE,
)
SERIAL_RE = re.compile(r"\b[A-ZА-ЯЁ0-9]{5,}\b")
SECTION_HEADING_RE = re.compile(r"^\d+(?:[.]\d+)*\s+[А-ЯЁA-Z]")
TOP_LEVEL_SECTION_RE = re.compile(r"^\d+[.]?\s+[А-ЯЁA-Z]")
GENERIC_CODE_RE = re.compile(r"\b[А-ЯЁA-Z0-9]{2,}(?:[./-][А-ЯЁA-Z0-9]+){1,}\b")
CABINET_FACTORY_NUMBER_RE = re.compile(r"зав\.?\s*№\s*([А-ЯЁA-Z0-9-]+)", re.IGNORECASE)
CABINET_LINE_RE = re.compile(r"(Шкаф[^.\n]+(?:\([^)]+\))?)", re.IGNORECASE)

CYRILLIC_TO_ASCII = str.maketrans(
    {
        "А": "A",
        "Б": "B",
        "В": "V",
        "Г": "G",
        "Д": "D",
        "Е": "E",
        "Ё": "E",
        "Ж": "ZH",
        "З": "Z",
        "И": "I",
        "Й": "I",
        "К": "K",
        "Л": "L",
        "М": "M",
        "Н": "N",
        "О": "O",
        "П": "P",
        "Р": "R",
        "С": "S",
        "Т": "T",
        "У": "U",
        "Ф": "F",
        "Х": "H",
        "Ц": "C",
        "Ч": "CH",
        "Ш": "SH",
        "Щ": "SCH",
        "Ъ": "",
        "Ы": "Y",
        "Ь": "",
        "Э": "E",
        "Ю": "YU",
        "Я": "YA",
        "а": "A",
        "б": "B",
        "в": "V",
        "г": "G",
        "д": "D",
        "е": "E",
        "ё": "E",
        "ж": "ZH",
        "з": "Z",
        "и": "I",
        "й": "I",
        "к": "K",
        "л": "L",
        "м": "M",
        "н": "N",
        "о": "O",
        "п": "P",
        "р": "R",
        "с": "S",
        "т": "T",
        "у": "U",
        "ф": "F",
        "х": "H",
        "ц": "C",
        "ч": "CH",
        "ш": "SH",
        "щ": "SCH",
        "ъ": "",
        "ы": "Y",
        "ь": "",
        "э": "E",
        "ю": "YU",
        "я": "YA",
    }
)

LATIN_CONFUSABLES_TO_CYRILLIC = str.maketrans(
    {
        "A": "А",
        "a": "а",
        "B": "В",
        "C": "С",
        "c": "с",
        "E": "Е",
        "e": "е",
        "H": "Н",
        "K": "К",
        "k": "к",
        "M": "М",
        "O": "О",
        "o": "о",
        "P": "Р",
        "p": "р",
        "T": "Т",
        "X": "Х",
        "x": "х",
        "Y": "У",
        "y": "у",
    }
)


def normalize_text(text: str) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("№", "№ ").replace("|", " ")
    text = text.translate(LATIN_CONFUSABLES_TO_CYRILLIC)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def flatten_lines(pages: list[PageOCR]) -> list[OCRLine]:
    lines: list[OCRLine] = []
    for page in pages:
        lines.extend(page.lines)
    return lines


def normalize_lines(pages: list[PageOCR]) -> list[str]:
    return [normalize_text(line.text) for line in flatten_lines(pages) if normalize_text(line.text)]


def normalize_lines_reading_order(pages: list[PageOCR]) -> list[str]:
    ordered_lines: list[tuple[int, float, float, str]] = []
    for page in pages:
        for line in page.lines:
            normalized = normalize_text(line.text)
            if not normalized:
                continue
            ordered_lines.append((page.page_number, line.y, line.x, normalized))
    ordered_lines.sort(key=lambda item: (item[0], item[1], item[2]))
    return [text for _, _, _, text in ordered_lines]


def find_document_number(lines: list[str]) -> str:
    for line in lines[:50]:
        match = DOC_NUMBER_RE.search(line)
        if match:
            return normalize_text(match.group(0))

    for line in lines[:80]:
        match = SHORT_DOC_NUMBER_RE.search(line)
        if match:
            return normalize_text(match.group(0))

    return ""


def looks_like_noise(line: str) -> bool:
    lower = line.lower()
    if not line or len(line) < 3:
        return True
    if any(pattern in lower for pattern in NOISE_PATTERNS):
        return True
    if line.isdigit():
        return True
    return False


def extract_equipment_name(lines: list[str]) -> str:
    for index, line in enumerate(lines):
        lower = line.lower()
        if "наименование изделия" in lower:
            if ":" in line and line.split(":", 1)[1].strip():
                return normalize_text(line.split(":", 1)[1])
            for offset in range(1, 4):
                if index + offset < len(lines) and not looks_like_noise(lines[index + offset]):
                    return normalize_text(lines[index + offset])

    for line in lines[:40]:
        normalized = normalize_text(line).lstrip(",.;:- ")
        lower = normalized.lower()
        if any(lower.startswith(keyword) for keyword in ("розетка", "мастер-модуль")):
            if len(normalized) >= 12 and not DOC_NUMBER_RE.search(normalized):
                return normalized

    passport_index = next((i for i, line in enumerate(lines[:40]) if line.strip().lower() == "паспорт"), None)
    if passport_index is not None:
        candidates = [
            normalize_text(line)
            for line in lines[max(0, passport_index - 5):passport_index]
            if not looks_like_noise(line)
            and "утвержден" not in line.lower()
            and "заказчик" not in line.lower()
            and "грузополучатель" not in line.lower()
        ]
        if candidates:
            return " / ".join(candidates[-4:])

    top_block: list[str] = []
    for line in lines[:20]:
        normalized = normalize_text(line)
        lower = normalized.lower()
        if re.match(r"^\d+[\s.]", normalized):
            break
        if "рисунок" in lower:
            break
        top_block.append(normalized)

    candidates: list[tuple[int, str]] = []
    for line in top_block or lines[:12]:
        normalized = normalize_text(line)
        lower = normalized.lower()
        if looks_like_noise(normalized):
            continue
        if DOC_NUMBER_RE.search(normalized):
            continue
        if "паспорт" in lower or "руководство" in lower:
            continue
        if COMPANY_RE.search(normalized):
            continue
        if normalized.isupper() and len(normalized) <= 8:
            continue
        if lower in {"max", "min"}:
            continue
        if any(
            marker in lower
            for marker in ("габарит", "структура условного", "приведена", "рисунок", "назначение")
        ):
            continue

        score = len(normalized)
        if any(ch.isdigit() for ch in normalized):
            score += 4
        if any(keyword in lower for keyword in ("модуль", "розетка", "контроллер", "шкаф")):
            score += 12
        candidates.append((score, normalized))

    if candidates:
        return max(candidates, key=lambda item: item[0])[1]

    return ""


def extract_document_title(lines: list[str]) -> str:
    for line in lines[:30]:
        lower = line.lower()
        if "руководство по эксплуатации" in lower:
            return "Руководство по эксплуатации"
        if lower.strip() == "паспорт":
            return "Паспорт"
        if "паспорт" in lower and len(line) < 80:
            return normalize_text(line)
    return "Документ"


def extract_manufacturer(lines: list[str]) -> str:
    for index, line in enumerate(lines):
        lower = line.lower()
        if "изготовитель" in lower or "производитель" in lower or "предприятие" in lower:
            if ":" in line:
                tail = normalize_text(line.split(":", 1)[1]).strip("() ")
                if tail:
                    return tail
            window = lines[index:index + 5]
            for candidate in window:
                match = COMPANY_RE.search(candidate)
                if match:
                    return normalize_text(match.group(0))
                if candidate.strip().startswith(("АО ", "ООО ", "ПАО ", "ОАО ", "ЗАО ")):
                    return normalize_text(candidate.strip("() "))

    for index, line in enumerate(lines):
        match = COMPANY_RE.search(line)
        if match:
            return normalize_text(match.group(0))
        if line.lower().strip() == "акционерное общество":
            for offset in range(1, 4):
                if index + offset < len(lines):
                    candidate = normalize_text(lines[index + offset])
                    if candidate and len(candidate) <= 40:
                        return f"Акционерное общество {candidate}"
        if line.strip().startswith(("АО ", "ООО ", "ПАО ", "ОАО ", "ЗАО ")):
            return normalize_text(line.strip("() "))

    return ""


def candidate_serials_from_line(line: str) -> list[str]:
    results: list[str] = []
    for match in SERIAL_RE.findall(line):
        if match in {"ГОСТ", "ISO9001"}:
            continue
        if len(match) == 5 and match.isdigit() and match.startswith(("19", "20")):
            continue
        if match.isdigit() and len(match) == 4:
            continue
        if not any(ch.isdigit() for ch in match):
            continue
        results.append(match)
    return results


def is_pure_serial_line(line: str) -> bool:
    normalized = normalize_text(line)
    matches = candidate_serials_from_line(normalized)
    if not matches:
        return False

    compact = normalized.replace(" ", "")
    return len(matches) == 1 and compact == matches[0]


def extract_serial_numbers(lines: list[str]) -> list[str]:
    serials: list[str] = []

    for index, line in enumerate(lines):
        lower = line.lower()
        if "заводской номер" in lower or "зав. №" in lower or "зав.№" in lower:
            inline = candidate_serials_from_line(line)
            if inline:
                serials.extend(inline)
                continue

            block_serials: list[str] = []
            for offset in range(1, 30):
                if index + offset >= len(lines):
                    break
                next_line = normalize_text(lines[index + offset])
                if not next_line:
                    break
                next_lower = next_line.lower()
                if "заводской номер" in next_lower:
                    continue
                if next_lower.startswith(
                    (
                        "дата",
                        "ответственный",
                        "свидетельство",
                        "паспорт",
                        "соответствуют",
                        "наименование изделия",
                        "код заказа",
                        "исполнительная система",
                    )
                ):
                    break
                if is_pure_serial_line(next_line):
                    block_serials.extend(candidate_serials_from_line(next_line))
                    continue
                if block_serials:
                    break

            serials.extend(block_serials)

    unique: list[str] = []
    seen: set[str] = set()
    for serial in serials:
        if serial not in seen:
            seen.add(serial)
            unique.append(serial)
    return unique


def extract_issue_date(lines: list[str]) -> str:
    keyword_positions = [
        index for index, line in enumerate(lines)
        if any(key in line.lower() for key in ("дата выпуска", "дата приемки", "дата упаковки", "версия"))
    ]

    for index in keyword_positions:
        window = " ".join(lines[index:index + 3])
        date = DATE_RE.search(window)
        if date:
            return date.group(0)
        text_date = TEXT_DATE_RE.search(window)
        if text_date:
            return normalize_text(text_date.group(0))

    for line in lines[:80]:
        date = DATE_RE.search(line)
        if date:
            return date.group(0)
        text_date = TEXT_DATE_RE.search(line)
        if text_date:
            return normalize_text(text_date.group(0))

    return ""


def extract_explicit_order_code(lines: list[str]) -> str:
    markers = ("код заказа", "заказ покупателя")
    for index, line in enumerate(lines):
        lower = line.lower()
        if any(marker in lower for marker in markers):
            if ":" in line and line.split(":", 1)[1].strip():
                tail = normalize_text(line.split(":", 1)[1])
                match = GENERIC_CODE_RE.search(tail)
                return normalize_text(match.group(0) if match else tail)

            for offset in range(1, 4):
                if index + offset >= len(lines):
                    break
                candidate = normalize_text(lines[index + offset])
                match = GENERIC_CODE_RE.search(candidate)
                if match:
                    return normalize_text(match.group(0))
                if candidate and len(candidate) <= 40:
                    return candidate
    return ""


def extract_set_reference(lines: list[str]) -> str:
    primary_markers = ("для заказчика",)
    secondary_markers = ("комплект поставки", "комплектной поставки")

    def _match_after_marker(window: str, marker: str) -> str:
        marker_index = window.lower().find(marker)
        if marker_index < 0:
            return ""
        tail = window[marker_index + len(marker):]
        match = GENERIC_CODE_RE.search(tail)
        return normalize_text(match.group(0)) if match else ""

    for index, line in enumerate(lines):
        window = " ".join(lines[index:index + 2])
        lower = window.lower()
        for marker in primary_markers:
            if marker in lower:
                match = _match_after_marker(window, marker)
                if match:
                    return match
    for index, line in enumerate(lines):
        window = " ".join(lines[index:index + 2])
        lower = window.lower()
        for marker in secondary_markers:
            if marker in lower:
                match = _match_after_marker(window, marker)
                if match:
                    return match
    return ""


def extract_cabinet_reference(lines: list[str]) -> tuple[str, str]:
    cabinet_reference = ""
    cabinet_factory_number = ""

    for line in lines[:30]:
        if not cabinet_reference:
            match = CABINET_LINE_RE.search(line)
            if match:
                cabinet_reference = normalize_text(match.group(1))
        if not cabinet_factory_number:
            match = CABINET_FACTORY_NUMBER_RE.search(line)
            if match:
                cabinet_factory_number = normalize_text(match.group(1))
        if cabinet_reference and cabinet_factory_number:
            break

    return cabinet_reference, cabinet_factory_number


def extract_inventory_number(lines: list[str], serial_numbers: list[str]) -> str:
    for index, line in enumerate(lines):
        lower = line.lower()
        if "инвентарный номер" in lower:
            numbers = candidate_serials_from_line(line)
            if numbers:
                return numbers[0]
            for offset in range(1, 4):
                if index + offset < len(lines):
                    next_numbers = candidate_serials_from_line(lines[index + offset])
                    if next_numbers:
                        return next_numbers[0]

    if len(serial_numbers) == 1:
        return serial_numbers[0]
    return ""


def _collect_section_block(lines: list[str], heading_keywords: tuple[str, ...], max_lines: int = 18) -> list[str]:
    for index, line in enumerate(lines):
        lower = line.lower()
        if any(keyword in lower for keyword in heading_keywords):
            collected: list[str] = []
            for candidate in lines[index:index + max_lines]:
                normalized = normalize_text(candidate)
                if not normalized:
                    continue
                if collected and SECTION_HEADING_RE.match(normalized):
                    break
                if len(normalized) > 170:
                    continue
                collected.append(normalized)
            if collected:
                return collected
    return []


def _collect_keyword_lines(
    lines: list[str],
    keywords: tuple[str, ...],
    limit: int = 8,
    exclude_keywords: tuple[str, ...] = (),
    min_length: int = 0,
    require_digit_or_numbering: bool = False,
) -> list[str]:
    collected: list[str] = []
    seen: set[str] = set()
    for line in lines:
        normalized = normalize_text(line)
        lower = normalized.lower()
        if any(keyword in lower for keyword in keywords):
            if any(keyword in lower for keyword in exclude_keywords):
                continue
            if len(normalized) < min_length:
                continue
            if require_digit_or_numbering and not (
                any(ch.isdigit() for ch in normalized) or re.match(r"^\d+(?:[.]\d+)*", normalized)
            ):
                continue
            if normalized not in seen and len(normalized) <= 180:
                seen.add(normalized)
                collected.append(normalized)
        if len(collected) >= limit:
            break
    return collected


def _summarize_lines(lines: list[str], limit: int = 8) -> str:
    seen: set[str] = set()
    compact: list[str] = []
    for line in lines:
        normalized = normalize_text(line).lstrip(",.;:- ")
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        compact.append(normalized)
        if len(compact) >= limit:
            break
    return " | ".join(compact)


def _is_fragment_line(line: str) -> bool:
    stripped = line.lstrip(" ,.;:-|")
    return bool(stripped) and stripped[0].islower() and not re.match(r"^\d", stripped)


def _is_top_level_section_heading(line: str) -> bool:
    if not bool(TOP_LEVEL_SECTION_RE.match(line)) or re.match(r"^\d+[.]\d+", line):
        return False
    lower = line.lower()
    return any(
        marker in lower
        for marker in (
            "сведения",
            "транспорт",
            "хранени",
            "указани",
            "комплектност",
            "комплект поставки",
            "условия эксплуатации",
            "условия хранения",
            "гарантийн",
            "технические характеристики",
            "основные технические данные",
            "утилизац",
        )
    )


def _filter_summary_lines(
    lines: list[str],
    exclude_keywords: tuple[str, ...],
    limit: int = 8,
    max_len_without_numbering: int | None = None,
) -> list[str]:
    filtered: list[str] = []
    seen: set[str] = set()
    for line in lines:
        normalized = normalize_text(line)
        lower = normalized.lower()
        if not normalized or normalized in seen:
            continue
        if any(keyword in lower for keyword in exclude_keywords):
            continue
        if len(normalized) > 180:
            continue
        if (
            max_len_without_numbering is not None
            and len(normalized) > max_len_without_numbering
            and ":" not in normalized
            and not re.match(r"^\d+(?:[.]\d+)*", normalized)
        ):
            continue
        seen.add(normalized)
        filtered.append(normalized)
        if len(filtered) >= limit:
            break
    return filtered


def _merge_candidates(*groups: list[str], limit: int | None = None) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for line in group:
            normalized = normalize_text(line)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            merged.append(normalized)
            if limit is not None and len(merged) >= limit:
                return merged
    return merged


def extract_technical_data(
    lines: list[str],
    manufacturer: str,
    serial_numbers: list[str],
    inventory_number: str,
    issue_date: str,
    semantic_lines: list[str] | None = None,
) -> str:
    keyword_lines = _collect_keyword_lines(
        lines,
        (
            "напряжение",
            "мощность",
            "масса",
            "частота",
            "номинальный ток",
            "габарит",
            "сечение",
            "число контактов",
            "количество каналов",
            "входной ток",
            "тактовая частота",
            "степень защиты",
            "климатического исполнения",
            "габаритные размеры",
            "рабочих температур",
            "механические воздействующие факторы",
        ),
        limit=14,
        exclude_keywords=(
            "рисунок",
            "таблица",
            "таолица",
            "приведены",
            "приведена",
            "предназначено",
            "руководство",
            "паспорт",
            "эксплуатац",
            "монтаж",
            "комплект поставки",
            "указание мер безопасности",
            "наименование изделия",
            "значение",
            "параметр",
            "предназнач",
            "производить",
            "необходимо",
            "следует",
            "проверка",
            "осмотр",
            "установ",
            "транспорт",
            "хранен",
            "гарантийн",
        ),
        min_length=10,
    )
    keyword_lines = _merge_candidates(keyword_lines, semantic_lines or [], limit=18)

    summary_lines = _filter_summary_lines(
        keyword_lines,
        exclude_keywords=(
            "2 технические характеристики",
            "3 основные технические данные",
        ),
        limit=12,
        max_len_without_numbering=90,
    )
    summary_lines = [
        line
        for line in summary_lines
        if not _is_fragment_line(line)
        and not _is_top_level_section_heading(line)
        and not any(
            marker in line.lower()
            for marker in (
                "предназначены для использования",
                "производить при",
                "необходимо проводить осмотр",
                "устанавливаются в помещениях",
                "приведены в таблице",
            )
        )
    ]
    metadata = [
        f"Изготовитель: {manufacturer}" if manufacturer else "",
        f"Серийный номер: {', '.join(serial_numbers)}" if serial_numbers else "",
        f"Инвентарный номер: {inventory_number}" if inventory_number else "",
        f"Дата выпуска: {issue_date}" if issue_date else "",
    ]
    return _summarize_lines([*metadata, *summary_lines], limit=12)


def extract_rules_summary(lines: list[str], semantic_lines: list[str] | None = None) -> str:
    keyword_lines = _collect_keyword_lines(
        lines,
        (
            "монтаж",
            "эксплуатац",
            "обслужив",
            "ремонт",
            "утилизац",
            "транспорт",
            "хранен",
            "безопасн",
            "снятом напряжении",
            "установить",
            "устанавливаются",
            "подключение",
            "осмотр",
            "проверка",
            "запрещается",
        ),
        limit=16,
        exclude_keywords=(
            "рисунок",
            "таблица",
            "таолица",
            "технические характеристики",
            "наименование изделия",
            "руководств",
            "паспорт",
            "изготовитель",
            "комплект поставки",
            "срок службы",
            "способ монтажа",
            "наименование продуктовой",
            "гарантийн",
            "версия",
            "годным к эксплуатации",
        ),
        min_length=18,
    )
    keyword_lines = _merge_candidates(keyword_lines, semantic_lines or [], limit=20)
    filtered = _filter_summary_lines(
        keyword_lines,
        exclude_keywords=(
            "сведения об изготовителе",
            "свидетельство о приемке",
            "сведения о реализации",
        ),
        limit=12,
        max_len_without_numbering=120,
    )
    filtered = [
        line
        for line in filtered
        if not _is_fragment_line(line)
        and not _is_top_level_section_heading(line)
        and not line.lower().startswith(("наладки,", "технического обслуживания", "хранения,", "эксплуатации и"))
    ]
    return _summarize_lines(filtered, limit=8)


def extract_resources_summary(lines: list[str], semantic_lines: list[str] | None = None) -> str:
    keyword_lines = _collect_keyword_lines(
        lines,
        (
            "срок службы",
            "комплектность",
            "комплект поставки",
            "потребляемая мощность",
            "ресурс",
            "поставки",
            "гарантийный срок",
            "назначенный срок службы",
            "комплектность",
        ),
        limit=10,
        exclude_keywords=(
            "рисунок",
            "таблица",
            "таолица",
            "технические характеристики",
            "эксплуатац",
            "монтаж",
            "указание мер безопасности",
            "изготовитель гарантирует соответствие",
        ),
        min_length=10,
    )
    keyword_lines = _merge_candidates(keyword_lines, semantic_lines or [], limit=14)
    filtered = _filter_summary_lines(
        keyword_lines,
        exclude_keywords=(),
        limit=8,
        max_len_without_numbering=100,
    )
    filtered = [line for line in filtered if not _is_fragment_line(line)]
    return _summarize_lines(filtered, limit=8)


def build_nomenclature_code(document_number: str, equipment_name: str) -> str:
    source = (document_number or equipment_name).translate(CYRILLIC_TO_ASCII)
    source = re.sub(r"[^A-Za-z0-9]+", "-", source).strip("-").upper()
    if not source:
        source = hashlib.sha1(equipment_name.encode("utf-8")).hexdigest()[:8].upper()
    return f"NOM-{source[:20]}"


def build_order_reference(explicit_order_code: str, document_number: str, source_name: str) -> str:
    if explicit_order_code:
        return explicit_order_code
    digest = hashlib.sha1(f"{document_number}|{source_name}".encode("utf-8")).hexdigest()[:8].upper()
    return f"MTO-{digest}"


def build_storage_location() -> str:
    return "Склад МТО / Зона приемки / Ячейка уточняется"


def classify_document(title: str, serial_numbers: list[str]) -> str:
    if len(serial_numbers) > 1:
        return "group_passport"
    if len(serial_numbers) == 1:
        return "single_passport"
    if "руководство" in title.lower():
        return "manual_without_serial"
    return "unclassified_document"


def build_barcode_value(document_number: str, serial_numbers: list[str], source_name: str) -> str:
    base = document_number or source_name
    serial_part = ",".join(serial_numbers[:5])
    digest = hashlib.sha1(f"{base}|{serial_part}".encode("utf-8")).hexdigest()[:8]
    compact_base = base.translate(CYRILLIC_TO_ASCII)
    compact_base = re.sub(r"[^A-Za-z0-9]+", "-", compact_base).strip("-").upper()
    compact_base = compact_base[:40] if compact_base else "PASSPORT"
    return f"{compact_base}-{digest}"


def build_review_flags(
    document_number: str,
    equipment_name: str,
    manufacturer: str,
    serial_numbers: list[str],
    avg_confidence: float,
) -> list[str]:
    flags: list[str] = []
    if not document_number:
        flags.append("Не найден номер документа")
    if not equipment_name:
        flags.append("Не найдено наименование изделия")
    if not manufacturer:
        flags.append("Не найден производитель")
    if not serial_numbers:
        flags.append("Не найден заводской номер")
    if avg_confidence < 0.82:
        flags.append("Низкая средняя уверенность OCR")
    return flags


def build_document_result(
    source_file: Path,
    pages: list[PageOCR],
    barcode_image: str,
    preview_image: str,
) -> DocumentResult:
    normalized = normalize_lines(pages)
    reading_order_lines = normalize_lines_reading_order(pages)
    document_number = find_document_number(normalized)
    document_title = extract_document_title(normalized)
    equipment_name = extract_equipment_name(normalized)
    manufacturer = extract_manufacturer(reading_order_lines) or extract_manufacturer(normalized)
    serial_numbers = extract_serial_numbers(normalized)
    issue_date = extract_issue_date(normalized)
    explicit_order_code = extract_explicit_order_code(normalized)
    set_reference = extract_set_reference(normalized)
    cabinet_reference, cabinet_factory_number = extract_cabinet_reference(normalized)
    inventory_number = extract_inventory_number(normalized, serial_numbers)

    flat = flatten_lines(pages)
    semantic_blocks: SemanticBlocks = classify_semantic_blocks(reading_order_lines)
    avg_confidence = sum(line.confidence for line in flat) / len(flat) if flat else 0.0
    barcode_value = build_barcode_value(document_number, serial_numbers, source_file.stem)
    digital_key_route = build_digital_key_route()
    document_type = classify_document(document_title, serial_numbers)
    nomenclature_code = build_nomenclature_code(document_number, equipment_name)
    nomenclature_position = equipment_name or document_title
    order_reference = build_order_reference(explicit_order_code, document_number, source_file.stem)
    item_unit = inventory_number or (serial_numbers[0] if serial_numbers else explicit_order_code or nomenclature_position)
    storage_location = build_storage_location()
    technical_data = extract_technical_data(
        reading_order_lines,
        manufacturer=manufacturer,
        serial_numbers=serial_numbers,
        inventory_number=inventory_number,
        issue_date=issue_date,
        semantic_lines=semantic_blocks.technical_data,
    )
    rules_summary = extract_rules_summary(reading_order_lines, semantic_lines=semantic_blocks.rules)
    resources_summary = extract_resources_summary(reading_order_lines, semantic_lines=semantic_blocks.resources)
    from passport_automation.part_registry import extract_part_registry_records

    part_records = extract_part_registry_records(source_file, pages)
    review_flags = build_review_flags(
        document_number=document_number,
        equipment_name=equipment_name,
        manufacturer=manufacturer,
        serial_numbers=serial_numbers,
        avg_confidence=avg_confidence,
    )

    return DocumentResult(
        source_file=source_file,
        source_name=source_file.name,
        document_type=document_type,
        document_title=document_title,
        equipment_name=equipment_name,
        manufacturer=manufacturer,
        document_number=document_number,
        issue_date=issue_date,
        inventory_number=inventory_number,
        nomenclature_code=nomenclature_code,
        nomenclature_position=nomenclature_position,
        order_reference=order_reference,
        explicit_order_code=explicit_order_code,
        set_reference=set_reference,
        cabinet_reference=cabinet_reference,
        cabinet_factory_number=cabinet_factory_number,
        grouping_key="",
        grouping_basis="Не определен явный признак группировки",
        item_unit=item_unit,
        storage_location=storage_location,
        digital_key_id=barcode_value,
        digital_key_status="Документ распознан и ожидает печати штрихкода",
        digital_key_current_stage="Входной контроль и сверка паспорта",
        digital_key_route=digital_key_route,
        technical_data=technical_data,
        rules_summary=rules_summary,
        resources_summary=resources_summary,
        serial_numbers=serial_numbers,
        serial_count=len(serial_numbers),
        page_count=len(pages),
        avg_confidence=avg_confidence,
        barcode_value=barcode_value,
        barcode_image=barcode_image,
        preview_image=preview_image,
        stamped_pdf="",
        barcode_placement="",
        cabinet_name="",
        cabinet_inventory_number="",
        cabinet_barcode_value="",
        manual_hold_separate=False,
        review_flags=review_flags,
        part_records=part_records,
        ocr_text="\n\n".join(page.plain_text for page in pages),
    )
