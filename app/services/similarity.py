import re
import hashlib
import difflib
from pathlib import Path
from typing import Tuple

try:
    from datasketch import MinHash as _ExternalMinHash
    _HAS_DATASKETCH = True
except ImportError:
    _HAS_DATASKETCH = False


class _FallbackMinHash:
    """Lightweight MinHash fallback using SHA-256 permutations when datasketch is not installed."""

    def __init__(self, num_perm: int = 128):
        self.num_perm = num_perm
        self.minhashes = [(1 << 64) - 1] * num_perm

    def update(self, data: bytes) -> None:
        digest = hashlib.sha256(data).digest()
        base_val = int.from_bytes(digest[:8], "big")
        for i in range(self.num_perm):
            h = (base_val ^ (i * 0x9E3779B97F4A7C15)) & ((1 << 64) - 1)
            if h < self.minhashes[i]:
                self.minhashes[i] = h

    def jaccard(self, other: "_FallbackMinHash") -> float:
        matches = sum(1 for a, b in zip(self.minhashes, other.minhashes) if a == b)
        return matches / float(self.num_perm)


def _create_minhash(num_perm: int = 128):
    if _HAS_DATASKETCH:
        return _ExternalMinHash(num_perm=num_perm)
    return _FallbackMinHash(num_perm=num_perm)


VERSION_PATTERN = re.compile(
    r"(?:[ _.-](?:v|ver|rev|версия|ред|изм)?[ _.-]?(\d+(?:\.\d+)*)|\((\d+)\))$",
    re.IGNORECASE,
)


def extract_base_name_and_version(filename: str) -> Tuple[str, str, int]:
    """Extracts normalized document stem, version tag, and numeric rank."""
    p = Path(filename)
    stem = p.stem
    ext = p.suffix.lower()
    m = VERSION_PATTERN.search(stem)
    if m:
        ver_str = m.group(1) or m.group(2) or "1"
        base = VERSION_PATTERN.sub("", stem).strip(" _-.")
        parts = [int(x) for x in ver_str.split(".") if x.isdigit()]
        rank = sum(val * (100 ** (len(parts) - i - 1)) for i, val in enumerate(parts))
        return f"{base}{ext}".lower(), f"v{ver_str}", rank
    return filename.lower(), "v1.0", 1


def compute_name_similarity(name_a: str, name_b: str) -> float:
    base_a, _, _ = extract_base_name_and_version(name_a)
    base_b, _, _ = extract_base_name_and_version(name_b)
    return difflib.SequenceMatcher(None, base_a, base_b).ratio()


def _tokenize_text(text: str) -> list[str]:
    tokens = re.findall(r"[\wа-яА-ЯёЁ]{2,}", text.lower())
    if len(tokens) < 3:
        return [text[i:i + 3] for i in range(max(1, len(text) - 2))]
    return [" ".join(tokens[i:i + 2]) for i in range(len(tokens) - 1)]


def compute_minhash_jaccard(text_a: str, text_b: str, num_perm: int = 128) -> float:
    shingles_a = _tokenize_text(text_a)
    shingles_b = _tokenize_text(text_b)
    if not shingles_a or not shingles_b:
        return 0.0
    m1 = _create_minhash(num_perm=num_perm)
    m2 = _create_minhash(num_perm=num_perm)
    for s in shingles_a:
        m1.update(s.encode("utf-8"))
    for s in shingles_b:
        m2.update(s.encode("utf-8"))
    return float(m1.jaccard(m2))


def compute_content_similarity(bytes_a: bytes, bytes_b: bytes, ext_a: str, ext_b: str) -> float:
    if bytes_a == bytes_b:
        return 1.0
    text_exts = {".txt", ".md", ".csv", ".json", ".xml", ".dxf", ".svg", ".py", ".sql", ".html", ".log", ".ini"}
    if ext_a.lower() in text_exts and ext_b.lower() in text_exts:
        try:
            str_a = bytes_a.decode("utf-8", errors="ignore")
            str_b = bytes_b.decode("utf-8", errors="ignore")
            seq_ratio = difflib.SequenceMatcher(None, str_a[:12000], str_b[:12000]).ratio()
            mh_ratio = compute_minhash_jaccard(str_a, str_b)
            return round(0.6 * seq_ratio + 0.4 * mh_ratio, 4)
        except Exception:
            pass
    sample_a = bytes_a[:8192]
    sample_b = bytes_b[:8192]
    return round(difflib.SequenceMatcher(None, sample_a, sample_b).ratio(), 4)


def compute_combined_similarity(
    name_a: str, bytes_a: bytes,
    name_b: str, bytes_b: bytes,
) -> float:
    ext_a = Path(name_a).suffix
    ext_b = Path(name_b).suffix
    if ext_a.lower() != ext_b.lower():
        return 0.0
    size_a, size_b = len(bytes_a), len(bytes_b)
    if max(size_a, size_b) == 0:
        return 1.0
    size_ratio = min(size_a, size_b) / max(size_a, size_b)
    if size_ratio < 0.25:
        return 0.0
    name_sim = compute_name_similarity(name_a, name_b)
    content_sim = compute_content_similarity(bytes_a, bytes_b, ext_a, ext_b)
    score = 0.25 * name_sim + 0.15 * size_ratio + 0.60 * content_sim
    return round(score, 4)
