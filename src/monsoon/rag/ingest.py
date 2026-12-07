"""Chunk registered source documents with stable identifiers and source metadata."""

import hashlib
import json
import re
import textwrap
from pathlib import Path

import yaml

from monsoon.rag.contracts import Chunk, Citation, Source, SourceList

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
PAGE = re.compile(r"^<!--\s*page\s*:\s*([1-9]\d*)\s*-->$", re.IGNORECASE)


def load_chunks(root: Path, max_chars: int) -> list[Chunk]:
    registry = yaml.safe_load((root / "sources.yaml").read_text(encoding="utf-8"))
    sources = SourceList.model_validate(registry).sources
    identifiers = {source.doc_id for source in sources}
    if len(identifiers) != len(sources):
        raise ValueError("Knowledge-base source IDs must be unique")
    chunks: dict[str, Chunk] = {}
    base = root.resolve()
    for source in sources:
        path = (root / source.file).resolve()
        if not path.is_relative_to(base) or path.suffix.lower() not in {".md", ".txt"}:
            raise ValueError(f"Invalid knowledge-base file for {source.doc_id}")
        if source.status == "template":
            continue
        if any(part.upper().startswith("TEMPLATE_") for part in path.relative_to(base).parts):
            raise ValueError("Template files cannot be registered as verified guidance")
        for chunk in chunk_document(source, path.read_text(encoding="utf-8-sig"), max_chars):
            chunks[chunk.citation.chunk_id] = chunk
    return [chunks[key] for key in sorted(chunks)]


def chunk_document(source: Source, content: str, max_chars: int) -> list[Chunk]:
    url = source.url
    if source.status != "verified" or url is None:
        return []
    results = []
    headings: dict[int, str] = {}
    page: int | None = None
    pending: list[str] = []
    approved = {name.casefold().strip() for name in source.guidance_sections}

    def emit() -> None:
        if not pending:
            return
        body = " ".join(" ".join(pending).split())
        pending.clear()
        ordered = [headings[level] for level in sorted(headings)]
        section = " > ".join(ordered) or "Document"
        leaf = ordered[-1] if ordered else section
        is_guidance = (leaf.casefold() in approved or section.casefold() in approved) and len(
            body
        ) <= max_chars
        for text in textwrap.wrap(body, width=max_chars, break_long_words=True):
            key = json.dumps([source.doc_id, section, page, text], ensure_ascii=False)
            digest = hashlib.sha256(key.encode()).hexdigest()[:20]
            results.append(
                Chunk(
                    citation=Citation(
                        chunk_id=f"{source.doc_id}:{digest}",
                        doc_id=source.doc_id,
                        title=source.title,
                        publisher=source.publisher,
                        url=url,
                        section=section,
                        page=page,
                    ),
                    text=text,
                    personas=source.personas,
                    regions=source.regions,
                    topics=source.topics,
                    guidance=is_guidance,
                )
            )

    for line in content.splitlines():
        stripped = line.strip()
        if match := PAGE.fullmatch(stripped):
            emit()
            page = int(match[1])
        elif match := HEADING.fullmatch(stripped):
            emit()
            level = len(match[1])
            headings = {rank: name for rank, name in headings.items() if rank < level}
            headings[level] = match[2]
        elif not stripped:
            emit()
        else:
            pending.append(stripped)
    emit()
    return results


def corpus_id(chunks: list[Chunk]) -> str:
    values = [chunk.model_dump(mode="json") for chunk in chunks]
    encoded = json.dumps(values, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()
