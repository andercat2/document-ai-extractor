from __future__ import annotations

import argparse
import re
from collections.abc import Callable
from pathlib import Path

from pypdf import PdfReader

from passport_automation.barcode import generate_code128_png
from passport_automation.cabinet import DOCUMENT_READY_STAGE, group_documents_into_cabinets
from passport_automation.extractors import build_document_result
from passport_automation.manual_bindings import apply_manual_bindings
from passport_automation.models import OCRLine, PageOCR
from passport_automation.ocr_backend import OCREngine, create_ocr_engine
from passport_automation.onec_integration import (
    ONEC_EXCHANGE_JSON_NAME,
    ONEC_EXCHANGE_LOG_NAME,
    ONEC_EXCHANGE_ZIP_NAME,
    write_onec_exchange_package,
)
from passport_automation.paths import (
    BARCODES_DIR_NAME,
    CABINET_BARCODES_DIR_NAME,
    CABINET_CARDS_DIR_NAME,
    DEFAULT_OUTPUT_DIR_NAME,
    MANUAL_BINDINGS_CSV_NAME,
    MANUAL_BINDINGS_HTML_NAME,
    PREVIEWS_DIR_NAME,
    STAMPED_PDFS_DIR_NAME,
)
from passport_automation.pdf_artifacts import stamp_pdf_with_barcode
from passport_automation.render import render_pdf_first_page_to_image, render_pdf_to_images
from passport_automation.reporting import (
    write_cabinet_documents_csv,
    write_cabinets_csv,
    write_documents_csv,
    write_documents_for_1c_csv,
    write_digital_key_journal,
    write_excel,
    write_html_report,
    write_json,
    write_manual_binding_cards,
    write_parts_registry_csv,
    write_parts_registry_excel,
    write_serials_csv,
)

ProgressCallback = Callable[[int, int, str], None]


def slugify(text: str) -> str:
    text = re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE)
    return re.sub(r"_+", "_", text).strip("_") or "document"


def discover_pdfs(input_dir: Path, skip_regex: str) -> list[Path]:
    pattern = re.compile(skip_regex, re.IGNORECASE) if skip_regex.strip() else None
    excluded_dir_names = {
        DEFAULT_OUTPUT_DIR_NAME,
        "Результаты",
        PREVIEWS_DIR_NAME,
        BARCODES_DIR_NAME,
        STAMPED_PDFS_DIR_NAME,
        CABINET_BARCODES_DIR_NAME,
        CABINET_CARDS_DIR_NAME,
    }
    pdfs = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() != ".pdf":
            continue
        if any(part in excluded_dir_names for part in path.relative_to(input_dir).parts[:-1]):
            continue
        relative_name = str(path.relative_to(input_dir))
        if pattern and (pattern.search(path.name) or pattern.search(relative_name)):
            continue
        pdfs.append(path)
    return pdfs


def _extract_pdf_text_layer_pages(pdf_path: Path) -> list[str]:
    reader = PdfReader(str(pdf_path))
    page_texts: list[str] = []
    for page in reader.pages:
        page_texts.append((page.extract_text() or "").strip())
    return page_texts


def _text_layer_is_usable(page_texts: list[str]) -> bool:
    combined = "\n".join(text for text in page_texts if text)
    alpha_chars = sum(1 for ch in combined if ch.isalpha())
    long_lines = sum(1 for line in combined.splitlines() if len(line.strip()) >= 12)
    return alpha_chars >= 180 and long_lines >= 5


def _lines_from_text_layer(page_text: str) -> list[OCRLine]:
    source_lines = [line.strip() for line in page_text.splitlines() if line.strip()]
    if not source_lines:
        return []

    step = min(0.05, 0.88 / max(len(source_lines), 1))
    line_height = max(0.018, step * 0.8)
    synthetic: list[OCRLine] = []
    for index, line in enumerate(source_lines):
        y = min(0.95, 0.05 + index * step)
        synthetic.append(
            OCRLine(
                text=line,
                confidence=1.0,
                x=0.06,
                y=y,
                width=0.88,
                height=line_height,
            )
        )
    return synthetic


def _pages_from_text_layer(page_texts: list[str], preview_image_path: Path) -> list[PageOCR]:
    pages: list[PageOCR] = []
    for page_number, page_text in enumerate(page_texts, start=1):
        pages.append(
            PageOCR(
                page_number=page_number,
                image_path=preview_image_path,
                lines=_lines_from_text_layer(page_text),
            )
        )
    return pages


def process_pdf(
    pdf_path: Path,
    output_dir: Path,
    ocr_engine: OCREngine,
    render_scale: float,
) -> object:
    slug = slugify(pdf_path.stem)
    preview_dir = output_dir / PREVIEWS_DIR_NAME / slug
    barcode_dir = output_dir / BARCODES_DIR_NAME
    stamped_pdf_dir = output_dir / STAMPED_PDFS_DIR_NAME

    page_texts = _extract_pdf_text_layer_pages(pdf_path)
    uses_text_layer = _text_layer_is_usable(page_texts)
    placement_lines: list[OCRLine] = []

    if uses_text_layer:
        preview_image = render_pdf_first_page_to_image(pdf_path, preview_dir, scale=min(render_scale, 2.0))
        if preview_image is None:
            raise ValueError(f"Не удалось подготовить превью первой страницы для {pdf_path.name}")
        pages = _pages_from_text_layer(page_texts, preview_image)
    else:
        page_images = render_pdf_to_images(pdf_path, preview_dir, scale=render_scale)
        pages = []
        for page_number, image_path in enumerate(page_images, start=1):
            lines = ocr_engine.recognize(image_path)
            pages.append(PageOCR(page_number=page_number, image_path=image_path, lines=lines))
        preview_image = page_images[0] if page_images else None
        placement_lines = pages[0].lines if pages else []

    placeholder_barcode = barcode_dir / f"{slug}.png"
    document = build_document_result(
        source_file=pdf_path,
        pages=pages,
        barcode_image="",
        preview_image=str(Path(PREVIEWS_DIR_NAME) / slug / preview_image.name) if preview_image else "",
    )
    barcode_path = generate_code128_png(document.barcode_value, placeholder_barcode)
    stamped_pdf_path, placement_name = stamp_pdf_with_barcode(
        source_pdf=pdf_path,
        barcode_image=barcode_path,
        output_pdf=stamped_pdf_dir / f"{slug}.pdf",
        first_page_lines=placement_lines,
    )
    document.barcode_image = str(Path(BARCODES_DIR_NAME) / barcode_path.name)
    document.stamped_pdf = str(Path(STAMPED_PDFS_DIR_NAME) / stamped_pdf_path.name)
    document.barcode_placement = placement_name
    document.digital_key_status = "Штрихкод нанесен, цифровой ключ готов к регистрации в 1С"
    document.digital_key_current_stage = DOCUMENT_READY_STAGE
    return document


def artifact_paths(output_dir: Path) -> dict[str, Path]:
    return {
        "documents_csv": output_dir / "documents.csv",
        "documents_for_1c_csv": output_dir / "documents_for_1c.csv",
        "parts_registry_csv": output_dir / "parts_registry.csv",
        "parts_registry_xlsx": output_dir / "parts_registry.xlsx",
        "serial_numbers_csv": output_dir / "serial_numbers.csv",
        "digital_key_journal_csv": output_dir / "digital_key_journal.csv",
        "cabinets_csv": output_dir / "cabinets.csv",
        "cabinet_documents_csv": output_dir / "cabinet_documents.csv",
        "documents_xlsx": output_dir / "documents.xlsx",
        "results_json": output_dir / "results.json",
        "report_html": output_dir / "review_report.html",
        "manual_bindings_csv": output_dir / MANUAL_BINDINGS_CSV_NAME,
        "manual_bindings_html": output_dir / MANUAL_BINDINGS_HTML_NAME,
        "stamped_pdfs_dir": output_dir / STAMPED_PDFS_DIR_NAME,
        "cabinet_cards_dir": output_dir / CABINET_CARDS_DIR_NAME,
        "cabinet_barcodes_dir": output_dir / CABINET_BARCODES_DIR_NAME,
        "onec_exchange_json": output_dir / ONEC_EXCHANGE_JSON_NAME,
        "onec_exchange_zip": output_dir / ONEC_EXCHANGE_ZIP_NAME,
        "onec_exchange_log": output_dir / ONEC_EXCHANGE_LOG_NAME,
    }


def write_artifacts(results: list[object], cabinets: list[object], output_dir: Path) -> dict[str, str]:
    paths = artifact_paths(output_dir)
    write_documents_csv(results, paths["documents_csv"])
    write_documents_for_1c_csv(results, paths["documents_for_1c_csv"])
    write_parts_registry_csv(results, paths["parts_registry_csv"])
    write_parts_registry_excel(results, paths["parts_registry_xlsx"])
    write_serials_csv(results, paths["serial_numbers_csv"])
    write_digital_key_journal(results, paths["digital_key_journal_csv"])
    write_cabinets_csv(cabinets, paths["cabinets_csv"])
    write_cabinet_documents_csv(results, paths["cabinet_documents_csv"])
    write_manual_binding_cards(results, paths["manual_bindings_csv"], paths["manual_bindings_html"])
    write_excel(results, cabinets, paths["documents_xlsx"])
    write_json(results, cabinets, paths["results_json"])
    write_html_report(results, cabinets, paths["report_html"])
    exchange_paths = write_onec_exchange_package(output_dir)

    resolved_paths = {name: str(path.resolve()) for name, path in paths.items()}
    resolved_paths.update(exchange_paths)
    return resolved_paths


def run_pipeline(
    input_dir: Path,
    output_dir: Path,
    render_scale: float = 2.0,
    skip_regex: str = r"(Задача\s*1|Разбор|Экранная форма|^refr\.pdf$)",
    ocr_backend: str = "auto",
    progress_callback: ProgressCallback | None = None,
) -> dict[str, object]:
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    pdfs = discover_pdfs(input_dir, skip_regex=skip_regex)
    ocr_engine = create_ocr_engine(ocr_backend)
    paths = artifact_paths(output_dir)

    if progress_callback:
        progress_callback(
            0,
            len(pdfs),
            f"Найдено PDF для обработки: {len(pdfs)} • OCR backend: {getattr(ocr_engine, 'name', 'unknown')}",
        )

    if not pdfs:
        raise ValueError(
            "Во входной папке не найдено PDF-файлов для обработки. "
            "Проверьте, что в каталоге или его вложенных папках есть файлы .pdf, "
            "и что шаблон пропуска не исключает их все."
        )

    results = []
    for index, pdf_path in enumerate(pdfs, start=1):
        if progress_callback:
            progress_callback(index - 1, len(pdfs), f"Обрабатывается: {pdf_path.name}")

        document = process_pdf(
            pdf_path=pdf_path,
            output_dir=output_dir,
            ocr_engine=ocr_engine,
            render_scale=render_scale,
        )
        relative_source = pdf_path.relative_to(input_dir)
        document.source_file = relative_source
        for part_record in document.part_records:
            part_record.source_file = str(relative_source)
        results.append(document)

        if progress_callback:
            progress_callback(index, len(pdfs), f"Готово: {pdf_path.name}")

    manual_bindings_applied = apply_manual_bindings(results, paths["manual_bindings_csv"])
    cabinets = group_documents_into_cabinets(results, input_dir=input_dir, output_dir=output_dir) if results else []
    artifacts = write_artifacts(results, cabinets, output_dir)

    summary = {
        "documents_processed": len(results),
        "documents_flagged": sum(1 for result in results if result.review_flags),
        "cabinets_processed": len(cabinets),
        "manual_bindings_applied": manual_bindings_applied,
        "output_dir": str(output_dir.resolve()),
        "input_dir": str(input_dir.resolve()),
        "pdf_count": len(pdfs),
        "ocr_backend": getattr(ocr_engine, "name", ocr_backend),
        **artifacts,
    }

    if progress_callback:
        progress_callback(len(pdfs), len(pdfs), "Обработка завершена")

    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OCR and digitization pipeline for equipment passports."
    )
    parser.add_argument("--input-dir", required=True, help="Directory with PDF files")
    parser.add_argument("--output-dir", required=True, help="Directory for artifacts")
    parser.add_argument(
        "--render-scale",
        type=float,
        default=2.0,
        help="PDF render scale. Higher value improves OCR but increases runtime.",
    )
    parser.add_argument(
        "--skip-regex",
        default=r"(Задача\s*1|Разбор|Экранная форма|^refr\.pdf$)",
        help="Regex for service PDFs that should be skipped.",
    )
    parser.add_argument(
        "--ocr-backend",
        default="auto",
        choices=["auto", "vision", "rapidocr", "windowsocr", "paddleocr"],
        help="OCR backend: auto, vision (macOS Vision), paddleocr (Windows CPU), windowsocr (Windows OCR) or rapidocr (cross-platform ONNX).",
    )
    parser.add_argument("--one-c-endpoint", default="", help="HTTP endpoint опубликованного сервиса 1С.")
    parser.add_argument("--one-c-username", default="", help="Логин для basic-аутентификации 1С.")
    parser.add_argument("--one-c-password", default="", help="Пароль для basic-аутентификации 1С.")
    parser.add_argument("--one-c-token", default="", help="Bearer-токен для HTTP-сервиса 1С.")
    parser.add_argument(
        "--one-c-timeout",
        type=int,
        default=30,
        help="Таймаут отправки обменного пакета в 1С в секундах.",
    )
    parser.add_argument(
        "--one-c-send-format",
        choices=("zip", "json"),
        default="zip",
        help="Формат отправки пакета в HTTP-сервис 1С.",
    )
    parser.add_argument(
        "--one-c-disable-ssl-verify",
        action="store_true",
        help="Отключить проверку SSL-сертификата при отправке пакета в 1С.",
    )
    parser.add_argument(
        "--one-c-auto-send",
        action="store_true",
        help="Сразу отправить обменный пакет в HTTP-сервис 1С после обработки.",
    )
    return parser
