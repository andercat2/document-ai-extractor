from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

from PIL import Image

from passport_automation.models import OCRLine
from passport_automation.rapid_ocr import RapidOCREngine


def _bundle_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return Path(__file__).resolve().parent.parent


def _configure_paddle_model_dirs() -> None:
    bundle_root = _bundle_root()
    packaged_paddleocr = bundle_root / ".paddleocr"
    packaged_paddlex = bundle_root / ".paddlex"

    if packaged_paddleocr.exists():
        os.environ.setdefault("PADDLEOCR_BASE_DIR", str(packaged_paddleocr))
    if packaged_paddlex.exists():
        os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(packaged_paddlex))
        os.environ.setdefault("PADDLE_PDX_HOME", str(packaged_paddlex))

    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "BOS")

    if sys.platform == "win32":
        # Paddle on Windows can fail inside oneDNN/PIR static inference on some CPU setups.
        os.environ.setdefault("FLAGS_enable_pir_api", "0")
        os.environ.setdefault("FLAGS_use_mkldnn", "0")


def _to_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    try:
        return list(value)
    except TypeError:
        return [value]


def _extract_prediction_dict(prediction: Any) -> dict[str, Any]:
    if prediction is None:
        return {}
    if isinstance(prediction, dict):
        return prediction.get("res", prediction)
    if hasattr(prediction, "res"):
        return getattr(prediction, "res")
    if hasattr(prediction, "json"):
        raw_json = getattr(prediction, "json")
        if callable(raw_json):
            raw_json = raw_json()
        if isinstance(raw_json, str):
            try:
                parsed = json.loads(raw_json)
                return parsed.get("res", parsed) if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}
    return {}


def _extract_points(poly: Any) -> tuple[list[float], list[float]]:
    points = _to_list(poly)
    xs: list[float] = []
    ys: list[float] = []
    for point in points:
        pair = _to_list(point)
        if len(pair) < 2:
            continue
        try:
            xs.append(float(pair[0]))
            ys.append(float(pair[1]))
        except (TypeError, ValueError):
            continue
    return xs, ys


class PaddleOCREngine:
    name = "paddleocr"
    _shared_engine: Any | None = None

    def __init__(self) -> None:
        _configure_paddle_model_dirs()
        self._fallback_engine: RapidOCREngine | None = None
        self._runtime_failed = False

    @classmethod
    def ensure_available(cls) -> None:
        _configure_paddle_model_dirs()
        try:
            import paddleocr  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("PaddleOCR is not installed.") from exc
        cls._get_engine()

    @classmethod
    def _get_engine(cls) -> Any:
        if cls._shared_engine is not None:
            return cls._shared_engine

        _configure_paddle_model_dirs()
        from paddleocr import PaddleOCR

        kwargs: dict[str, Any] = {
            "lang": "ru",
            "device": "cpu",
        }
        if sys.platform == "win32":
            kwargs["enable_mkldnn"] = False

        try:
            cls._shared_engine = PaddleOCR(**kwargs)
        except TypeError:
            kwargs.pop("enable_mkldnn", None)
            cls._shared_engine = PaddleOCR(**kwargs)
        return cls._shared_engine

    def _fallback(self, image_path: Path, reason: Exception | None = None) -> list[OCRLine]:
        if reason is not None:
            print(
                f"[paddleocr] Runtime failed, switching to RapidOCR fallback: {reason}",
                file=sys.stderr,
            )
        if self._fallback_engine is None:
            self._fallback_engine = RapidOCREngine()
        return self._fallback_engine.recognize(image_path)

    def recognize(self, image_path: Path) -> list[OCRLine]:
        if self._runtime_failed:
            return self._fallback(image_path)

        engine = self._get_engine()
        lines: list[OCRLine] = []
        try:
            with Image.open(image_path) as image:
                image_width, image_height = image.size
        except Exception:
            image_width, image_height = 1, 1

        try:
            if hasattr(engine, "predict"):
                prediction = engine.predict(str(image_path))
                normalized_predictions = _to_list(prediction)

                for item in normalized_predictions:
                    payload = _extract_prediction_dict(item)
                    texts = [str(text).strip() for text in _to_list(payload.get("rec_texts"))]
                    scores = _to_list(payload.get("rec_scores"))
                    polys = _to_list(payload.get("rec_polys") or payload.get("dt_polys"))
                    input_shape = _to_list(payload.get("input_img_shape", [1, 1]))
                    page_height = float(payload.get("image_height") or (input_shape[0] if len(input_shape) > 0 else 1) or 1)
                    page_width = float(payload.get("image_width") or (input_shape[1] if len(input_shape) > 1 else 1) or 1)

                    for index, text in enumerate(texts):
                        if not text:
                            continue
                        poly = polys[index] if index < len(polys) else []
                        xs, ys = _extract_points(poly)
                        if not xs or not ys:
                            continue
                        score = scores[index] if index < len(scores) else 1.0
                        try:
                            confidence = float(score)
                        except (TypeError, ValueError):
                            confidence = 1.0
                        lines.append(
                            OCRLine(
                                text=text,
                                confidence=confidence,
                                x=min(xs) / max(page_width, 1.0),
                                y=min(ys) / max(page_height, 1.0),
                                width=(max(xs) - min(xs)) / max(page_width, 1.0),
                                height=(max(ys) - min(ys)) / max(page_height, 1.0),
                            )
                        )
                return lines

            if hasattr(engine, "ocr"):
                prediction = engine.ocr(str(image_path), cls=True)
                for page in _to_list(prediction):
                    for item in _to_list(page):
                        if not isinstance(item, (list, tuple)) or len(item) < 2:
                            continue
                        box = item[0]
                        text_info = item[1]
                        text_pair = _to_list(text_info)
                        text = str(text_pair[0]).strip() if text_pair else ""
                        if not text:
                            continue
                        confidence = 1.0
                        if len(text_pair) > 1:
                            try:
                                confidence = float(text_pair[1])
                            except (TypeError, ValueError):
                                confidence = 1.0
                        xs, ys = _extract_points(box)
                        if not xs or not ys:
                            continue
                        lines.append(
                            OCRLine(
                                text=text,
                                confidence=confidence,
                                x=min(xs) / max(image_width, 1.0),
                                y=min(ys) / max(image_height, 1.0),
                                width=(max(xs) - min(xs)) / max(image_width, 1.0),
                                height=(max(ys) - min(ys)) / max(image_height, 1.0),
                            )
                        )
            return lines
        except Exception as exc:
            self._runtime_failed = True
            return self._fallback(image_path, reason=exc)
        return lines


def prewarm_paddle_models() -> None:
    PaddleOCREngine.ensure_available()
