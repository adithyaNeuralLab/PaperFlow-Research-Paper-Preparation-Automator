"""Extensible plugin architecture for PaperFlow."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable
import importlib

from .models import PaperRecord


@runtime_checkable
class PDFParserPlugin(Protocol):
    """Plugin interface for custom PDF text/metadata parsers."""

    name: str

    def parse(self, path: Path) -> dict[str, Any]:
        """Return {'text': str, 'info': dict, 'page_count': int}."""
        ...


@runtime_checkable
class MetadataProviderPlugin(Protocol):
    """Plugin interface for enriching PaperRecord metadata."""

    name: str

    def enrich(self, record: PaperRecord) -> PaperRecord:
        """Return an enriched PaperRecord."""
        ...


@runtime_checkable
class CitationFormatterPlugin(Protocol):
    """Plugin interface for custom citation formatters."""

    name: str

    def format(self, record: PaperRecord) -> str:
        """Format a single PaperRecord."""
        ...


@runtime_checkable
class AIModelPlugin(Protocol):
    """Plugin interface for LLM/AI summarization, Q&A, and drafting backends."""

    name: str

    def generate(self, prompt: str, context: str = "") -> str:
        """Generate text from prompt and optional context."""
        ...


@runtime_checkable
class AcademicDatabasePlugin(Protocol):
    """Plugin interface for external academic search providers."""

    name: str

    def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        """Search database and return normalized PaperRecords."""
        ...


@runtime_checkable
class PlagiarismCheckerPlugin(Protocol):
    """Plugin interface for external plagiarism/originality verification services."""

    name: str

    def check_text(self, text: str) -> dict[str, Any]:
        """Return similarity report dict {'score': float, 'matches': list}."""
        ...


@runtime_checkable
class OCRPlugin(Protocol):
    """Plugin interface for OCR engines on scanned PDFs."""

    name: str

    def extract_text(self, pdf_path: Path) -> str:
        """Run OCR on pdf_path and return recognized text."""
        ...


VALID_KINDS = (
    "pdf_parser",
    "metadata_provider",
    "citation_formatter",
    "ai_model",
    "academic_database",
    "plagiarism_checker",
    "ocr",
)


@dataclass
class PluginRegistry:
    """Central registry for PaperFlow plugins across all extension points."""

    _plugins: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {k: {} for k in VALID_KINDS}
    )

    def register(self, kind: str, name: str, plugin: Any) -> None:
        """Register a plugin instance or callable under a given kind and name."""
        if kind not in VALID_KINDS:
            raise ValueError(f"Unknown plugin kind '{kind}'. Valid kinds: {', '.join(VALID_KINDS)}")
        self._plugins[kind][name.lower()] = plugin

    def unregister(self, kind: str, name: str) -> bool:
        """Remove a registered plugin if present."""
        if kind not in VALID_KINDS:
            return False
        return self._plugins[kind].pop(name.lower(), None) is not None

    def get(self, kind: str, name: str) -> Any | None:
        """Look up a registered plugin by kind and name."""
        if kind not in VALID_KINDS:
            return None
        return self._plugins[kind].get(name.lower())

    def list_plugins(self, kind: str | None = None) -> dict[str, list[str]]:
        """List registered plugin names grouped by kind."""
        if kind is not None:
            if kind not in VALID_KINDS:
                raise ValueError(f"Unknown plugin kind '{kind}'")
            return {kind: sorted(self._plugins[kind].keys())}
        return {k: sorted(v.keys()) for k, v in self._plugins.items()}

    def load_module_plugin(self, dotted_path: str, kind: str, name: str) -> Any:
        """Dynamically import 'pkg.mod:ClassOrFactory' and register it."""
        if ":" in dotted_path:
            mod_name, attr_name = dotted_path.split(":", 1)
        else:
            mod_name, attr_name = dotted_path.rsplit(".", 1)
        module = importlib.import_module(mod_name)
        target = getattr(module, attr_name)
        instance = target() if isinstance(target, type) else target
        self.register(kind, name, instance)
        return instance


# Global default plugin registry
default_registry = PluginRegistry()


def register_plugin(kind: str, name: str, plugin: Any) -> None:
    """Convenience helper to register a plugin in the global PaperFlow registry."""
    default_registry.register(kind, name, plugin)


def register_citation_formatter(name: str, formatter: Callable[[PaperRecord], str]) -> None:
    """Register a callable or CitationFormatterPlugin in the global registry."""
    default_registry.register("citation_formatter", name, formatter)
