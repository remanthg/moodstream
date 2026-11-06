"""Seeded random baseline; no playback or network dependencies."""

import random
from dataclasses import dataclass

from moodstream.catalog import Catalog, Video


@dataclass(frozen=True)
class Recommendation:
    video: Video
    rank: int
    score: float
    reason: str


def recommend(
    catalog: Catalog,
    *,
    seed: int,
    category_id: str | None = None,
    topic: str | None = None,
    surprise: bool = False,
) -> list[Recommendation]:
    """Select five unique candidates; fail explicitly if fewer are eligible.

    Category and topic filters intersect. With no filters, callers must explicitly
    request Surprise Me. Baseline scores are uniform inclusion probabilities.
    """
    if surprise and (category_id is not None or topic is not None):
        raise ValueError("Surprise Me cannot be combined with filters")
    if not surprise and category_id is None and topic is None:
        raise ValueError("Choose a category, topic or Surprise Me")
    if topic is not None:
        topic = topic.strip().casefold()
        if not topic:
            raise ValueError("Topic must be nonempty")
    categories = catalog.descendants(category_id) if category_id is not None else None
    eligible = sorted(
        (v for v in catalog.videos
         if (categories is None or categories.intersection(v.category_ids))
         and (topic is None or topic in v.topics)),
        key=lambda v: (v.source, v.id),
    )
    if len(eligible) < 5:
        raise ValueError(f"Need at least 5 eligible videos; found {len(eligible)}")
    reason = "Uniform random baseline"
    reason += "; Surprise Me across all categories" if surprise else ""
    reason += f"; category={category_id} (including descendants)" if categories else ""
    reason += f"; topic={topic}" if topic is not None else ""
    return [
        Recommendation(video, rank, 5 / len(eligible), reason)
        for rank, video in enumerate(random.Random(seed).sample(eligible, 5), start=1)
    ]
