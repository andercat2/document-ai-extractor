from __future__ import annotations

import os
import platform
import sys
from typing import Protocol

from passport_automation.models import OCRLine
from passport_automation.paddle_ocr import PaddleOCREngine
from passport_automation.rapid_ocr import RapidOCREngine
from passport_automation.swift_ocr import VisionOCR
from passport_automation.windows_ocr import WindowsOCREngine


class OCREngine(Protocol):
    name: str

    def recognize(self, image_path) -> list[OCRLine]:
        ...


def create_ocr_engine(preferred_backend: str = "auto") -> OCREngine:
    normalized = preferred_backend.strip().lower()
    if normalized not in {"auto", "vision", "rapidocr", "windowsocr", "paddleocr"}:
        raise ValueError(f"Unsupported OCR backend: {preferred_backend}")

    if normalized == "vision":
        return VisionOCR()
    if normalized == "rapidocr":
        return RapidOCREngine()
    if normalized == "windowsocr":
        return WindowsOCREngine()
    if normalized == "paddleocr":
        return PaddleOCREngine()

    env_backend = os.getenv("PASSPORT_OCR_BACKEND", "").strip().lower()
    if env_backend in {"vision", "rapidocr", "windowsocr", "paddleocr"}:
        return create_ocr_engine(env_backend)

    if platform.system() == "Darwin":
        try:
            engine = VisionOCR()
            engine.ensure_binary()
            return engine
        except Exception as exc:
            print(f"[OCR] Vision unavailable, fallback to RapidOCR: {exc}", file=sys.stderr)
            return RapidOCREngine()
    if platform.system() == "Windows":
        try:
            engine = PaddleOCREngine()
            engine.ensure_available()
            return engine
        except Exception as exc:
            print(f"[OCR] PaddleOCR unavailable, fallback to Windows OCR: {exc}", file=sys.stderr)
            pass
        try:
            engine = WindowsOCREngine()
            engine.ensure_available()
            return engine
        except Exception as exc:
            print(f"[OCR] Windows OCR unavailable, fallback to RapidOCR: {exc}", file=sys.stderr)
            return RapidOCREngine()
    return RapidOCREngine()
