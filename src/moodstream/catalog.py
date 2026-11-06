"""Validated metadata and configurable taxonomy loaded from JSON."""

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    parent_id: str | None


@dataclass(frozen=True)
class Video:
    id: str
    source: str
    title: str
    category_ids: tuple[str, ...]
    topics: tuple[str, ...]


@dataclass(frozen=True)
class Catalog:
    categories: tuple[Category, ...]
    videos: tuple[Video, ...]

    def descendants(self, category_id: str) -> frozenset[str]:
        """Include the selected node and every nested category."""
        if category_id not in {category.id for category in self.categories}:
            raise ValueError(f"Unknown category: {category_id}")
        found = {category_id}
        while True:
            children = {c.id for c in self.categories if c.parent_id in found}
            if children <= found:
                return frozenset(found)
            found.update(children)


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value.strip()


def _strings(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a nonempty list")
    return tuple(dict.fromkeys(_text(item, field) for item in value))


def load_catalog(path: str | Path) -> Catalog:
    """Reject duplicate IDs, missing parents, cycles and invalid assignments."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Catalog must be an object")
    for field in ("categories", "videos"):
        if not isinstance(data.get(field), list):
            raise ValueError(f"{field} must be a list")
        if any(not isinstance(row, dict) for row in data[field]):
            raise ValueError(f"Every {field} entry must be an object")
    categories = tuple(
        Category(
            _text(row.get("id"), "category.id"),
            _text(row.get("name"), "category.name"),
            None if row.get("parent_id") is None else _text(row["parent_id"], "parent_id"),
        )
        for row in data["categories"]
    )
    parents = {c.id: c.parent_id for c in categories}
    if len(parents) != len(categories):
        raise ValueError("Duplicate category ID")
    for category in categories:
        seen: set[str] = set()
        current: str | None = category.id
        while current is not None:
            if current not in parents:
                raise ValueError(f"Unknown parent category: {current}")
            if current in seen:
                raise ValueError(f"Category cycle involving: {current}")
            seen.add(current)
            current = parents[current]
    videos = tuple(
        Video(
            _text(row.get("id"), "video.id"),
            _text(row.get("source"), "video.source"),
            _text(row.get("title"), "video.title"),
            _strings(row.get("category_ids"), "category_ids"),
            tuple(t.casefold() for t in _strings(row.get("topics"), "topics")),
        )
        for row in data["videos"]
    )
    identities = {(v.source, v.id) for v in videos}
    if len(identities) != len(videos):
        raise ValueError("Duplicate source/video ID")
    for video in videos:
        if not set(video.category_ids) <= parents.keys():
            raise ValueError(f"Unknown category assigned to video: {video.id}")
    return Catalog(categories, videos)
