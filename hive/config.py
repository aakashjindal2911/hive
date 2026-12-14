"""Runtime configuration, read once from the environment (a .env file is supported)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# Tried in order. Free models come and go on OpenRouter, so the list ends with
# "openrouter/free", which always routes to whichever free model is available.
DEFAULT_MODELS = (
    "meta/muse-ember-1.1:free,"
    "nvidia/nemotron-3.5-lightning:free,"
    "nvidia/nemotron-3.5-super-vl:free,"
    "openrouter/free"
)
PLACEHOLDER_KEYS = {"", "your-api-key-here"}


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    models: tuple[str, ...]
    db_path: Path
    demo: bool = False

    @property
    def free_models_only(self) -> bool:
        return all(m.endswith(":free") or m == "openrouter/free" for m in self.models)


def load(demo: bool = False, db_path: str | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    models = tuple(m.strip() for m in os.getenv("HIVE_MODELS", DEFAULT_MODELS).split(",") if m.strip())
    default_db = ROOT / ("hive-demo.db" if demo else "hive.db")
    return Config(
        api_key="" if key in PLACEHOLDER_KEYS else key,
        base_url=os.getenv("HIVE_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        models=models,
        db_path=Path(db_path or os.getenv("HIVE_DB") or default_db),
        demo=demo,
    )
