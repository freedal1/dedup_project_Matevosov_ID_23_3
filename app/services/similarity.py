from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from typing import Optional, Tuple

VERSION_PATTERNS = [
    r"[\s._-]*v\d+(?:\.\d+)?",
    r"[\s._-]*rev\d+",
    r"[\s._-]*ред\d+",
    r"[\s._-]*(?:копия|copy|draft|черновик|правки|финал|final|итог|архив|согласование)",
]

_VERSION_RE = re.compile("|".join(VERSION_PATTERNS), re.IGNORECASE)
_TAG_EXTRACT_RE = re.compile(r"(?:v\d+(?:\.\d+)?|rev\d+|ред\d+)", re.IGNORECASE)


def extract_version_tag(filename: str) -> str:
    """Извлекает метку версии из имени файла (например, v2, rev3, v1.0)."""
    stem, _ = os.path.splitext(filename)
    match = _TAG_EXTRACT_RE.search(stem)
    if match:
        return match.group(0).lower()
    return "v1.0"


def version_rank(version_tag: str) -> Tuple[int, int]:
    """Числовой ранг версии для сортировки редакций внутри группы similar."""
    cleaned = version_tag.lower().lstrip("vrevред")
    parts = cleaned.split(".")
    try:
        major = int(parts[0]) if parts and parts[0].isdigit() else 0
        minor = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        return (major, minor)
    except ValueError:
        return (0, 0)


def normalize_filename(filename: str) -> str:
    """Нормализует имя документа перед оценкой текстового сходства."""
    stem, _ = os.path.splitext(filename)
    lowered = stem.lower().replace("ё", "е")
    stripped = _VERSION_RE.sub(" ", lowered)
    compact = re.sub(r"[\s._-]+", " ", stripped).strip()
    return compact or lowered.strip()


def compute_similarity(name_a: str, name_b: str) -> float:
    """Возвращает коэффициент сходства нормализованных имён в диапазоне [0.0, 1.0]."""
    norm_a = normalize_filename(name_a)
    norm_b = normalize_filename(name_b)
    if not norm_a or not norm_b:
        return 0.0
    return round(SequenceMatcher(None, norm_a, norm_b).ratio(), 4)


def is_similar_version(name_a: str, name_b: str, threshold: float = 0.75) -> bool:
    """Проверяет, попадают ли два файла в одну группу версий при заданном пороге."""
    return compute_similarity(name_a, name_b) >= threshold
