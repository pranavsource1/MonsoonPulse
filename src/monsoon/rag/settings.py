"""Settings for local embedding and retrieval."""

from pathlib import Path

import yaml
from pydantic import Field

from monsoon.config import ConfigModel


class RAGSettings(ConfigModel):
    root: Path
    index: Path
    cache: Path
    model_id: str
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    max_chunk_chars: int = Field(ge=100, le=1600)
    top_k: int = Field(ge=1, le=25)
    min_similarity: float = Field(ge=0, le=1)
    min_keyword_similarity: float = Field(default=0.16, gt=0, le=1)
    max_recommendations: int = Field(ge=1, le=5)


def load_rag_settings(path: Path) -> RAGSettings:
    return RAGSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
