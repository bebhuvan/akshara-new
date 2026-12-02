"""Declarative TOML configuration loaders for Collections and Books."""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_text
from akshara.core.paths import RepoPaths
from akshara.core.reader_profiles import profile_settings


def _section_comments(toml_path: Path) -> dict[str, list[str]]:
    if not toml_path.is_file():
        return {}
    by_sec: dict[str, list[str]] = {}
    cur = ""
    for raw_line in toml_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            cur = stripped[1:-1].strip()
        elif stripped.startswith("#"):
            by_sec.setdefault(cur, []).append(raw_line)
    return by_sec


@dataclass(slots=True)
class CollectionConfig:
    slug: str
    title: str
    subtitle: str = ""
    language_focus: list[str] = field(default_factory=lambda: ["en"])
    source_prep: dict[str, Any] = field(default_factory=dict)
    extraction: dict[str, Any] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)
    publishing: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, slug: str, paths: RepoPaths | None = None) -> CollectionConfig:
        repo = paths or RepoPaths.from_root()
        toml_path = repo.collection_path(slug)
        if not toml_path.is_file():
            raise FileNotFoundError(f"Collection config not found: {toml_path}")
        raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        return cls(
            slug=str(raw.get("slug") or slug),
            title=str(raw.get("title") or slug),
            subtitle=str(raw.get("subtitle") or ""),
            language_focus=list(raw.get("language_focus") or ["en"]),
            source_prep=dict(raw.get("source_prep") or {}),
            extraction=dict(raw.get("extraction") or {}),
            validation=dict(raw.get("validation") or {}),
            publishing=dict(raw.get("publishing") or {}),
        )


@dataclass(slots=True)
class BookConfig:
    book_id: str
    title: str
    authors: list[str]
    publication_year: int | None = None
    collection: str = "general-heritage"
    language: str = "en"
    subtitle: str = ""
    imprint: str = ""
    cover_archetype: str = ""
    archive_id: str = ""
    backup_archive_ids: list[str] = field(default_factory=list)
    source_pdf: str = ""
    source_pdf_sha256: str = ""
    declared_scripts: list[str] = field(default_factory=list)
    active_run_id: str = ""
    period_covered: str = ""
    regions: list[str] = field(default_factory=list)
    subjects: list[str] = field(default_factory=list)
    extraction_overrides: dict[str, Any] = field(default_factory=dict)
    # Sections printed only as part of the physical volume (publishers' catalogues, series
    # advertisements), by section slug; the reading forms move them to the end (D60).
    original_volume_sections: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, book_id: str, paths: RepoPaths | None = None) -> BookConfig:
        repo = paths or RepoPaths.from_root()
        toml_path = repo.book_dir(book_id) / "book.toml"
        if not toml_path.is_file():
            raise FileNotFoundError(f"Book config not found: {toml_path}")
        raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        meta = raw.get("book") or raw
        source = raw.get("source") or {}
        taxonomy = raw.get("taxonomy") or {}
        return cls(
            book_id=str(meta.get("book_id") or book_id),
            title=str(meta.get("title") or book_id),
            subtitle=str(meta.get("subtitle") or ""),
            authors=list(meta.get("authors") or []),
            publication_year=int(meta["publication_year"]) if meta.get("publication_year") else None,
            imprint=str(meta.get("imprint") or ""),
            cover_archetype=str(meta.get("cover_archetype") or ""),
            collection=str(meta.get("collection") or "general-heritage"),
            language=str(meta.get("language") or "en"),
            declared_scripts=list(meta.get("declared_scripts") or []),
            active_run_id=str(meta.get("active_run_id") or ""),
            archive_id=str(source.get("archive_id") or ""),
            backup_archive_ids=[
                str(x).strip()
                for x in (source.get("backup_archive_ids") or meta.get("backup_archive_ids") or [])
                if str(x).strip()
            ],
            source_pdf=str(source.get("source_pdf") or ""),
            source_pdf_sha256=str(source.get("source_pdf_sha256") or ""),
            period_covered=str(taxonomy.get("period_covered") or ""),
            regions=list(taxonomy.get("regions") or []),
            subjects=list(taxonomy.get("subjects") or []),
            extraction_overrides=dict(raw.get("extraction") or {}),
            original_volume_sections=[str(x) for x in ((raw.get("reading") or {}).get("original_volume") or [])],
        )

    def resolved_extraction_settings(self, paths: RepoPaths | None = None) -> dict[str, Any]:
        """Collection defaults, then the declared `reader_profile`, then the book's explicit settings."""
        coll = CollectionConfig.load(self.collection, paths=paths)
        merged = {**coll.source_prep, **coll.extraction}
        profile = self.extraction_overrides.get("reader_profile") or merged.get("reader_profile")
        if profile:
            merged.update(profile_settings(str(profile)))
            merged["reader_profile"] = str(profile)
        merged.update(self.extraction_overrides)
        return merged

    def resolve_run_id(self, explicit_run_id: str | None = None) -> str:
        chosen = (explicit_run_id or self.active_run_id or "").strip()
        if not chosen:
            raise ValueError(
                f"No `--run-id` provided and `active_run_id` is not set in books/{self.book_id}/book.toml."
            )
        return chosen

    def resolve_source_pdf_path(
        self,
        explicit_pdf: str | Path | None = None,
        paths: RepoPaths | None = None,
    ) -> Path | None:
        repo = paths or RepoPaths.from_root()
        raw = Path(explicit_pdf) if explicit_pdf else (Path(self.source_pdf) if self.source_pdf else None)
        if raw is not None:
            if raw.is_file():
                return raw
            cand = repo.root / raw
            if cand.is_file():
                return cand
        if not explicit_pdf:
            candidates = [
                repo.sources_dir / f"{self.book_id}.originals.pdf",
                repo.sources_dir / f"{self.book_id}.pdf",
            ]
            if self.archive_id:
                candidates.extend(
                    [
                        repo.sources_dir / f"{self.archive_id}.originals.pdf",
                        repo.sources_dir / self.archive_id / f"{self.archive_id}.originals.pdf",
                    ]
                )
            for fallback in candidates:
                if fallback.is_file():
                    return fallback
        return raw

    def save(self, paths: RepoPaths | None = None) -> Path:
        repo = paths or RepoPaths.from_root()
        target = repo.book_dir(self.book_id) / "book.toml"
        comments = _section_comments(target)
        lines = [
            *comments.get("", []),
            "[book]",
            *comments.get("book", []),
            f"book_id = {json.dumps(self.book_id)}",
            f"title = {json.dumps(self.title)}",
            f"subtitle = {json.dumps(self.subtitle)}",
            f"authors = {json.dumps(self.authors)}",
            *([f"publication_year = {self.publication_year}"] if self.publication_year else []),
            f"imprint = {json.dumps(self.imprint)}",
            *([f"cover_archetype = {json.dumps(self.cover_archetype)}"] if self.cover_archetype else []),
            f"collection = {json.dumps(self.collection)}",
            f"language = {json.dumps(self.language)}",
            f"declared_scripts = {json.dumps(self.declared_scripts)}",
            *([f"active_run_id = {json.dumps(self.active_run_id)}"] if self.active_run_id else []),
            "",
            "[source]",
            *comments.get("source", []),
            f"archive_id = {json.dumps(self.archive_id)}",
            *([f"backup_archive_ids = {json.dumps(self.backup_archive_ids)}"] if self.backup_archive_ids else []),
            f"source_pdf = {json.dumps(self.source_pdf)}",
            f"source_pdf_sha256 = {json.dumps(self.source_pdf_sha256)}",
            "",
            "[taxonomy]",
            *comments.get("taxonomy", []),
            f"period_covered = {json.dumps(self.period_covered)}",
            f"regions = {json.dumps(self.regions)}",
            f"subjects = {json.dumps(self.subjects)}",
        ]
        if self.extraction_overrides or comments.get("extraction"):
            lines.extend(["", "[extraction]", *comments.get("extraction", [])])
            for key, val in self.extraction_overrides.items():
                lines.append(f"{key} = {json.dumps(val)}")
        if self.original_volume_sections:
            lines.extend(["", "[reading]", *comments.get("reading", [])])
            lines.append(f"original_volume = {json.dumps(self.original_volume_sections)}")
        return atomic_write_text(target, "\n".join(lines) + "\n")
