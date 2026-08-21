"""Rebuild the synthetic demo and capture privacy-safe GUI screenshots."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from desktop_app import PassportAutomationWindow
from examples.generate_demo_document import generate_demo_pdf
from passport_automation.pipeline import run_pipeline


DEMO_INPUT = ROOT / "examples" / "generated"
DEMO_OUTPUT = ROOT / "demo_output"
SCREENSHOT_DIR = ROOT / "docs" / "images"


def main() -> None:
    generate_demo_pdf(DEMO_INPUT / "demo_passport.pdf")
    summary = run_pipeline(DEMO_INPUT, DEMO_OUTPUT, ocr_backend="auto")

    app = QApplication(sys.argv)
    window = PassportAutomationWindow()
    window.input_dir_edit.setText("examples/generated")
    window.output_dir_edit.setText("demo_output")
    window.resize(1520, 940)
    window.show()

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    captured = False

    def capture() -> None:
        nonlocal captured
        if captured:
            return
        captured = True
        app.processEvents()
        window.grab().save(str(SCREENSHOT_DIR / "gui-demo.png"), "PNG")
        window.close()
        app.quit()

    window.report_view.loadFinished.connect(lambda ok: QTimer.singleShot(1800, capture) if ok else None)
    window.on_processing_finished(summary)
    window.tabs.setCurrentIndex(1)
    QTimer.singleShot(9000, capture)
    app.exec()


if __name__ == "__main__":
    main()
