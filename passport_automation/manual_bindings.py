from __future__ import annotations

from pathlib import Path

import pandas as pd

from passport_automation.models import DocumentResult


MANUAL_BINDING_COLUMNS = [
    "Источник",
    "НомерДокумента",
    "Изделие",
    "ЗаводскиеНомера",
    "ТекущийШкаф",
    "ТекущийНомерШкафа",
    "ТекущееОснование",
    "ПредлагаемыйЗаказ",
    "Превью",
    "РежимПривязки",
    "НазваниеШкафа",
    "КодКомплекта",
    "КодЗаказа",
    "НомерШкафа",
    "Комментарий",
]

SEPARATE_MODE = "Оставить отдельно"
MANUAL_CABINET_MODE = "Шкаф"


def _clean_row(row: dict[str, object]) -> dict[str, str]:
    return {str(key): str(value) if value is not None else "" for key, value in row.items()}


def _existing_bindings(bindings_csv: Path) -> dict[str, dict[str, str]]:
    if not bindings_csv.exists():
        return {}

    df = pd.read_csv(bindings_csv).fillna("")
    existing: dict[str, dict[str, str]] = {}
    for row in df.to_dict(orient="records"):
        source_name = str(row.get("Источник", "")).strip()
        if source_name:
            existing[source_name] = _clean_row(row)
    return existing


def apply_manual_bindings(results: list[DocumentResult], bindings_csv: Path) -> int:
    existing = _existing_bindings(bindings_csv)
    applied_count = 0

    for result in results:
        row = existing.get(result.source_name)
        if not row:
            continue

        binding_mode = row.get("РежимПривязки", "").strip()
        manual_cabinet_name = row.get("НазваниеШкафа", "").strip()
        manual_set_code = row.get("КодКомплекта", "").strip()
        manual_order_code = row.get("КодЗаказа", "").strip()
        manual_factory_number = row.get("НомерШкафа", "").strip()
        comment = row.get("Комментарий", "").strip()

        if binding_mode == SEPARATE_MODE:
            result.manual_hold_separate = True
            result.cabinet_reference = ""
            result.cabinet_factory_number = ""
            result.grouping_key = ""
            result.cabinet_name = ""
            result.cabinet_inventory_number = ""
            result.cabinet_barcode_value = ""
            result.grouping_basis = "Документ оставлен отдельной позицией по решению пользователя"
            applied_count += 1
            continue

        has_manual_target = any([manual_cabinet_name, manual_set_code, manual_order_code, manual_factory_number])
        if not has_manual_target and not comment and binding_mode != MANUAL_CABINET_MODE:
            result.manual_hold_separate = False
            continue

        result.manual_hold_separate = False
        result.cabinet_reference = ""
        result.cabinet_factory_number = ""

        if manual_set_code:
            result.set_reference = manual_set_code
        if manual_order_code:
            result.explicit_order_code = manual_order_code
            result.order_reference = manual_order_code
            if not result.item_unit:
                result.item_unit = manual_order_code
        if manual_cabinet_name:
            result.cabinet_reference = manual_cabinet_name
        if manual_factory_number:
            result.cabinet_factory_number = manual_factory_number

        if has_manual_target:
            result.grouping_basis = "Ручная привязка пользователя"
            applied_count += 1

    return applied_count


def build_manual_binding_records(results: list[DocumentResult], bindings_csv: Path) -> list[dict[str, str]]:
    existing = _existing_bindings(bindings_csv)
    records: list[dict[str, str]] = []

    for result in results:
        row = existing.get(result.source_name, {})
        records.append(
            {
                "Источник": result.source_name,
                "НомерДокумента": result.document_number,
                "Изделие": result.equipment_name,
                "ЗаводскиеНомера": ", ".join(result.serial_numbers),
                "ТекущийШкаф": result.cabinet_name,
                "ТекущийНомерШкафа": result.cabinet_inventory_number,
                "ТекущееОснование": result.grouping_basis,
                "ПредлагаемыйЗаказ": result.explicit_order_code or result.order_reference,
                "Превью": result.preview_image,
                "РежимПривязки": row.get("РежимПривязки", SEPARATE_MODE if result.manual_hold_separate else ""),
                "НазваниеШкафа": row.get("НазваниеШкафа", ""),
                "КодКомплекта": row.get("КодКомплекта", ""),
                "КодЗаказа": row.get("КодЗаказа", ""),
                "НомерШкафа": row.get("НомерШкафа", ""),
                "Комментарий": row.get("Комментарий", ""),
            }
        )

    return records


def write_manual_bindings_csv(results: list[DocumentResult], bindings_csv: Path) -> list[dict[str, str]]:
    records = build_manual_binding_records(results, bindings_csv)
    pd.DataFrame(records, columns=MANUAL_BINDING_COLUMNS).to_csv(bindings_csv, index=False)
    return records
