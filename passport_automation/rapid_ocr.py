from __future__ import annotations

from pathlib import Path

import cv2
from rapidocr_onnxruntime import RapidOCR

from passport_automation.models import OCRLine


class RapidOCREngine:
    name = "rapidocr"

    def __init__(self) -> None:
        self.engine = RapidOCR()

    def recognize(self, image_path: Path) -> list[OCRLine]:
        image = cv2.imread(str(image_path))
        if image is None:
            result, _elapsed = self.engine(str(image_path))
            image_height = 1.0
            image_width = 1.0
        else:
            grayscale = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            processed = cv2.threshold(grayscale, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
            image_height, image_width = processed.shape[:2]
            result, _elapsed = self.engine(processed)
        if not result:
            return []

        lines: list[OCRLine] = []
        for item in result:
            if len(item) < 3:
                continue
            box, text, confidence = item[0], item[1], item[2]
            cleaned_text = str(text).strip()
            if not cleaned_text:
                continue

            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            lines.append(
                OCRLine(
                    text=cleaned_text,
                    confidence=float(confidence),
                    x=min(xs) / image_width,
                    y=min(ys) / image_height,
                    width=(max(xs) - min(xs)) / image_width,
                    height=(max(ys) - min(ys)) / image_height,
                )
            )
        return lines
