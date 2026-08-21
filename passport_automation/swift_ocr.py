from __future__ import annotations

import json
import subprocess
from pathlib import Path

from passport_automation.models import OCRLine


class VisionOCR:
    name = "vision"

    def __init__(self) -> None:
        package_dir = Path(__file__).resolve().parent
        self.script_path = package_dir / "vision_ocr.swift"
        self.binary_dir = package_dir / ".bin"
        self.binary_path = self.binary_dir / "vision_ocr"

    def ensure_binary(self) -> None:
        self.binary_dir.mkdir(parents=True, exist_ok=True)

        if self.binary_path.exists() and self.binary_path.stat().st_mtime >= self.script_path.stat().st_mtime:
            return

        subprocess.run(
            ["swiftc", str(self.script_path), "-o", str(self.binary_path)],
            check=True,
            capture_output=True,
            text=True,
        )

    def recognize(self, image_path: Path) -> list[OCRLine]:
        self.ensure_binary()
        result = subprocess.run(
            [str(self.binary_path), str(image_path)],
            check=True,
            capture_output=True,
            text=True,
        )

        payload = json.loads(result.stdout)
        return [
            OCRLine(
                text=item["text"].strip(),
                confidence=float(item["confidence"]),
                x=float(item["x"]),
                y=float(item["y"]),
                width=float(item["width"]),
                height=float(item["height"]),
            )
            for item in payload
            if item["text"].strip()
        ]
