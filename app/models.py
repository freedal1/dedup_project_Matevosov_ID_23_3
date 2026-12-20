from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class UserRole(str, Enum):
    ADMIN = "admin"
    ANALYST = "analyst"
    EMPLOYEE = "employee"


class GroupType(str, Enum):
    EXACT = "exact"
    SIMILAR = "similar"


class OperationMode(str, Enum):
    REPORT_ONLY = "report_only"
    DRY_RUN = "dry_run"
    LINK_REPLACE = "link_replace"
    ROLLBACK = "rollback"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default=UserRole.EMPLOYEE.value, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    projects: Mapped[List["Project"]] = relationship(back_populates="owner")
    operations: Mapped[List["DedupOperation"]] = relationship(back_populates="executor")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    storage_dir: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    owner: Mapped[Optional["User"]] = relationship(back_populates="projects")
    files: Mapped[List["FileRecord"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    groups: Mapped[List["DuplicateGroup"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    operations: Mapped[List["DedupOperation"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class FileBlob(Base):
    __tablename__ = "file_blobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sha256_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    ref_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    files: Mapped[List["FileRecord"]] = relationship(back_populates="blob")


class DuplicateGroup(Base):
    __tablename__ = "duplicate_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    group_type: Mapped[str] = mapped_column(String(16), nullable=False)  # exact | similar
    similarity_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    reclaimable_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="detected", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="groups")
    files: Mapped[List["FileRecord"]] = relationship(back_populates="duplicate_group")


class FileRecord(Base):
    __tablename__ = "files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    blob_id: Mapped[Optional[int]] = mapped_column(ForeignKey("file_blobs.id"), nullable=True, index=True)
    duplicate_group_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("duplicate_groups.id"), nullable=True, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    logical_path: Mapped[str] = mapped_column(String(512), nullable=False)
    extension: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_tag: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    is_latest_version: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_deduplicated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="files")
    blob: Mapped[Optional["FileBlob"]] = relationship(back_populates="files")
    duplicate_group: Mapped[Optional["DuplicateGroup"]] = relationship(back_populates="files")


class DedupOperation(Base):
    __tablename__ = "dedup_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    executed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)  # report_only | link_replace
    processed_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicates_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    saved_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="completed", nullable=False)
    snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="operations")
    executor: Mapped[Optional["User"]] = relationship(back_populates="operations")
