"""Public read-only schema for backup status."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class BackupStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    started_at: datetime
    finished_at: datetime | None
    status: Literal["running", "success", "failed"]
    size_bytes: int | None
    drive_file_id: str | None
    error: str | None
