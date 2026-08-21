from __future__ import annotations

import base64
import json
from pathlib import Path

import pandas as pd
from pandas.errors import EmptyDataError
from jinja2 import Environment, FileSystemLoader, select_autoescape

from passport_automation.cabinet import DEFAULT_DIGITAL_KEY_STAGES
from passport_automation.manual_bindings import write_manual_bindings_csv
from passport_automation.models import CabinetResult, DocumentResult
from passport_automation.paths import MANUAL_BINDINGS_CSV_NAME


PART_REGISTRY_COLUMNS = [
    "Источник",
    "Файл",
    "Позиция детали по чертежу",
    "Обозначение детали",
    "Наименование детали",
    "Наружный диаметр, мм",
    "Толщина стенки, мм",
    "Количество деталей, шт.",
    "Изготовитель детали",
    "Номер сертификата, паспорта",
    "Номер плавки или партии",
    "Марка стали, ГОСТ или ТУ",
    "ГОСТ, ОСТ или ТУ на изготовление",
    "Статус извлечения",
]


def _build_environment() -> Environment:
    template_dir = Path(__file__).resolve().parent / "templates"
    return Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def write_documents_csv(results: list[DocumentResult], output_path: Path) -> None:
    df = pd.DataFrame([result.to_row() for result in results])
    df.to_csv(output_path, index=False)


def build_part_registry_records(results: list[DocumentResult]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for result in results:
        for record in result.part_records:
            rows.append(record.to_row())
    return rows


def write_parts_registry_csv(results: list[DocumentResult], output_path: Path) -> None:
    pd.DataFrame(build_part_registry_records(results), columns=PART_REGISTRY_COLUMNS).to_csv(output_path, index=False)


def write_parts_registry_excel(results: list[DocumentResult], output_path: Path) -> None:
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        pd.DataFrame(build_part_registry_records(results), columns=PART_REGISTRY_COLUMNS).to_excel(
            writer,
            sheet_name="parts_registry",
            index=False,
        )


def build_one_c_records(results: list[DocumentResult]) -> list[dict[str, object]]:
    records = []
    for result in results:
        records.append(
            {
                "Источник": result.source_name,
                "Шкаф": result.cabinet_name,
                "ИнвентарныйНомерШкафа": result.cabinet_inventory_number,
                "ШтрихкодШкафа": result.cabinet_barcode_value,
                "Заказ": result.order_reference,
                "КодЗаказаИзПаспорта": result.explicit_order_code,
                "КодКомплекта": result.set_reference,
                "ПризнакШкафа": result.cabinet_reference,
                "НомерШкафа": result.cabinet_factory_number,
                "ОснованиеГруппировки": result.grouping_basis,
                "ЕдиницаТовара": result.item_unit,
                "МестоХранения": result.storage_location,
                "КодНоменклатуры": result.nomenclature_code,
                "НоменклатурнаяПозиция": result.nomenclature_position,
                "ТипДокумента": result.document_type,
                "НаименованиеИзделия": result.equipment_name,
                "Производитель": result.manufacturer,
                "НомерДокумента": result.document_number,
                "ЗаводскиеНомера": ", ".join(result.serial_numbers),
                "ИнвентарныйНомер": result.inventory_number,
                "ДатаВыпуска": result.issue_date,
                "ШтрихкодПаспорта": result.barcode_value,
                "ПутьКШтрихкодуПаспорта": result.barcode_image,
                "ЦифровойКлюч": result.digital_key_id,
                "СтатусЦифровогоКлюча": result.digital_key_status,
                "ТекущийЭтапЦифровогоКлюча": result.digital_key_current_stage,
                "МаршрутЦифровогоКлюча": result.digital_key_route,
                "ТехническиеДанные": result.technical_data,
                "Правила": result.rules_summary,
                "Ресурсы": result.resources_summary,
                "ПутьКОбновленномуPDF": result.stamped_pdf,
                "СтатусПроверки": "Требуется проверка" if result.review_flags else "Автоматически обработан",
            }
        )
    return records


def write_documents_for_1c_csv(results: list[DocumentResult], output_path: Path) -> None:
    pd.DataFrame(build_one_c_records(results)).to_csv(output_path, index=False)


def write_serials_csv(results: list[DocumentResult], output_path: Path) -> None:
    rows = []
    for result in results:
        serials = result.serial_numbers or [""]
        for serial in serials:
            rows.append(
                {
                    "source_name": result.source_name,
                    "cabinet_name": result.cabinet_name,
                    "cabinet_inventory_number": result.cabinet_inventory_number,
                    "document_number": result.document_number,
                    "explicit_order_code": result.explicit_order_code,
                    "set_reference": result.set_reference,
                    "equipment_name": result.equipment_name,
                    "serial_number": serial,
                    "inventory_number": result.inventory_number,
                    "barcode_value": result.barcode_value,
                    "digital_key_status": result.digital_key_status,
                }
            )

    pd.DataFrame(rows).to_csv(output_path, index=False)


def build_digital_key_journal(results: list[DocumentResult]) -> list[dict[str, object]]:
    rows = []
    for result in results:
        for stage_index, stage_name in enumerate(DEFAULT_DIGITAL_KEY_STAGES, start=1):
            if stage_name == result.digital_key_current_stage:
                stage_status = "current"
            elif DEFAULT_DIGITAL_KEY_STAGES.index(result.digital_key_current_stage) > stage_index - 1:
                stage_status = "completed"
            else:
                stage_status = "pending"

            rows.append(
                {
                    "Источник": result.source_name,
                    "Шкаф": result.cabinet_name,
                    "ОснованиеГруппировки": result.grouping_basis,
                    "ЦифровойКлюч": result.digital_key_id,
                    "ШтрихкодПаспорта": result.barcode_value,
                    "ЭтапНомер": stage_index,
                    "Этап": stage_name,
                    "СтатусЭтапа": stage_status,
                }
            )
    return rows


def write_digital_key_journal(results: list[DocumentResult], output_path: Path) -> None:
    pd.DataFrame(build_digital_key_journal(results)).to_csv(output_path, index=False)


def write_cabinets_csv(cabinets: list[CabinetResult], output_path: Path) -> None:
    pd.DataFrame([cabinet.to_row() for cabinet in cabinets]).to_csv(output_path, index=False)


def write_cabinet_documents_csv(results: list[DocumentResult], output_path: Path) -> None:
    rows = []
    for result in results:
        rows.append(
            {
                "Шкаф": result.cabinet_name,
                "ИнвентарныйНомерШкафа": result.cabinet_inventory_number,
                "ОснованиеГруппировки": result.grouping_basis,
                "ГрупповойПризнак": result.set_reference or result.cabinet_reference or result.explicit_order_code,
                "НомерДокумента": result.document_number,
                "Документ": result.source_name,
                "Изделие": result.equipment_name,
                "СерийныеНомера": ", ".join(result.serial_numbers),
                "ИнвентарныйНомер": result.inventory_number,
                "ШтрихкодПаспорта": result.barcode_value,
                "ОбновленныйPDF": result.stamped_pdf,
            }
        )

    pd.DataFrame(rows).to_csv(output_path, index=False)


def write_manual_binding_cards(results: list[DocumentResult], output_csv: Path, output_html: Path) -> None:
    records = write_manual_bindings_csv(results, output_csv)
    env = _build_environment()
    template = env.get_template("binding_cards.html.j2")
    html = template.render(records=records, total_records=len(records))
    output_html.write_text(html, encoding="utf-8")


def _safe_read_csv(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path)
    except (FileNotFoundError, EmptyDataError):
        return pd.DataFrame()


def write_excel(
    results: list[DocumentResult],
    cabinets: list[CabinetResult],
    output_path: Path,
) -> None:
    documents_df = pd.DataFrame([result.to_row() for result in results])
    serials_df = _safe_read_csv(output_path.parent / "serial_numbers.csv")
    one_c_df = pd.DataFrame(build_one_c_records(results))
    key_journal_df = pd.DataFrame(build_digital_key_journal(results))
    parts_registry_df = pd.DataFrame(build_part_registry_records(results), columns=PART_REGISTRY_COLUMNS)
    cabinets_df = pd.DataFrame([cabinet.to_row() for cabinet in cabinets])
    cabinet_docs_df = _safe_read_csv(output_path.parent / "cabinet_documents.csv")
    manual_bindings_path = output_path.parent / MANUAL_BINDINGS_CSV_NAME
    manual_bindings_df = _safe_read_csv(manual_bindings_path)

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        documents_df.to_excel(writer, sheet_name="documents", index=False)
        one_c_df.to_excel(writer, sheet_name="one_c_export", index=False)
        parts_registry_df.to_excel(writer, sheet_name="parts_registry", index=False)
        serials_df.to_excel(writer, sheet_name="serial_numbers", index=False)
        key_journal_df.to_excel(writer, sheet_name="digital_key_journal", index=False)
        cabinets_df.to_excel(writer, sheet_name="cabinets", index=False)
        cabinet_docs_df.to_excel(writer, sheet_name="cabinet_documents", index=False)
        manual_bindings_df.to_excel(writer, sheet_name="manual_bindings", index=False)


def write_json(results: list[DocumentResult], cabinets: list[CabinetResult], output_path: Path) -> None:
    payload = {
        "documents": [],
        "cabinets": [cabinet.to_row() for cabinet in cabinets],
        "parts_registry": build_part_registry_records(results),
    }
    for result in results:
        row = result.to_row()
        row["ocr_text"] = result.ocr_text
        payload["documents"].append(row)

    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_html_report(
    results: list[DocumentResult],
    cabinets: list[CabinetResult],
    output_path: Path,
) -> None:
    env = _build_environment()
    template = env.get_template("report.html.j2")
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    brand_logo_file = assets_dir / "document_ai_logo.png"
    if not brand_logo_file.exists():
        brand_logo_file = assets_dir / "document_ai_logo.svg"
    logo_mime = "image/svg+xml" if brand_logo_file.suffix.lower() == ".svg" else "image/png"
    logo_data = base64.b64encode(brand_logo_file.read_bytes()).decode("ascii")
    brand_logo_path = f"data:{logo_mime};base64,{logo_data}"

    html = template.render(
        results=results,
        cabinets=cabinets,
        total_documents=len(results),
        total_cabinets=len(cabinets),
        flagged_documents=sum(1 for result in results if result.review_flags),
        brand_logo_path=brand_logo_path,
    )
    output_path.write_text(html, encoding="utf-8")
