from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as PlatypusImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from passport_automation.barcode import generate_code128_png
from passport_automation.models import CabinetResult, DocumentResult
from passport_automation.paths import CABINET_BARCODES_DIR_NAME, CABINET_CARDS_DIR_NAME


DEFAULT_DIGITAL_KEY_STAGES = [
    "Приемка МТО на склад",
    "Входной контроль и сверка паспорта",
    "Оцифровка паспорта и печать штрихкода",
    "Регистрация фактического поступления в 1С",
    "Привязка к номенклатуре и единице товара",
    "Размещение по месту хранения",
    "Комплектация шкафа / заказа",
    "Отгрузка в составе готового изделия",
]

DOCUMENT_READY_STAGE = DEFAULT_DIGITAL_KEY_STAGES[2]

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


def build_digital_key_route() -> str:
    return " -> ".join(DEFAULT_DIGITAL_KEY_STAGES)


def _ascii_slug(text: str) -> str:
    text = text.translate(CYRILLIC_TO_ASCII)
    text = re.sub(r"[^A-Za-z0-9]+", "-", text)
    return text.strip("-").upper() or "CABINET"


def _human_reference(*values: str) -> str:
    return " / ".join(value for value in values if value)


def _preferred_value(values: list[str]) -> str:
    cleaned = [value for value in values if value]
    if not cleaned:
        return ""
    return Counter(cleaned).most_common(1)[0][0]


def assign_grouping_metadata(document: DocumentResult) -> tuple[str, str, str, bool]:
    if document.manual_hold_separate:
        document.grouping_key = ""
        document.grouping_basis = "Документ оставлен отдельной позицией по решению пользователя"
        return "", document.grouping_basis, "", False

    if document.cabinet_reference or document.cabinet_factory_number:
        reference = _human_reference(
            document.cabinet_reference,
            f"зав. № {document.cabinet_factory_number}" if document.cabinet_factory_number else "",
        )
        key = f"CABINET::{_ascii_slug(reference)}"
        basis = "Явное обозначение шкафа в документе"
        document.grouping_key = key
        document.grouping_basis = basis
        return key, basis, reference, True

    if document.set_reference:
        key = f"SET::{_ascii_slug(document.set_reference)}"
        basis = "Явный код комплекта / заказчика в паспорте"
        document.grouping_key = key
        document.grouping_basis = basis
        return key, basis, document.set_reference, True

    if document.document_type == "group_passport":
        reference = document.document_number or document.equipment_name or document.source_name
        key = f"GROUP::{_ascii_slug(reference)}"
        basis = "Групповой паспорт на комплект поставки"
        document.grouping_key = key
        document.grouping_basis = basis
        return key, basis, reference, True

    if document.explicit_order_code:
        key = f"ORDER::{_ascii_slug(document.explicit_order_code)}"
        basis = "Код заказа из паспорта"
        document.grouping_key = key
        document.grouping_basis = f"{basis} (ожидается подтверждение второго документа или шкафа)"
        return key, basis, document.explicit_order_code, False

    document.grouping_key = ""
    document.grouping_basis = "Документ пока не привязан к шкафу или комплекту поставки"
    return "", document.grouping_basis, "", False


def cabinet_name_from_documents(
    results: list[DocumentResult],
    input_dir: Path,
    group_reference: str,
    grouping_basis: str,
) -> str:
    explicit_name = _preferred_value([result.cabinet_reference for result in results])
    if explicit_name:
        return explicit_name

    group_document = next((result for result in results if result.document_type == "group_passport"), None)
    if group_document:
        title = group_document.equipment_name or group_document.document_number or group_document.source_name
        if group_reference and group_reference != group_document.document_number:
            return f"Комплект поставки {group_reference} / {title}"
        return f"Комплект поставки / {title}"

    common_order = _preferred_value([result.explicit_order_code for result in results])
    if common_order:
        return f"Шкаф / заказ {common_order}"

    if group_reference:
        return f"Шкаф / комплект {group_reference}"

    return f"Шкаф / {input_dir.name}"


def build_cabinet_inventory_number(
    cabinet_name: str,
    group_reference: str,
    results: list[DocumentResult],
) -> str:
    factory_number = _preferred_value([result.cabinet_factory_number for result in results])
    if factory_number:
        normalized = _ascii_slug(factory_number)
        if normalized.startswith("CAB-"):
            return normalized[:28]
        return f"CAB-{normalized[:20]}"

    if group_reference:
        normalized = _ascii_slug(group_reference)
        if normalized.startswith("CAB-"):
            return normalized[:28]
        return f"CAB-{normalized[:20]}"

    digest = hashlib.sha1(
        f"{cabinet_name}|{'|'.join(result.document_number for result in results)}".encode("utf-8")
    ).hexdigest()[:8].upper()
    return f"CAB-{digest}"


def build_cabinet_barcode_value(cabinet_name: str, inventory_number: str) -> str:
    digest = hashlib.sha1(f"{cabinet_name}|{inventory_number}".encode("utf-8")).hexdigest()[:8].upper()
    return f"{_ascii_slug(inventory_number)[:24]}-{digest}"


def ensure_font() -> str:
    font_name = "Helvetica"
    font_dir = Path("/System/Library/Fonts/Supplemental")
    candidates = [
        font_dir / "Arial Unicode.ttf",
        font_dir / "Arial.ttf",
    ]
    for path in candidates:
        if path.exists():
            font_name = "PassportArialUnicode"
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, str(path)))
            break
    return font_name


def generate_cabinet_card_pdf(cabinet: CabinetResult, documents: list[DocumentResult], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_name = ensure_font()
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"Карточка шкафа {cabinet.cabinet_inventory_number}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "CabinetTitle",
        parent=styles["Heading1"],
        fontName=font_name,
        fontSize=22,
        leading=26,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=10,
    )
    normal_style = ParagraphStyle(
        "CabinetNormal",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=10.5,
        leading=13,
        textColor=colors.HexColor("#1f2937"),
    )
    header_style = ParagraphStyle(
        "CabinetHeader",
        parent=normal_style,
        fontName=font_name,
        fontSize=9.5,
        leading=11,
        textColor=colors.white,
    )

    story = [Paragraph("Карточка шкафа", title_style)]

    barcode_path = Path(cabinet.cabinet_barcode_image)
    barcode_block = ""
    if barcode_path.exists():
        barcode_img = PlatypusImage(str(barcode_path))
        barcode_img.drawWidth = 95 * mm
        barcode_img.drawHeight = 22 * mm
        barcode_block = barcode_img
    else:
        barcode_block = Paragraph("Штрихкод шкафа недоступен", normal_style)

    info_table = Table(
        [
            [
                barcode_block,
                Paragraph(
                    "<br/>".join(
                        [
                            f"<b>Наименование:</b> {cabinet.cabinet_name}",
                            f"<b>Инвентарный номер шкафа:</b> {cabinet.cabinet_inventory_number}",
                            f"<b>Основание группировки:</b> {cabinet.grouping_basis}",
                            f"<b>Групповой признак:</b> {cabinet.group_reference or '—'}",
                            f"<b>Заказ:</b> {cabinet.order_reference or '—'}",
                            f"<b>Место хранения:</b> {cabinet.storage_location}",
                            f"<b>Статус:</b> {cabinet.digital_key_status}",
                        ]
                    ),
                    normal_style,
                ),
            ]
        ],
        colWidths=[102 * mm, 72 * mm],
        hAlign="LEFT",
    )
    info_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#CBD5E1")),
            ]
        )
    )
    story.append(info_table)
    story.append(Spacer(1, 8 * mm))

    table_data = [
        [
            Paragraph("<b>№</b>", header_style),
            Paragraph("<b>Документ</b>", header_style),
            Paragraph("<b>Номер</b>", header_style),
            Paragraph("<b>Изделие</b>", header_style),
            Paragraph("<b>Серийный / инв.</b>", header_style),
        ]
    ]
    for index, document in enumerate(documents, start=1):
        table_data.append(
            [
                Paragraph(str(index), normal_style),
                Paragraph(document.source_name, normal_style),
                Paragraph(document.document_number or "—", normal_style),
                Paragraph(document.equipment_name or "—", normal_style),
                Paragraph(document.inventory_number or ", ".join(document.serial_numbers[:3]) or "—", normal_style),
            ]
        )

    documents_table = Table(
        table_data,
        colWidths=[10 * mm, 52 * mm, 34 * mm, 55 * mm, 29 * mm],
        repeatRows=1,
        hAlign="LEFT",
    )
    documents_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F766E")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    story.append(Paragraph("Состав шкафа", ParagraphStyle("Section", parent=title_style, fontSize=15, leading=18, spaceAfter=8)))
    story.append(documents_table)

    doc.build(story)
    return output_path


def build_cabinet_result(
    results: list[DocumentResult],
    input_dir: Path,
    output_dir: Path,
    grouping_key: str,
    grouping_basis: str,
    group_reference: str,
) -> CabinetResult:
    cabinet_name = cabinet_name_from_documents(results, input_dir, group_reference, grouping_basis)
    cabinet_inventory_number = build_cabinet_inventory_number(cabinet_name, group_reference, results)
    cabinet_barcode_value = build_cabinet_barcode_value(cabinet_name, cabinet_inventory_number)
    cabinet_barcode_path = generate_code128_png(
        cabinet_barcode_value,
        output_dir / CABINET_BARCODES_DIR_NAME / cabinet_inventory_number,
    )

    explicit_order = _preferred_value([result.explicit_order_code for result in results])
    order_reference = explicit_order or ""
    storage_location = _preferred_value([result.storage_location for result in results])
    digital_key_status = "Сформирован набор документации шкафа, ожидает регистрацию в 1С"
    digital_key_route = build_digital_key_route()

    cabinet = CabinetResult(
        cabinet_name=cabinet_name,
        cabinet_inventory_number=cabinet_inventory_number,
        cabinet_barcode_value=cabinet_barcode_value,
        cabinet_barcode_image=str(cabinet_barcode_path.resolve()),
        cabinet_card_pdf="",
        group_reference=group_reference,
        grouping_key=grouping_key,
        grouping_basis=grouping_basis,
        storage_location=storage_location,
        order_reference=order_reference,
        digital_key_status=digital_key_status,
        digital_key_route=digital_key_route,
        related_documents=[result.source_name for result in results],
        related_document_numbers=[result.document_number for result in results if result.document_number],
        related_serial_numbers=[
            serial
            for result in results
            for serial in result.serial_numbers
        ],
        documents_count=len(results),
        serial_count=sum(len(result.serial_numbers) for result in results),
    )

    card_path = generate_cabinet_card_pdf(
        cabinet,
        results,
        output_dir / CABINET_CARDS_DIR_NAME / f"{cabinet_inventory_number}.pdf",
    )
    cabinet.cabinet_card_pdf = str(card_path.resolve())

    for result in results:
        result.cabinet_name = cabinet.cabinet_name
        result.cabinet_inventory_number = cabinet.cabinet_inventory_number
        result.cabinet_barcode_value = cabinet.cabinet_barcode_value
        result.grouping_key = grouping_key
        result.grouping_basis = grouping_basis

    return cabinet


def group_documents_into_cabinets(
    results: list[DocumentResult],
    input_dir: Path,
    output_dir: Path,
) -> list[CabinetResult]:
    grouped: dict[str, list[DocumentResult]] = defaultdict(list)
    pending_order_groups: dict[str, list[DocumentResult]] = defaultdict(list)
    group_meta: dict[str, tuple[str, str]] = {}

    for result in results:
        key, basis, reference, eligible = assign_grouping_metadata(result)
        if not key:
            continue

        group_meta[key] = (basis, reference)
        if eligible:
            grouped[key].append(result)
        else:
            pending_order_groups[key].append(result)

    for key, docs in pending_order_groups.items():
        if len(docs) > 1:
            grouped[key].extend(docs)
            basis, reference = group_meta[key]
            for doc in docs:
                doc.grouping_basis = basis

    cabinets: list[CabinetResult] = []
    for key in sorted(grouped):
        docs = grouped[key]
        basis, reference = group_meta[key]
        cabinets.append(
            build_cabinet_result(
                docs,
                input_dir=input_dir,
                output_dir=output_dir,
                grouping_key=key,
                grouping_basis=basis,
                group_reference=reference,
            )
        )

    return cabinets
