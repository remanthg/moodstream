"""Typed simulated playback events and local append-only JSON Lines storage."""

import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any


class EventType(StrEnum):
    PLAY_STARTED = "play_started"
    PLAY_COMPLETED = "play_completed"
    SKIP_PRESSED = "skip_pressed"
    REPLAY_REQUESTED = "replay_requested"
    EXPLICIT_LIKE = "explicit_like"
    EXPLICIT_DISLIKE = "explicit_dislike"


def _identifier(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a nonempty string without surrounding whitespace")


@dataclass(frozen=True)
class PlaybackEvent:
    event_id: str
    session_id: str
    video_id: str
    event_type: EventType
    timestamp: datetime
    playback_position_seconds: float
    video_duration_seconds: float
    recommendation_batch_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("event_id", "session_id", "video_id"):
            _identifier(getattr(self, name), name)
        if self.recommendation_batch_id is not None:
            _identifier(self.recommendation_batch_id, "recommendation_batch_id")
        try:
            object.__setattr__(self, "event_type", EventType(self.event_type))
        except (ValueError, TypeError) as error:
            raise ValueError("Unsupported event_type") from error
        if not isinstance(self.timestamp, datetime) or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be a timezone-aware datetime")
        object.__setattr__(self, "timestamp", self.timestamp.astimezone(timezone.utc))
        for name in ("playback_position_seconds", "video_duration_seconds"):
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"{name} must be a finite non-negative number")
        if self.playback_position_seconds > self.video_duration_seconds:
            raise ValueError("Playback position cannot exceed video duration")

    def to_dict(self) -> dict[str, Any]:
        record = asdict(self)
        record["event_type"] = self.event_type.value
        record["timestamp"] = self.timestamp.isoformat().replace("+00:00", "Z")
        return record

    @classmethod
    def from_dict(cls, record: dict[str, Any]) -> "PlaybackEvent":
        data = dict(record)
        timestamp = data.get("timestamp")
        if not isinstance(timestamp, str) or "T" not in timestamp:
            raise ValueError("timestamp must be an ISO 8601 datetime with timezone")
        try:
            data["timestamp"] = datetime.fromisoformat(timestamp)
            return cls(**data)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Invalid playback event: {error}") from error


def append_event(path: str | Path, event: PlaybackEvent) -> None:
    """Append one validated event; never rewrite existing history.

    Intended for a single local writer. Does not deduplicate event IDs or enforce
    playback state transitions. Refuse unterminated files to avoid joining rows.
    """
    if not isinstance(event, PlaybackEvent):
        raise ValueError("event must be a PlaybackEvent")
    path = Path(path)
    if path.exists() and path.stat().st_size:
        with path.open("rb") as existing:
            existing.seek(-1, 2)
            if existing.read(1) != b"\n":
                raise ValueError("Event file must end with a newline before appending")
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event.to_dict(), allow_nan=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line)


def load_events(path: str | Path, *, session_id: str | None = None) -> list[PlaybackEvent]:
    """Load typed events in file order, optionally filtered by session.

    A missing file means empty history. Malformed rows fail with a line number,
    including rows outside the requested session; no data is silently skipped.
    """
    if session_id is not None:
        _identifier(session_id, "session_id")
    path = Path(path)
    if not path.exists():
        return []
    events = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError("Event must be a JSON object")
                event = PlaybackEvent.from_dict(record)
            except ValueError as error:
                raise ValueError(f"Invalid event at line {number}: {error}") from error
            if session_id is None or event.session_id == session_id:
                events.append(event)
    return events
