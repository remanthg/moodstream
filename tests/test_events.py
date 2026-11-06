import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from moodstream.events import EventType, PlaybackEvent, append_event, load_events
from moodstream.events_cli import main


@pytest.fixture
def event():
    return PlaybackEvent("event-1", "session-1", "video-1", EventType.PLAY_STARTED,
                         datetime(2026, 11, 6, tzinfo=timezone.utc), 0, 120)


@pytest.mark.parametrize("kind", list(EventType))
def test_valid_event_types_and_roundtrip(event, kind):
    value = replace(event, event_type=kind, recommendation_batch_id="batch-1")
    assert PlaybackEvent.from_dict(value.to_dict()) == value
    assert value.to_dict()["timestamp"] == "2026-11-06T00:00:00Z"
    assert isinstance(value.event_type, EventType)


@pytest.mark.parametrize("changes", [
    {"event_id": ""}, {"session_id": " "}, {"video_id": None},
    {"event_id": " padded "}, {"recommendation_batch_id": ""},
    {"event_type": "unknown"}, {"timestamp": datetime(2026, 1, 1)},
    {"timestamp": "2026-11-06T00:00:00Z"},
    {"playback_position_seconds": -1}, {"video_duration_seconds": -1},
    {"playback_position_seconds": 121}, {"playback_position_seconds": True},
    {"playback_position_seconds": "0"}, {"video_duration_seconds": float("inf")},
    {"playback_position_seconds": float("nan")},
])
def test_invalid_event(event, changes):
    with pytest.raises(ValueError):
        replace(event, **changes)


def test_timestamp_normalized_to_utc(event):
    value = replace(event, timestamp=datetime(2026, 11, 6, 5, 30,
                                            tzinfo=timezone(timedelta(hours=5, minutes=30))))
    assert value.timestamp == event.timestamp
    assert value.timestamp.tzinfo == timezone.utc


@pytest.mark.parametrize("timestamp", ["invalid", "2026-11-06", "2026-11-06T00:00:00", None])
def test_invalid_serialized_timestamp(event, timestamp):
    with pytest.raises(ValueError):
        PlaybackEvent.from_dict({**event.to_dict(), "timestamp": timestamp})


def test_write_read_and_append_only(tmp_path, event):
    path = tmp_path / "nested" / "events.jsonl"
    append_event(path, event)
    original = path.read_bytes()
    second = replace(event, event_id="event-2", event_type=EventType.SKIP_PRESSED,
                     playback_position_seconds=30)
    append_event(path, second)
    assert path.read_bytes().startswith(original)
    assert len(path.read_text().splitlines()) == 2
    assert load_events(path) == [event, second]
    assert all(isinstance(e, PlaybackEvent) for e in load_events(path))


def test_sequence_session_filtering_and_file_order(tmp_path, event):
    path = tmp_path / "events.jsonl"
    sequence = [
        event,
        replace(event, event_id="event-2", session_id="session-2"),
        replace(event, event_id="event-3", event_type=EventType.PLAY_COMPLETED,
                playback_position_seconds=120, timestamp=event.timestamp - timedelta(seconds=1)),
        replace(event, event_id="event-4", event_type=EventType.REPLAY_REQUESTED),
    ]
    for value in sequence:
        append_event(path, value)
    assert load_events(path) == sequence
    assert load_events(path, session_id="session-1") == [sequence[i] for i in (0, 2, 3)]
    assert load_events(path, session_id="missing") == []


def test_empty_and_missing_history(tmp_path):
    path = tmp_path / "events.jsonl"
    assert load_events(path) == []
    path.touch()
    assert load_events(path) == []
    with pytest.raises(ValueError):
        load_events(path, session_id=" ")


@pytest.mark.parametrize("bad_line", ["not json", "[]", "{}", "", '{"timestamp": null}'])
def test_malformed_storage_reports_line(tmp_path, event, bad_line):
    path = tmp_path / "events.jsonl"
    append_event(path, event)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(bad_line + "\n")
    with pytest.raises(ValueError, match="line 2"):
        load_events(path, session_id="another-session")


def test_unterminated_file_is_not_modified(tmp_path, event):
    path = tmp_path / "events.jsonl"
    original = json.dumps(event.to_dict()).encode()
    path.write_bytes(original)
    with pytest.raises(ValueError, match="newline"):
        append_event(path, event)
    assert path.read_bytes() == original


def test_cli_record_and_history(tmp_path, monkeypatch, capsys):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr("sys.argv", ["moodstream-events", "record", "--file", str(path),
                        "--session-id", "session-1", "--video-id", "video-1",
                        "--event-type", "explicit_like", "--position", "25", "--duration", "120",
                        "--event-id", "event-1", "--timestamp", "2026-11-06T00:00:00Z",
                        "--batch-id", "batch-1"])
    main()
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["event_id"] == "event-1"
    assert recorded["recommendation_batch_id"] == "batch-1"
    monkeypatch.setattr("sys.argv", ["moodstream-events", "history", "--file", str(path),
                                    "--session-id", "session-1"])
    main()
    assert json.loads(capsys.readouterr().out) == [recorded]


def test_cli_defaults(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["moodstream-events", "record", "--session-id", "s",
                                    "--video-id", "v", "--event-type", "play_started",
                                    "--position", "0", "--duration", "120"])
    main()
    record = json.loads(capsys.readouterr().out)
    assert record["event_id"]
    assert record["timestamp"].endswith("Z")
    assert len(load_events(tmp_path / "events.jsonl")) == 1


def test_cli_invalid_event_does_not_write(tmp_path, monkeypatch, capsys):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr("sys.argv", ["moodstream-events", "record", "--file", str(path),
                                    "--session-id", "s", "--video-id", "v",
                                    "--event-type", "skip_pressed", "--position", "-1",
                                    "--duration", "120"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "non-negative" in capsys.readouterr().err
    assert not path.exists()
