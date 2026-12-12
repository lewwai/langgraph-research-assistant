"""Search and read the research assistant's local source collection."""

import json
import re
from pathlib import Path


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "sources" / "catalog.json"


def _load_catalog(catalog_path: Path) -> list[dict]:
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def search_sources(query: str, *, catalog_path: Path = DEFAULT_CATALOG_PATH) -> list[str]:
    """Return up to three source IDs ranked by title and keyword overlap."""
    query_words = set(re.findall(r"\w+", query.casefold()))
    matches = []

    for source in _load_catalog(catalog_path):
        searchable_text = " ".join([source["title"], *source["keywords"]])
        source_words = set(re.findall(r"\w+", searchable_text.casefold()))
        score = len(query_words & source_words)
        if score:
            matches.append((source["id"], score))

    # The stable sort preserves catalog order when two sources have the same score.
    matches.sort(key=lambda match: match[1], reverse=True)
    return [source_id for source_id, _ in matches[:3]]


def fetch_document(
    source_id: str, *, catalog_path: Path = DEFAULT_CATALOG_PATH
) -> dict[str, str]:
    """Return a local document's text and citation metadata.

    An unknown ID raises KeyError. A missing local file raises FileNotFoundError
    so the graph can report that source and continue with other documents.
    """
    for source in _load_catalog(catalog_path):
        if source["id"] == source_id:
            document_path = catalog_path.parent / source["path"]
            return {
                "id": source_id,
                "title": source["title"],
                "url": source["url"],
                "text": document_path.read_text(encoding="utf-8"),
            }

    raise KeyError(f"Unknown source ID: {source_id}")
