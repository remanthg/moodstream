"""Record simulated playback events and inspect session history."""

import argparse
import json
from datetime import datetime, timezone
from uuid import uuid4

from moodstream.events import EventType, PlaybackEvent, append_event, load_events


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="Append a simulated playback event")
    record.add_argument("--file", default="events.jsonl")
    record.add_argument("--event-id", help="Defaults to a generated UUID")
    record.add_argument("--session-id", required=True)
    record.add_argument("--video-id", required=True)
    record.add_argument("--event-type", choices=[e.value for e in EventType], required=True)
    record.add_argument("--timestamp", help="ISO 8601 with timezone; defaults to current UTC")
    record.add_argument("--position", type=float, required=True)
    record.add_argument("--duration", type=float, required=True)
    record.add_argument("--batch-id")
    history = commands.add_parser("history", help="Display events for a session in append order")
    history.add_argument("--file", default="events.jsonl")
    history.add_argument("--session-id", required=True)
    args = parser.parse_args()
    try:
        if args.command == "record":
            event = PlaybackEvent.from_dict({
                "event_id": args.event_id if args.event_id is not None else str(uuid4()),
                "session_id": args.session_id,
                "video_id": args.video_id,
                "event_type": args.event_type,
                "timestamp": args.timestamp if args.timestamp is not None else datetime.now(timezone.utc).isoformat(),
                "playback_position_seconds": args.position,
                "video_duration_seconds": args.duration,
                "recommendation_batch_id": args.batch_id,
            })
            append_event(args.file, event)
            print(json.dumps(event.to_dict()))
        else:
            print(json.dumps([e.to_dict() for e in load_events(args.file, session_id=args.session_id)], indent=2))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
