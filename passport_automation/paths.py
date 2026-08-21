from __future__ import annotations

DEFAULT_OUTPUT_DIR_NAME = "_Результат_оцифровки_паспортов"

PREVIEWS_DIR_NAME = "Превью_страниц"
BARCODES_DIR_NAME = "Штрихкоды_документов"
STAMPED_PDFS_DIR_NAME = "Паспорта_со_штрихкодом"
CABINET_BARCODES_DIR_NAME = "Штрихкоды_шкафов"
CABINET_CARDS_DIR_NAME = "Карточки_шкафов"

MANUAL_BINDINGS_CSV_NAME = "Карточки_привязки.csv"
MANUAL_BINDINGS_HTML_NAME = "Карточки_привязки.html"


def is_default_output_dir_name(path_text: str) -> bool:
    stripped = path_text.rstrip("/").rstrip("\\")
    return stripped.endswith(DEFAULT_OUTPUT_DIR_NAME) or stripped.endswith("_passport_ocr_output")
