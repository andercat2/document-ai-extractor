from __future__ import annotations

import json
import os
import platform
import subprocess
from pathlib import Path

from PIL import Image

from passport_automation.models import OCRLine
from passport_automation.rapid_ocr import RapidOCREngine


class WindowsOCREngine:
    name = "windowsocr"

    def __init__(self) -> None:
        package_dir = Path(__file__).resolve().parent
        self.script_path = package_dir / "windows_ocr.ps1"
        self._fallback_engine: RapidOCREngine | None = None

    def ensure_available(self) -> None:
        if platform.system() != "Windows":
            raise RuntimeError("Windows OCR backend is only available on Windows.")
        if not self.script_path.exists():
            raise FileNotFoundError(f"Windows OCR script not found: {self.script_path}")
        self._powershell_executable()

    def _powershell_executable(self) -> str:
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        return str(candidate if candidate.exists() else "powershell.exe")

    def _fallback(self, image_path: Path) -> list[OCRLine]:
        if self._fallback_engine is None:
            self._fallback_engine = RapidOCREngine()
        return self._fallback_engine.recognize(image_path)

    def recognize(self, image_path: Path) -> list[OCRLine]:
        if platform.system() != "Windows":
            return self._fallback(image_path)

        try:
            with Image.open(image_path) as image:
                image_width, image_height = image.size
        except Exception:
            image_width = 1
            image_height = 1

        try:
            result = subprocess.run(
                [
                    self._powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(self.script_path),
                    "-ImagePath",
                    str(image_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except Exception:
            return self._fallback(image_path)

        stdout = (result.stdout or "").strip()
        if not stdout:
            return self._fallback(image_path)

        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError:
            return self._fallback(image_path)

        lines: list[OCRLine] = []
        for item in payload:
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            x = float(item.get("x", 0.0))
            y = float(item.get("y", 0.0))
            width = float(item.get("width", 0.0))
            height = float(item.get("height", 0.0))
            lines.append(
                OCRLine(
                    text=text,
                    confidence=float(item.get("confidence", 1.0)),
                    x=x / max(image_width, 1.0),
                    y=y / max(image_height, 1.0),
                    width=width / max(image_width, 1.0),
                    height=height / max(image_height, 1.0),
                )
            )
        return lines
