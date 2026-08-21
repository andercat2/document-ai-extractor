"""Generate a synthetic equipment passport for a privacy-safe demo."""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


FONT_CANDIDATES = (
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("C:/Windows/Fonts/arial.ttf"),
)


def _font_name() -> str:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            pdfmetrics.registerFont(TTFont("DemoSans", str(candidate)))
            return "DemoSans"
    return "Helvetica"


def generate_demo_pdf(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    font = _font_name()
    pdf = canvas.Canvas(str(output_path), pagesize=A4)
    width, height = A4

    pdf.setFillColor(colors.HexColor("#0877c9"))
    pdf.rect(0, height - 96, width, 96, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont(font, 11)
    pdf.drawString(42, height - 42, "SYNTHETIC DEMO DOCUMENT / НЕ ЯВЛЯЕТСЯ РЕАЛЬНЫМ ПАСПОРТОМ")
    pdf.setFont(font, 24)
    pdf.drawString(42, height - 74, "ПАСПОРТ ИЗДЕЛИЯ")

    lines = [
        ("Наименование изделия", "Насос центробежный ДЕМО 50-32-125"),
        ("Изготовитель", "ООО Демо Инжиниринг"),
        ("Номер паспорта", "ДЕМО.2026-001 ПС"),
        ("Дата изготовления", "15.08.2026"),
        ("Заводской номер", "ДП260815001"),
        ("Рабочее давление", "1,6 МПа"),
        ("Температура среды", "от -20 до +90 °C"),
        ("Материал корпуса", "Сталь 20"),
        ("Нормативный документ", "ГОСТ 31839-2012"),
        ("Комплектность", "Насос, паспорт, комплект крепежа"),
    ]

    y = height - 132
    pdf.setFillColor(colors.HexColor("#173b62"))
    for label, value in lines:
        pdf.setFont(font, 10)
        pdf.setFillColor(colors.HexColor("#607a94"))
        pdf.drawString(48, y, label.upper())
        pdf.setFont(font, 12)
        pdf.setFillColor(colors.HexColor("#173b62"))
        pdf.drawString(218, y, value)
        pdf.setStrokeColor(colors.HexColor("#d9e8f8"))
        pdf.line(46, y - 9, width - 46, y - 9)
        y -= 44

    pdf.setFillColor(colors.HexColor("#eef7ff"))
    pdf.roundRect(44, 64, width - 88, 92, 10, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor("#173b62"))
    pdf.setFont(font, 10)
    pdf.drawString(60, 130, "Примечание")
    pdf.setFont(font, 11)
    pdf.drawString(60, 108, "Документ создан автоматически только для демонстрации и тестирования.")
    pdf.drawString(60, 88, "Все названия, номера и характеристики вымышлены.")
    pdf.save()
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("examples/generated/demo_passport.pdf"))
    args = parser.parse_args()
    print(generate_demo_pdf(args.output.resolve()))


if __name__ == "__main__":
    main()
