"""State and persistence for an explicit-action-only recommendation experiment."""

import json
import math
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import Callable
from uuid import uuid4

from moodstream.catalog import Catalog, Video, load_catalog
from moodstream.events import EventType, PlaybackEvent, append_event, load_events
from moodstream.profiles import UserPreferenceProfile, build_profile
from moodstream.ranking import PersonalizedRecommendation, VideoIdentity, recommend_personalized
from moodstream.recommend import Recommendation, recommend


@dataclass(frozen=True)
class ExperimentCatalog:
    catalog: Catalog
    durations: dict[VideoIdentity, float]


def load_experiment_catalog(path: str | Path) -> ExperimentCatalog:
    """Keep durations outside the unchanged core Video model."""
    catalog = load_catalog(path)
    if len({v.id for v in catalog.videos}) != len(catalog.videos):
        raise ValueError("Experiment video IDs must be unambiguous for the existing event schema")
    rows = json.loads(Path(path).read_text(encoding="utf-8"))["videos"]
    durations = {}
    for row in rows:
        duration = row.get("duration_seconds")
        if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                or not math.isfinite(duration) or duration <= 0):
            raise ValueError("Experiment duration_seconds must be finite and positive")
        durations[(row["source"].strip(), row["id"].strip())] = float(duration)
    return ExperimentCatalog(catalog, durations)


@dataclass(frozen=True)
class Selection:
    mode: str = "surprise"
    category_id: str | None = None
    topic: str | None = None


@dataclass(frozen=True)
class Comparison:
    random: tuple[Recommendation, ...]
    personalized: tuple[PersonalizedRecommendation, ...]
    eligible_count: int
    exclusions: frozenset[VideoIdentity]


@dataclass(frozen=True)
class QueuedVideo:
    video: Video
    batch_id: str


class AttemptState(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    REPLAYED = "replayed"


@dataclass
class ViewingAttempt:
    queued: QueuedVideo
    start_event_id: str
    position: float = 0.0
    state: AttemptState = AttemptState.ACTIVE


class Experiment:
    """No terminal I/O. One session per run, many starts/attempts per session.

    Recommendation previews and navigation never create playback feedback.
    The queue is run-local; recent selections are restored from start events.
    """

    def __init__(self, data: ExperimentCatalog, events_path: str | Path, *,
                 seed: int = 42, recent_window: int = 10,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 new_id: Callable[[], str] = lambda: str(uuid4())) -> None:
        if isinstance(recent_window, bool) or not isinstance(recent_window, int) or recent_window < 0:
            raise ValueError("recent_window must be a non-negative integer")
        self.data = data
        self.events_path = Path(events_path)
        if self.events_path.suffix.lower() != ".jsonl":
            raise ValueError("Experiment events path must end in .jsonl")
        self.seed = seed
        self.clock = clock
        self.new_id = new_id
        self.session_id = new_id()
        self.selection = Selection()
        self.events = load_events(self.events_path)
        self.queue: list[QueuedVideo] = []
        self.current: ViewingAttempt | None = None
        self.recent: deque[VideoIdentity] = deque(maxlen=recent_window)
        by_id = {v.id: (v.source, v.id) for v in data.catalog.videos}
        for event in self.events:
            if event.event_type == EventType.PLAY_STARTED and event.video_id in by_id:
                self.recent.append(by_id[event.video_id])

    @property
    def profile(self) -> UserPreferenceProfile:
        return build_profile(self.data.catalog, self.events)

    @property
    def exclusions(self) -> frozenset[VideoIdentity]:
        values = set(self.recent) | {(q.video.source, q.video.id) for q in self.queue}
        if self.current is not None and self.current.state == AttemptState.ACTIVE:
            video = self.current.queued.video
            values.add((video.source, video.id))
        return frozenset(values)

    def select(self, *, category_id: str | None = None, topic: str | None = None,
               surprise: bool = False) -> None:
        if surprise and (category_id is not None or topic is not None):
            raise ValueError("Surprise cannot be combined with filters")
        if not surprise and category_id is None and topic is None:
            raise ValueError("Choose a category, topic or Surprise Me")
        if category_id is not None:
            self.data.catalog.descendants(category_id)
        if topic is not None:
            topic = topic.strip().casefold()
            if topic not in {t for v in self.data.catalog.videos for t in v.topics}:
                raise ValueError("Unknown or empty topic")
        self.selection = Selection("surprise" if surprise else "focused", category_id, topic)

    def _pool(self) -> Catalog:
        categories = (self.data.catalog.descendants(self.selection.category_id)
                      if self.selection.category_id is not None else None)
        return Catalog(self.data.catalog.categories, tuple(
            v for v in self.data.catalog.videos
            if (v.source, v.id) not in self.exclusions
            and (categories is None or categories.intersection(v.category_ids))
            and (self.selection.topic is None or self.selection.topic in v.topics)))

    def compare(self) -> Comparison:
        pool = self._pool()
        # Both core functions receive exactly the same already constrained pool,
        # five-item batch size and seed. The random algorithm remains unchanged.
        baseline = recommend(pool, seed=self.seed, surprise=self.selection.mode == "surprise",
                             category_id=self.selection.category_id, topic=self.selection.topic)
        personalized = recommend_personalized(pool, self.profile, seed=self.seed,
                                               mode=self.selection.mode,
                                               category_id=self.selection.category_id,
                                               topic=self.selection.topic)
        return Comparison(tuple(baseline), tuple(personalized), len(pool.videos), self.exclusions)

    def generate(self, algorithm: str = "personalized") -> list[Recommendation | PersonalizedRecommendation]:
        if algorithm not in ("random", "personalized"):
            raise ValueError("Algorithm must be random or personalized")
        comparison = self.compare()
        rows = list(comparison.random if algorithm == "random" else comparison.personalized)
        batch_id = self.new_id()
        self.queue.extend(QueuedVideo(row.video, batch_id) for row in rows)
        return rows

    def _record(self, queued: QueuedVideo, kind: EventType, position: float) -> PlaybackEvent:
        timestamp = self.clock()
        if self.events:
            # Preserve ordering even with a fixed clock or future-dated history.
            timestamp = max(timestamp, max(e.timestamp for e in self.events) + timedelta(microseconds=1))
        video = queued.video
        event = PlaybackEvent(self.new_id(), self.session_id, video.id, kind, timestamp,
                              position, self.data.durations[(video.source, video.id)], queued.batch_id)
        append_event(self.events_path, event)
        self.events.append(event)
        return event

    def choose(self, index: int) -> PlaybackEvent:
        if isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= len(self.queue):
            raise ValueError("Choose a displayed queue number")
        if self.current is not None and self.current.state == AttemptState.ACTIVE:
            raise ValueError("An attempt is active; explicitly complete or skip it before choosing another video")
        queued = self.queue[index - 1]
        event = self._start_attempt(queued)
        self.queue.pop(index - 1)
        return event

    def _start_attempt(self, queued: QueuedVideo) -> PlaybackEvent:
        event = self._record(queued, EventType.PLAY_STARTED, 0)
        self.current = ViewingAttempt(queued, event.event_id)
        self.recent.append((queued.video.source, queued.video.id))
        return event

    def feedback(self, action: str, percent: float | None = None) -> PlaybackEvent:
        kinds = {"complete": EventType.PLAY_COMPLETED, "skip": EventType.SKIP_PRESSED,
                 "replay": EventType.REPLAY_REQUESTED, "like": EventType.EXPLICIT_LIKE,
                 "dislike": EventType.EXPLICIT_DISLIKE}
        if self.current is None:
            raise ValueError("Choose a queued recommendation before feedback")
        if action not in kinds:
            raise ValueError("Unknown feedback action")
        if action in ("complete", "skip") and self.current.state != AttemptState.ACTIVE:
            raise ValueError(f"Attempt is already {self.current.state.value}; cannot {action} it")
        duration = self.data.durations[(self.current.queued.video.source, self.current.queued.video.id)]
        position = self.current.position
        if action == "skip":
            if (isinstance(percent, bool) or not isinstance(percent, (int, float))
                    or not math.isfinite(percent) or not 0 <= percent <= 100):
                raise ValueError("Skip percentage must be between 0 and 100")
            position = duration * (percent / 100)
        elif percent is not None:
            raise ValueError("Only skip accepts a percentage")
        if action == "complete":
            position = duration
        event = self._record(self.current.queued, kinds[action], position)
        self.current.position = position
        if action == "complete":
            self.current.state = AttemptState.COMPLETED
        elif action == "skip":
            self.current.state = AttemptState.SKIPPED
        elif action == "replay":
            # The explicit replay command supplies both intents: stop/restart.
            # Keep the request on the old attempt; its following start delimits
            # a distinct attempt for the unchanged profile inference rules.
            queued = self.current.queued
            if self.current.state == AttemptState.ACTIVE:
                self.current.state = AttemptState.REPLAYED
            self._start_attempt(queued)
        return event

    def release_queue(self) -> None:
        self.queue.clear()

    def reset(self, confirmation: str) -> Path | None:
        if confirmation != "RESET":
            raise ValueError("Reset cancelled; confirmation must be RESET")
        backup = None
        if self.events_path.exists():
            backup = self.events_path.with_name(f"{self.events_path.stem}.reset-{uuid4().hex}.jsonl")
            self.events_path.rename(backup)
        self.events.clear()
        self.recent.clear()
        self.queue.clear()
        self.current = None
        return backup
