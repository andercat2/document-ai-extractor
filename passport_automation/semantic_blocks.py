from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Any


DEFAULT_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_ENV = "PASSPORT_TRANSFORMER_MODEL"
ENABLE_ENV = "PASSPORT_USE_TRANSFORMER_BLOCKS"
SCORE_ENV = "PASSPORT_TRANSFORMER_BLOCK_SCORE"
MARGIN_ENV = "PASSPORT_TRANSFORMER_BLOCK_MARGIN"


LABEL_PROTOTYPES: dict[str, tuple[str, ...]] = {
    "technical_data": (
        "технические характеристики изделия: напряжение, ток, частота, мощность, масса",
        "габаритные размеры, сечение проводников, степень защиты, климатическое исполнение",
        "номинальное напряжение, номинальный ток, число контактов, рабочая температура",
        "основные технические данные оборудования и параметры эксплуатации",
    ),
    "rules": (
        "правила монтажа, эксплуатации, подключения и технического обслуживания оборудования",
        "требования безопасности, запреты, проверка, осмотр, ремонт и утилизация",
        "условия транспортирования, хранения, установки и работы изделия",
        "порядок подключения устройства и меры безопасности при снятом напряжении",
    ),
    "resources": (
        "срок службы, ресурс изделия, гарантийный срок эксплуатации",
        "комплектность, комплект поставки, состав поставки и упаковка",
        "назначенный срок службы, гарантия производителя, ресурс оборудования",
        "поставка изделия, комплектующие, состав комплекта и гарантийные обязательства",
    ),
}


@dataclass(frozen=True)
class SemanticBlocks:
    technical_data: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)

    @property
    def enabled(self) -> bool:
        return bool(self.technical_data or self.rules or self.resources)


class TransformerBlockClassifier:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer
        import numpy as np

        self.np = np
        self.model = SentenceTransformer(model_name)
        self.prototype_embeddings = {
            label: self._normalize(self.model.encode(samples, convert_to_numpy=True, show_progress_bar=False))
            for label, samples in LABEL_PROTOTYPES.items()
        }

    def _normalize(self, embeddings: Any) -> Any:
        norms = self.np.linalg.norm(embeddings, axis=1, keepdims=True)
        return embeddings / self.np.maximum(norms, 1e-12)

    def classify(
        self,
        lines: list[str],
        *,
        score_threshold: float,
        margin_threshold: float,
        limit_per_label: int = 10,
    ) -> SemanticBlocks:
        candidates = [_clean_candidate(line) for line in lines]
        candidates = [line for line in candidates if _looks_useful_for_semantics(line)]
        if not candidates:
            return SemanticBlocks()

        line_embeddings = self._normalize(
            self.model.encode(candidates, convert_to_numpy=True, show_progress_bar=False)
        )
        buckets: dict[str, list[str]] = {label: [] for label in LABEL_PROTOTYPES}
        seen_by_label: dict[str, set[str]] = {label: set() for label in LABEL_PROTOTYPES}

        for candidate, embedding in zip(candidates, line_embeddings):
            scored_labels = []
            for label, prototypes in self.prototype_embeddings.items():
                score = float(self.np.max(prototypes @ embedding))
                scored_labels.append((score, label))

            scored_labels.sort(reverse=True)
            best_score, best_label = scored_labels[0]
            second_score = scored_labels[1][0] if len(scored_labels) > 1 else 0.0
            if best_score < score_threshold or best_score - second_score < margin_threshold:
                continue

            if candidate in seen_by_label[best_label] or len(buckets[best_label]) >= limit_per_label:
                continue

            seen_by_label[best_label].add(candidate)
            buckets[best_label].append(candidate)

        return SemanticBlocks(
            technical_data=buckets["technical_data"],
            rules=buckets["rules"],
            resources=buckets["resources"],
        )


_CLASSIFIER: TransformerBlockClassifier | None = None
_CLASSIFIER_UNAVAILABLE = False


def classify_semantic_blocks(lines: list[str]) -> SemanticBlocks:
    classifier = _get_classifier()
    if classifier is None:
        return SemanticBlocks()

    return classifier.classify(
        lines,
        score_threshold=_float_env(SCORE_ENV, 0.42),
        margin_threshold=_float_env(MARGIN_ENV, 0.025),
    )


def _get_classifier() -> TransformerBlockClassifier | None:
    global _CLASSIFIER, _CLASSIFIER_UNAVAILABLE
    if _CLASSIFIER is not None:
        return _CLASSIFIER
    if _CLASSIFIER_UNAVAILABLE or not _is_enabled():
        return None

    model_name = os.getenv(MODEL_ENV, DEFAULT_MODEL_NAME).strip() or DEFAULT_MODEL_NAME
    try:
        _CLASSIFIER = TransformerBlockClassifier(model_name)
        return _CLASSIFIER
    except Exception as exc:
        _CLASSIFIER_UNAVAILABLE = True
        if _is_explicitly_enabled():
            print(f"[semantic-blocks] Transformer classifier unavailable: {exc}", file=sys.stderr)
        return None


def _is_enabled() -> bool:
    value = os.getenv(ENABLE_ENV, "0").strip().lower()
    return value not in {"0", "false", "no", "off", "disabled"}


def _is_explicitly_enabled() -> bool:
    value = os.getenv(ENABLE_ENV, "0").strip().lower()
    return value in {"1", "true", "yes", "on", "enabled"}


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _clean_candidate(line: str) -> str:
    return " ".join(line.replace("|", " ").split()).strip(" ,.;:-")


def _looks_useful_for_semantics(line: str) -> bool:
    if len(line) < 16 or len(line) > 180:
        return False
    lower = line.lower()
    if lower.isdigit():
        return False
    if lower.startswith(("рисунок", "таблица", "паспорт", "лист ", "страница ")):
        return False
    return any(ch.isalpha() for ch in line)
