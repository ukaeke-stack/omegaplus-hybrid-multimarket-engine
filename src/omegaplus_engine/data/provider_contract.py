"""Provider timestamp semantics used by evidence ingestion."""
from __future__ import annotations

from enum import Enum


class TimestampSemantics(str, Enum):
    UTC_TIMESTAMP = "utc_timestamp"
    DATE_ONLY = "date_only"
    UNIX_EPOCH_SECONDS = "unix_epoch_seconds"
