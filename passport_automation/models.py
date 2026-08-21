from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class OCRLine:
    text: str
    confidence: float
    x: float
    y: float
    width: float
    height: float


@dataclass
class PageOCR:
    page_number: int
    image_path: Path
    lines: list[OCRLine] = field(default_factory=list)

    @property
    def plain_text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass
class PartRegistryRecord:
    source_name: str
    source_file: str
    drawing_position: str
    detail_designation: str
    detail_name: str
    outer_diameter_mm: str
    wall_thickness_mm: str
    quantity: str
    manufacturer: str
    certificate_number: str
    heat_or_batch_number: str
    steel_grade_standard: str
    manufacture_standard: str
    extraction_status: str

    def to_row(self) -> dict[str, object]:
        return {
            "Источник": self.source_name,
            "Файл": self.source_file,
            "Позиция детали по чертежу": self.drawing_position,
            "Обозначение детали": self.detail_designation,
            "Наименование детали": self.detail_name,
            "Наружный диаметр, мм": self.outer_diameter_mm,
            "Толщина стенки, мм": self.wall_thickness_mm,
            "Количество деталей, шт.": self.quantity,
            "Изготовитель детали": self.manufacturer,
            "Номер сертификата, паспорта": self.certificate_number,
            "Номер плавки или партии": self.heat_or_batch_number,
            "Марка стали, ГОСТ или ТУ": self.steel_grade_standard,
            "ГОСТ, ОСТ или ТУ на изготовление": self.manufacture_standard,
            "Статус извлечения": self.extraction_status,
        }


@dataclass
class DocumentResult:
    source_file: Path
    source_name: str
    document_type: str
    document_title: str
    equipment_name: str
    manufacturer: str
    document_number: str
    issue_date: str
    inventory_number: str
    nomenclature_code: str
    nomenclature_position: str
    order_reference: str
    explicit_order_code: str
    set_reference: str
    cabinet_reference: str
    cabinet_factory_number: str
    grouping_key: str
    grouping_basis: str
    item_unit: str
    storage_location: str
    digital_key_id: str
    digital_key_status: str
    digital_key_current_stage: str
    digital_key_route: str
    technical_data: str
    rules_summary: str
    resources_summary: str
    serial_numbers: list[str]
    serial_count: int
    page_count: int
    avg_confidence: float
    barcode_value: str
    barcode_image: str
    preview_image: str
    stamped_pdf: str
    barcode_placement: str
    cabinet_name: str
    cabinet_inventory_number: str
    cabinet_barcode_value: str
    manual_hold_separate: bool
    review_flags: list[str]
    part_records: list[PartRegistryRecord]
    ocr_text: str

    def to_row(self) -> dict[str, object]:
        return {
            "source_name": self.source_name,
            "source_file": str(self.source_file),
            "document_type": self.document_type,
            "document_title": self.document_title,
            "equipment_name": self.equipment_name,
            "manufacturer": self.manufacturer,
            "document_number": self.document_number,
            "issue_date": self.issue_date,
            "inventory_number": self.inventory_number,
            "nomenclature_code": self.nomenclature_code,
            "nomenclature_position": self.nomenclature_position,
            "order_reference": self.order_reference,
            "explicit_order_code": self.explicit_order_code,
            "set_reference": self.set_reference,
            "cabinet_reference": self.cabinet_reference,
            "cabinet_factory_number": self.cabinet_factory_number,
            "grouping_key": self.grouping_key,
            "grouping_basis": self.grouping_basis,
            "item_unit": self.item_unit,
            "storage_location": self.storage_location,
            "digital_key_id": self.digital_key_id,
            "digital_key_status": self.digital_key_status,
            "digital_key_current_stage": self.digital_key_current_stage,
            "digital_key_route": self.digital_key_route,
            "technical_data": self.technical_data,
            "rules_summary": self.rules_summary,
            "resources_summary": self.resources_summary,
            "serial_numbers": ", ".join(self.serial_numbers),
            "serial_count": self.serial_count,
            "page_count": self.page_count,
            "avg_confidence": round(self.avg_confidence, 4),
            "barcode_value": self.barcode_value,
            "barcode_image": self.barcode_image,
            "preview_image": self.preview_image,
            "stamped_pdf": self.stamped_pdf,
            "barcode_placement": self.barcode_placement,
            "cabinet_name": self.cabinet_name,
            "cabinet_inventory_number": self.cabinet_inventory_number,
            "cabinet_barcode_value": self.cabinet_barcode_value,
            "manual_hold_separate": self.manual_hold_separate,
            "review_flags": " | ".join(self.review_flags),
            "review_flag_count": len(self.review_flags),
            "part_record_count": len(self.part_records),
        }


@dataclass
class CabinetResult:
    cabinet_name: str
    cabinet_inventory_number: str
    cabinet_barcode_value: str
    cabinet_barcode_image: str
    cabinet_card_pdf: str
    group_reference: str
    grouping_key: str
    grouping_basis: str
    storage_location: str
    order_reference: str
    digital_key_status: str
    digital_key_route: str
    related_documents: list[str]
    related_document_numbers: list[str]
    related_serial_numbers: list[str]
    documents_count: int
    serial_count: int

    def to_row(self) -> dict[str, object]:
        return {
            "cabinet_name": self.cabinet_name,
            "cabinet_inventory_number": self.cabinet_inventory_number,
            "cabinet_barcode_value": self.cabinet_barcode_value,
            "cabinet_barcode_image": self.cabinet_barcode_image,
            "cabinet_card_pdf": self.cabinet_card_pdf,
            "group_reference": self.group_reference,
            "grouping_key": self.grouping_key,
            "grouping_basis": self.grouping_basis,
            "storage_location": self.storage_location,
            "order_reference": self.order_reference,
            "digital_key_status": self.digital_key_status,
            "digital_key_route": self.digital_key_route,
            "related_documents": " | ".join(self.related_documents),
            "related_document_numbers": " | ".join(self.related_document_numbers),
            "related_serial_numbers": ", ".join(self.related_serial_numbers),
            "documents_count": self.documents_count,
            "serial_count": self.serial_count,
        }
