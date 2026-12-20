from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 65536


def compute_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_sha256_stream(stream: BinaryIO, chunk_size: int = CHUNK_SIZE) -> str:
    hasher = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        hasher.update(chunk)
    return hasher.hexdigest()


def compute_sha256_file(file_path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    with file_path.open("rb") as f:
        return compute_sha256_stream(f, chunk_size=chunk_size)


def blob_relative_path(sha256_hash: str) -> str:
    prefix = sha256_hash[:2]
    return f"blobs/{prefix}/{sha256_hash}"


def blob_absolute_path(blobs_dir: Path, sha256_hash: str) -> Path:
    prefix = sha256_hash[:2]
    return blobs_dir / prefix / sha256_hash
