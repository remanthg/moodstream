"""Reproducible neutral-to-observed profile example; writes no files."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from moodstream.catalog import load_catalog
from moodstream.events import EventType, PlaybackEvent
from moodstream.profiles import build_profile
from moodstream.profiles_cli import summary


def main() -> None:
    catalog = load_catalog(Path(__file__).resolve().parents[1] / "fixtures/catalog.json")
    start = datetime(2026, 11, 6, tzinfo=timezone.utc)
    sequence = [
        (EventType.PLAY_STARTED, 0),
        (EventType.SKIP_PRESSED, 10),
        (EventType.PLAY_STARTED, 0),
        (EventType.EXPLICIT_LIKE, 50),
    ]
    events = [PlaybackEvent(f"demo-{i}", "demo-session", "demo-space-1", kind,
                            start + timedelta(seconds=i), position, 100)
              for i, (kind, position) in enumerate(sequence)]
    print("BEFORE\n" + summary(build_profile(catalog, [])))
    print("\nAFTER\n" + summary(build_profile(catalog, events)))


if __name__ == "__main__":
    main()
