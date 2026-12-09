"""Offline MiniLM embeddings and a persisted FAISS cosine index."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import TYPE_CHECKING, Protocol

import faiss
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from monsoon.data.aggregation import name_key
from monsoon.rag.contracts import Chunk, Persona, RetrievedChunk
from monsoon.rag.ingest import corpus_id, load_chunks
from monsoon.rag.settings import RAGSettings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


class RetrievalError(RuntimeError):
    """An embedding model or compatible index is unavailable."""


class Encoder(Protocol):
    @property
    def identity(self) -> str: ...

    def encode(self, texts: list[str]) -> np.ndarray: ...


class LocalEncoder:
    def __init__(self, settings: RAGSettings, *, download: bool = False) -> None:
        self.settings = settings
        self.download = download
        self._model: SentenceTransformer | None = None
        self._lock = Lock()

    @property
    def identity(self) -> str:
        return f"{self.settings.model_id}@{self.settings.model_revision}"

    def encode(self, texts: list[str]) -> np.ndarray:
        with self._lock:
            try:
                return self._encode(texts)
            except (ImportError, OSError, RuntimeError, ValueError) as exc:
                raise RetrievalError(
                    "Local embeddings unavailable. Run python -m monsoon kb download-model."
                ) from exc

    def _encode(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                self.settings.model_id,
                revision=self.settings.model_revision,
                cache_folder=str(self.settings.cache),
                local_files_only=not self.download,
                trust_remote_code=False,
                model_kwargs={"use_safetensors": True},
                device="cpu",
            )
        return np.asarray(self._model.encode(texts, show_progress_bar=False), dtype=np.float32)


def _normalize(values: np.ndarray, count: int) -> np.ndarray:
    if values.ndim != 2 or values.shape[0] != count:
        raise RetrievalError("Embedding count or shape is invalid")
    norms = np.linalg.norm(values, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or (norms <= 0).any():
        raise RetrievalError("Embedding vectors must be finite and nonzero")
    return np.ascontiguousarray(values / norms, dtype=np.float32)


def _region_parts(text: str) -> list[str]:
    return [name_key(part).replace(" ", "-") for part in re.split(r"\s*/\s*", text)]


def _applies(chunk: Chunk, persona: Persona, region: str) -> bool:
    if persona not in chunk.personas:
        return False
    parts = _region_parts(region)
    scopes = {"india", "/".join(parts), parts[0]}
    return any("/".join(_region_parts(value)) in scopes for value in chunk.regions)


class VectorStore:
    def __init__(self, chunks: list[Chunk], vectors: np.ndarray | None, encoder: Encoder) -> None:
        self.chunks = chunks
        self.encoder = encoder
        self.index = None
        if chunks and vectors is not None:
            normalized = _normalize(vectors, len(chunks))
            index = faiss.IndexFlatIP(normalized.shape[1])
            index.add(normalized)
            self.index = index

    @property
    def has_sources(self) -> bool:
        return bool(self.chunks)

    def search(
        self, query: str, persona: Persona, region: str, *, top_k: int, minimum: float
    ) -> list[RetrievedChunk]:
        if self.index is None:
            if self.chunks:
                raise RetrievalError("The semantic index is unavailable.")
            return []
        applicable = {i for i, chunk in enumerate(self.chunks) if _applies(chunk, persona, region)}
        if not applicable:
            return []
        query_vector = _normalize(self.encoder.encode([query]), 1)
        if query_vector.shape[1] != self.index.d:
            raise RetrievalError("Query vectors are incompatible with the saved FAISS index")
        scores, indices = self.index.search(query_vector, len(self.chunks))
        matches = [
            RetrievedChunk(chunk=self.chunks[index], similarity=float(min(1.0, score)))
            for score, index in zip(scores[0], indices[0], strict=True)
            if index in applicable and score >= minimum
        ]
        matches.sort(key=lambda item: (-item.similarity, item.chunk.citation.chunk_id))
        return matches[:top_k]

    def keyword_search(
        self, query: str, persona: Persona, region: str, *, top_k: int, minimum: float
    ) -> list[RetrievedChunk]:
        eligible = [chunk for chunk in self.chunks if _applies(chunk, persona, region)]
        if not eligible:
            return []
        texts = [" ".join([c.citation.section, *c.topics, c.text]) for c in eligible]
        vectorizer = TfidfVectorizer(stop_words="english", sublinear_tf=True)
        try:
            matrix = vectorizer.fit_transform(texts)
        except ValueError:  # No indexable words.
            return []
        scores = (matrix @ vectorizer.transform([query]).T).toarray().ravel()
        matches = [
            RetrievedChunk(chunk=chunk, similarity=min(1.0, float(score)))
            for chunk, score in zip(eligible, scores, strict=True)
            if score > 0 and score >= minimum
        ]
        return sorted(matches, key=lambda item: (-item.similarity, item.chunk.citation.chunk_id))[
            :top_k
        ]


def build_index(settings: RAGSettings, encoder: Encoder) -> int:
    chunks = load_chunks(settings.root, settings.max_chunk_chars)
    if chunks:
        texts = [
            " ".join([chunk.citation.title, chunk.citation.section, *chunk.topics, chunk.text])
            for chunk in chunks
        ]
        vectors = _normalize(encoder.encode(texts), len(chunks))
    else:
        vectors = np.empty((0, 0), dtype=np.float32)
    settings.index.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=settings.index.parent, prefix=".kb-") as temp:
        staged = Path(temp) / "vectors.npz"
        np.savez_compressed(
            staged,
            vectors=vectors,
            corpus=corpus_id(chunks),
            model=encoder.identity,
        )
        staged.replace(settings.index)
    return len(chunks)


def load_index(settings: RAGSettings, encoder: Encoder) -> VectorStore:
    chunks = load_chunks(settings.root, settings.max_chunk_chars)
    if not chunks:
        return VectorStore([], np.empty((0, 0), dtype=np.float32), encoder)
    try:
        with np.load(settings.index, allow_pickle=False) as persisted:
            if persisted["corpus"].item() != corpus_id(chunks):
                raise RetrievalError("Sources changed. Rebuild the knowledge base.")
            if persisted["model"].item() != encoder.identity:
                raise RetrievalError("Embedding settings changed. Rebuild the knowledge base.")
            vectors = persisted["vectors"]
    except (OSError, KeyError, ValueError) as exc:
        raise RetrievalError(
            "Knowledge-base index unavailable. Run python -m monsoon kb build."
        ) from exc
    return VectorStore(chunks, vectors, encoder)


def open_guidance_store(settings: RAGSettings, encoder: Encoder) -> VectorStore:
    try:
        return load_index(settings, encoder)
    except RetrievalError:
        # Re-read the reviewed register. A stale vector file must never supply old passages.
        return VectorStore(load_chunks(settings.root, settings.max_chunk_chars), None, encoder)
