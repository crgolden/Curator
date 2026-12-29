from __future__ import annotations

from pathlib import Path
from typing import Final

REPOSITORY: Final = Path(__file__).resolve().parents[3]
APP_SHIM: Final = REPOSITORY / "app.py"
REENCRYPT_TOKENS: Final = REPOSITORY / "db" / "reencrypt_tokens.py"
RUN_MIGRATIONS_SCRIPT: Final = REPOSITORY / "db" / "run_migrations.py"
REMATCH_APOSTROPHES_MIGRATION: Final = REPOSITORY / "db" / "migrations" / "0050_rematch_typographic_apostrophe_keys.sql"
