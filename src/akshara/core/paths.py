"""Five-plane repository path resolution."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


def repo_root(override: str | Path | None = None) -> Path:
    if override is not None:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True, slots=True)
class RepoPaths:
    root: Path

    @classmethod
    def from_root(cls, root: str | Path | None = None) -> RepoPaths:
        return cls(repo_root(root))

    @property
    def sources_dir(self) -> Path:
        return self.root / "sources"

    @property
    def books_dir(self) -> Path:
        return self.root / "books"

    @property
    def collections_dir(self) -> Path:
        return self.root / "collections"

    @property
    def workspace_dir(self) -> Path:
        return self.root / "workspace"

    @property
    def runs_dir(self) -> Path:
        return self.workspace_dir / "runs"

    @property
    def experiments_dir(self) -> Path:
        return self.workspace_dir / "experiments"

    @property
    def builds_dir(self) -> Path:
        return self.workspace_dir / "builds"

    @property
    def previews_dir(self) -> Path:
        return self.builds_dir / "previews"

    @property
    def library_dir(self) -> Path:
        return self.root / "library"

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def schemas_dir(self) -> Path:
        return self.root / "schemas"

    @property
    def prompts_dir(self) -> Path:
        return self.root / "prompts"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def benchmarks_dir(self) -> Path:
        return self.root / "benchmarks"

    def book_dir(self, book_id: str) -> Path:
        return self.books_dir / book_id

    def collection_path(self, slug: str) -> Path:
        return self.collections_dir / f"{slug}.toml"

    def run_dir(self, book_id: str, run_id: str, *, kind: str = "canonical") -> Path:
        if kind == "experiment":
            return self.experiments_dir / book_id / run_id
        if kind == "canonical":
            return self.runs_dir / book_id / run_id
        raise ValueError(f"Unknown run kind {kind!r}; expected 'canonical' or 'experiment'")

    def find_run_dir(self, book_id: str, run_id: str) -> Path:
        canonical = self.runs_dir / book_id / run_id
        if canonical.exists():
            return canonical
        experiment = self.experiments_dir / book_id / run_id
        if experiment.exists():
            return experiment
        return canonical

    def resolve_run_dir_with_kind(self, book_id: str, run_id: str) -> tuple[Path, str]:
        canonical = self.runs_dir / book_id / run_id
        if canonical.exists():
            return canonical, "canonical"
        experiment = self.experiments_dir / book_id / run_id
        if experiment.exists():
            return experiment, "experiment"
        return canonical, "canonical"

    def preview_edition_dir(self, book_id: str, run_id: str) -> Path:
        return self.previews_dir / book_id / run_id

    def edition_dir(self, collection: str, book_id: str) -> Path:
        return self.library_dir / collection / book_id
