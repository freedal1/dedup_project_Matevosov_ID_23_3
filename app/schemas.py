from datetime import datetime
from typing import Optional, List, Literal
from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    full_name: str = Field(..., min_length=2, max_length=128)
    password: str = Field(..., min_length=4, max_length=128)
    role: Literal["admin", "employee", "analyst"] = "employee"


class UserOut(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool

    class Config:
        from_attributes = True


class ProjectCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=3, max_length=200)
    description: Optional[str] = None


class ProjectOut(BaseModel):
    id: int
    code: str
    name: str
    storage_dir: str
    description: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class DedupRunRequest(BaseModel):
    project_id: int
    mode: Literal["report_only", "link_replace"] = "report_only"
    similarity_threshold: float = Field(0.75, ge=0.3, le=1.0)
    include_similar: bool = True
    confirmed: bool = False


class DedupSummary(BaseModel):
    project_id: int
    total_files: int
    unique_blobs: int
    exact_groups_count: int
    similar_groups_count: int
    total_logical_bytes: int
    physical_bytes: int
    reclaimable_bytes: int
    saved_bytes: int
    savings_percent: float
