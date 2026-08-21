from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from reportlab.pdfgen import canvas

from passport_automation.pipeline import discover_pdfs, run_pipeline, slugify


class PipelineSmokeTest(unittest.TestCase):
    def test_slugify_is_filesystem_safe(self) -> None:
        self.assertEqual(slugify("Passport № 12 / pump"), "Passport_12_pump")

    def test_pipeline_generates_core_artifacts_from_text_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "input"
            output_dir = root / "output"
            input_dir.mkdir()
            source = input_dir / "synthetic_passport.pdf"

            pdf = canvas.Canvas(str(source))
            lines = [
                "SYNTHETIC EQUIPMENT PASSPORT DEMO-2026-001",
                "Product name: centrifugal pump DEMO-PUMP 50-32-125",
                "Manufacturer: Demo Engineering Laboratory",
                "Serial number: DP-260815-001",
                "Issue date: 15.08.2026",
                "Working pressure: 1.6 MPa",
                "Operating temperature: minus 20 to plus 90 C",
                "Body material: carbon steel grade 20",
                "Standard: ISO 5199 industrial centrifugal pumps",
                "This document is synthetic and contains no production data.",
            ]
            y = 790
            for line in lines:
                pdf.drawString(48, y, line)
                y -= 28
            pdf.save()

            self.assertEqual(discover_pdfs(input_dir, skip_regex=""), [source])
            summary = run_pipeline(input_dir, output_dir, ocr_backend="auto")

            self.assertEqual(summary["documents_processed"], 1)
            for name in ("documents.csv", "documents.xlsx", "results.json", "review_report.html"):
                self.assertTrue((output_dir / name).exists(), name)
            self.assertTrue(any((output_dir / "Паспорта_со_штрихкодом").glob("*.pdf")))


if __name__ == "__main__":
    unittest.main()
