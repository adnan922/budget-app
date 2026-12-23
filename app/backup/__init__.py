"""Public read-only interface for the backup module."""

from .schemas import BackupStatus
from .service import get_last_backup_status

__all__ = ["BackupStatus", "get_last_backup_status"]
