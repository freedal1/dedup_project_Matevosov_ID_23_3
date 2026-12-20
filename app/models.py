from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, BigInteger, Float, Boolean, DateTime, ForeignKey, Text, JSON
)
from sqlalchemy.orm import relationship
from app.core.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    full_name = Column(String(128), nullable=False)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(32), nullable=False, default="employee")  # admin | employee | analyst
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    projects = relationship("Project", back_populates="owner")
    operations = relationship("DedupOperation", back_populates="executor")


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False)
    storage_dir = Column(String(512), nullable=False)
    description = Column(Text, nullable=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    owner = relationship("User", back_populates="projects")
    files = relationship("FileRecord", back_populates="project", cascade="all, delete-orphan")
    groups = relationship("DuplicateGroup", back_populates="project", cascade="all, delete-orphan")
    operations = relationship("DedupOperation", back_populates="project", cascade="all, delete-orphan")


class FileBlob(Base):
    __tablename__ = "file_blobs"

    id = Column(Integer, primary_key=True, index=True)
    sha256_hash = Column(String(64), unique=True, nullable=False, index=True)
    size_bytes = Column(BigInteger, nullable=False)
    blob_path = Column(String(512), nullable=False)
    ref_count = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    files = relationship("FileRecord", back_populates="blob")


class FileRecord(Base):
    __tablename__ = "files"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    blob_id = Column(Integer, ForeignKey("file_blobs.id"), nullable=True, index=True)
    duplicate_group_id = Column(Integer, ForeignKey("duplicate_groups.id"), nullable=True)

    filename = Column(String(255), nullable=False)
    logical_path = Column(String(512), nullable=False)
    physical_path = Column(String(512), nullable=False)
    extension = Column(String(32), nullable=False, default="")
    size_bytes = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False, index=True)
    version_tag = Column(String(32), nullable=False, default="v1.0")
    is_latest_version = Column(Boolean, nullable=False, default=True)
    is_deduplicated = Column(Boolean, nullable=False, default=False)
    uploaded_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    project = relationship("Project", back_populates="files")
    blob = relationship("FileBlob", back_populates="files")
    duplicate_group = relationship("DuplicateGroup", back_populates="files")


class DuplicateGroup(Base):
    __tablename__ = "duplicate_groups"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    group_type = Column(String(16), nullable=False)  # exact | similar
    group_signature = Column(String(128), nullable=False, index=True)
    similarity_score = Column(Float, nullable=False, default=1.0)
    file_count = Column(Integer, nullable=False, default=0)
    reclaimable_bytes = Column(BigInteger, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="detected")  # detected | deduplicated | ignored
    latest_file_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    project = relationship("Project", back_populates="groups")
    files = relationship("FileRecord", back_populates="duplicate_group")


class DedupOperation(Base):
    __tablename__ = "dedup_operations"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    executed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    mode = Column(String(24), nullable=False)  # report_only | link_replace
    similarity_threshold = Column(Float, nullable=False, default=0.75)
    processed_files = Column(Integer, nullable=False, default=0)
    duplicate_files_found = Column(Integer, nullable=False, default=0)
    saved_bytes = Column(BigInteger, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="completed")  # completed | rolled_back
    rollback_snapshot = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    rolled_back_at = Column(DateTime(timezone=True), nullable=True)

    project = relationship("Project", back_populates="operations")
    executor = relationship("User", back_populates="operations")
