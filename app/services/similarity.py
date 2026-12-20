from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional, Tuple

VERSION_PATTERNS = [
    r"[\s._-]*v\d+(?:\.\d+)?",
    r"[\s._-]*rev\d+",
    r"[\s._-]*ред\d+",
    r"[\s._-]*(?:копия|copy|draft|черновик|правки|финал|final|итог|архив|согласование)",
]

_VERSION_RE = re.compile("|".join(VERSION_PATTERNS), re.IGNORECASE)
_TAG_EXTRACT_RE = re.compile(r"(?:v\d+(?:\.\d+)?|rev\d+|ред\d+)", re.IGNORECASE)
TEXT_EXTENSIONS = {".txt", ".csv", ".md", ".json", ".xml", ".yaml", ".yml", ".log"}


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


def compute_name_similarity(name_a: str, name_b: str) -> float:
    """Сходство нормализованных имён файлов в диапазоне [0.0, 1.0]."""
    norm_a = normalize_filename(name_a)
    norm_b = normalize_filename(name_b)
    if not norm_a or not norm_b:
        return 0.0
    return round(SequenceMatcher(None, norm_a, norm_b).ratio(), 4)


def compute_size_similarity(size_a: int, size_b: int) -> float:
    """Сходство размеров двух файлов: 1.0 при равенстве, плавно убывает при разнице."""
    if size_a <= 0 and size_b <= 0:
        return 1.0
    max_size = max(size_a, size_b)
    if max_size == 0:
        return 0.0
    return round(1.0 - abs(size_a - size_b) / max_size, 4)


def compute_content_similarity(
    path_a: Optional[Path],
    path_b: Optional[Path],
    extension: str = "",
    max_bytes: int = 128_000,
) -> Optional[float]:
    """Оценивает сходство содержимого текстовых файлов с помощью difflib.SequenceMatcher."""
    if not path_a or not path_b:
        return None
    if extension and extension.lower() not in TEXT_EXTENSIONS:
        return None
    if not path_a.exists() or not path_b.exists():
        return None
    try:
        text_a = path_a.read_bytes()[:max_bytes].decode("utf-8", errors="ignore")
        text_b = path_b.read_bytes()[:max_bytes].decode("utf-8", errors="ignore")
    except OSError:
        return None
    if not text_a and not text_b:
        return 1.0
    if not text_a or not text_b:
        return 0.0
    return round(SequenceMatcher(None, text_a, text_b).ratio(), 4)


def compute_similarity(
    name_a: str,
    name_b: str,
    size_a: Optional[int] = None,
    size_b: Optional[int] = None,
    path_a: Optional[Path] = None,
    path_b: Optional[Path] = None,
    extension: str = "",
) -> float:
    """Интегральная оценка сходства по имени, размеру и (при наличии) содержимому."""
    name_score = compute_name_similarity(name_a, name_b)
    if size_a is None or size_b is None:
        return name_score

    size_score = compute_size_similarity(size_a, size_b)
    content_score = compute_content_similarity(path_a, path_b, extension=extension)

    if content_score is not None:
        combined = 0.50 * content_score + 0.35 * name_score + 0.15 * size_score
    else:
        combined = 0.75 * name_score + 0.25 * size_score
    return round(combined, 4)


def is_similar_version(
    name_a: str,
    name_b: str,
    threshold: float = 0.75,
    size_a: Optional[int] = None,
    size_b: Optional[int] = None,
    path_a: Optional[Path] = None,
    path_b: Optional[Path] = None,
    extension: str = "",
) -> bool:
    """Проверяет, попадают ли два файла в одну группу версий при заданном пороге."""
    score = compute_similarity(
        name_a, name_b, size_a=size_a, size_b=size_b, path_a=path_a, path_b=path_b, extension=extension
    )
    return score >= threshold
