from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 65536


def compute_sha256_bytes(data: bytes) -> str:
    """Вычисляет SHA-256 хеш для произвольного массива байтов."""
    return hashlib.sha256(data).hexdigest()


def compute_sha256_stream(stream: BinaryIO, chunk_size: int = CHUNK_SIZE) -> str:
    """Потоково вычисляет SHA-256 хеш из файлового объекта."""
    hasher = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        hasher.update(chunk)
    return hasher.hexdigest()


def compute_sha256_file(file_path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Вычисляет SHA-256 хеш файла на диске."""
    with file_path.open("rb") as f:
        return compute_sha256_stream(f, chunk_size=chunk_size)


def blob_relative_path(sha256_hash: str) -> str:
    """Возвращает относительный путь шардированного блока в CAS (blobs/xx/<hash>)."""
    prefix = sha256_hash[:2]
    return f"blobs/{prefix}/{sha256_hash}"


def blob_absolute_path(blobs_dir: Path, sha256_hash: str) -> Path:
    """Возвращает полный путь до файла блока в CAS-хранилище."""
    prefix = sha256_hash[:2]
    return blobs_dir / prefix / sha256_hash
