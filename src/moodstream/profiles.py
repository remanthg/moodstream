"""Deterministic, conservative preference derivation; never ranks videos."""

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from moodstream.catalog import Catalog
from moodstream.events import EventType, PlaybackEvent


@dataclass(frozen=True)
class ProfileConfig:
    explicit_weight: float = 3.0
    completion_weight: float = 1.0
    skip_weight: float = 1.0
    replay_weight: float = 0.75
    prior_strength: float = 10.0
    half_life_days: float | None = None

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if name == "half_life_days" and value is None:
                continue
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be finite and positive")


@dataclass(frozen=True)
class Affinity:
    """Observed weighted mean (score) and separate evidence strength.

    A raw score of +1 from one like does not mean high confidence. Consumers
    apply score * evidence_strength once to obtain a smoothed effective signal.
    """

    score: float = 0.0
    evidence_count: int = 0
    evidence_strength: float = 0.0
    weighted_signal: float = 0.0
    evidence_mass: float = 0.0


@dataclass(frozen=True)
class AttemptEvidence:
    attempt_id: str
    session_id: str
    video_id: str
    event_ids: tuple[str, ...]
    inferred_start: bool
    signal_event_id: str | None
    signal_type: str | None
    signal: float
    weight: float
    decay_factor: float
    note: str


@dataclass(frozen=True)
class UserPreferenceProfile:
    schema_version: str
    derived_at: str | None
    config: ProfileConfig
    topic_affinities: dict[str, Affinity]
    category_affinities: dict[str, Affinity]
    attempts: tuple[AttemptEvidence, ...]
    ignored_event_ids: dict[str, str]
    duplicate_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _Attempt:
    events: list[PlaybackEvent] = field(default_factory=list)
    inferred: bool = False


def build_profile(
    catalog: Catalog,
    events: Iterable[PlaybackEvent],
    *,
    config: ProfileConfig = ProfileConfig(),
    as_of: datetime | None = None,
) -> UserPreferenceProfile:
    """Pure full-history rebuild. Inputs are neither mutated nor persisted.

    All supplied sessions belong to one local profile. Source collisions cannot
    be resolved because PlaybackEvent stores video_id but no source.
    """
    unique: dict[str, PlaybackEvent] = {}
    duplicates = 0
    for event in events:
        if not isinstance(event, PlaybackEvent):
            raise ValueError("Expected validated PlaybackEvent objects")
        if event.event_id in unique:
            if unique[event.event_id] != event:
                raise ValueError(f"Conflicting duplicate event ID: {event.event_id}")
            duplicates += 1
        else:
            unique[event.event_id] = event
    ordered = sorted(unique.values(), key=lambda e: (e.timestamp, e.event_id))
    latest = ordered[-1].timestamp if ordered else None
    if as_of is not None:
        if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
            raise ValueError("as_of must be timezone-aware")
        as_of = as_of.astimezone(timezone.utc)
        if latest is not None and as_of < latest:
            raise ValueError("as_of cannot precede event history")
    reference = as_of if as_of is not None else latest
    videos = {}
    ambiguous = set()
    for video in catalog.videos:
        if video.id in videos:
            ambiguous.add(video.id)
        videos[video.id] = video
    ignored = {}
    active: dict[tuple[str, str], _Attempt] = {}
    attempts: list[_Attempt] = []
    for event in ordered:
        if event.video_id not in videos or event.video_id in ambiguous:
            ignored[event.event_id] = "ambiguous video ID" if event.video_id in ambiguous else "unknown video ID"
            continue
        key = (event.session_id, event.video_id)
        if key not in active or event.event_type == EventType.PLAY_STARTED:
            active[key] = _Attempt(inferred=event.event_type != EventType.PLAY_STARTED)
            attempts.append(active[key])
        active[key].events.append(event)

    parents = {c.id: c.parent_id for c in catalog.categories}
    topic_totals = {topic: [0.0, 0.0, 0] for v in catalog.videos for topic in v.topics}
    category_totals = {c.id: [0.0, 0.0, 0] for c in catalog.categories}
    explanations = []
    explicit = {EventType.EXPLICIT_LIKE, EventType.EXPLICIT_DISLIKE}
    passive = {EventType.PLAY_COMPLETED, EventType.SKIP_PRESSED, EventType.REPLAY_REQUESTED}
    for attempt in attempts:
        rows = attempt.events
        choices = [e for e in rows if e.event_type in explicit]
        if not choices:
            choices = [e for e in rows if e.event_type in passive]
        selected = choices[-1] if choices else None
        signal, weight, decay = 0.0, 0.0, 1.0
        note = "start only; no preference evidence"
        if selected is not None:
            kind = selected.event_type
            note = "latest explicit feedback overrides passive signals" if kind in explicit else "latest passive signal"
            if kind in explicit:
                signal = 1.0 if kind == EventType.EXPLICIT_LIKE else -1.0
                weight = config.explicit_weight
            elif kind == EventType.REPLAY_REQUESTED:
                signal, weight = 1.0, config.replay_weight
            elif selected.video_duration_seconds > 0:
                ratio = selected.playback_position_seconds / selected.video_duration_seconds
                signal = ratio if kind == EventType.PLAY_COMPLETED else -(1 - ratio)
                weight = config.completion_weight if kind == EventType.PLAY_COMPLETED else config.skip_weight
            else:
                note = "zero duration; passive ratio unavailable"
            if config.half_life_days is not None and reference is not None:
                age = (reference - selected.timestamp).total_seconds() / 86400
                decay = 2 ** (-age / config.half_life_days)
        video = videos[rows[0].video_id]
        categories = set(video.category_ids)
        for category in tuple(categories):
            current = parents[category]
            while current is not None and current not in categories:
                categories.add(current)
                current = parents[current]
        # Share evidence across labels within each dimension; no multiplication
        # of evidence from videos tagged with many topics or nested categories.
        for labels, totals in ((set(video.topics), topic_totals), (categories, category_totals)):
            if weight and signal and labels:
                mass = weight * decay / len(labels)
                for label in sorted(labels):
                    totals[label][0] += signal * mass
                    totals[label][1] += mass
                    totals[label][2] += 1
        explanations.append(AttemptEvidence(
            rows[0].event_id, rows[0].session_id, video.id, tuple(e.event_id for e in rows),
            attempt.inferred, selected.event_id if selected else None,
            selected.event_type.value if selected else None, signal, weight, decay, note,
        ))

    def affinities(totals: dict[str, list]) -> dict[str, Affinity]:
        return {label: Affinity(signal / mass if mass > 0 else 0.0, int(count),
                                mass / (config.prior_strength + mass), signal, mass)
                for label, (signal, mass, count) in sorted(totals.items())}

    return UserPreferenceProfile(
        "2", reference.isoformat().replace("+00:00", "Z") if reference else None,
        config, affinities(topic_totals), affinities(category_totals),
        tuple(explanations), ignored, duplicates,
    )
