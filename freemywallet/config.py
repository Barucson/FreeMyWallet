"""Paths and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static"
LOCALES_DIR = PROJECT_ROOT / "locales"

HOST = "127.0.0.1"  # never listen on other interfaces: this is personal financial data
DEFAULT_PORT = 8000
BACKUPS_TO_KEEP = 10


@dataclass(frozen=True)
class DataPaths:
    root: Path

    @property
    def database(self) -> Path:
        return self.root / "freemywallet.db"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    def ensure(self) -> None:
        for folder in (self.root, self.backups, self.reports):
            folder.mkdir(parents=True, exist_ok=True)


def default_data_paths() -> DataPaths:
    # FREEMYWALLET_DATA_DIR lets tests (or power users) keep data elsewhere.
    return DataPaths(Path(os.environ.get("FREEMYWALLET_DATA_DIR", PROJECT_ROOT / "data")))
