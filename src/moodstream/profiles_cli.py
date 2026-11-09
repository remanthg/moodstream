"""Build and explain local preference profiles without ranking content."""

import argparse
import json
from pathlib import Path

from moodstream.catalog import load_catalog
from moodstream.events import load_events
from moodstream.profiles import ProfileConfig, UserPreferenceProfile, build_profile


def summary(profile: UserPreferenceProfile) -> str:
    lines = [f"Profile schema {profile.schema_version}; derived at {profile.derived_at or 'cold start'}",
             f"Attempts: {len(profile.attempts)}; ignored events: {len(profile.ignored_event_ids)}; duplicates: {profile.duplicate_count}"]
    for title, values in (("Topics", profile.topic_affinities), ("Categories", profile.category_affinities)):
        lines.append(title + ":")
        for label, value in values.items():
            lines.append(f"  {label}: raw_affinity={value.score:+.4f}, evidence={value.evidence_count}, "
                         f"strength={value.evidence_strength:.4f}, "
                         f"effective={value.score * value.evidence_strength:+.4f}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "summary"):
        command = commands.add_parser(name)
        command.add_argument("--catalog", default="fixtures/catalog.json")
        command.add_argument("--events", default="events.jsonl")
        command.add_argument("--session-id", help="Restrict history; default combines all sessions")
        command.add_argument("--config", help="JSON object of ProfileConfig overrides")
        command.add_argument("--output", help="Optionally export full profile JSON")
    args = parser.parse_args()
    try:
        config = ProfileConfig()
        if args.config:
            settings = json.loads(Path(args.config).read_text(encoding="utf-8"))
            if not isinstance(settings, dict):
                raise ValueError("Config must be a JSON object")
            config = ProfileConfig(**settings)
        profile = build_profile(load_catalog(args.catalog),
                                load_events(args.events, session_id=args.session_id), config=config)
        encoded = json.dumps(profile.to_dict(), indent=2, allow_nan=False)
        if args.output:
            Path(args.output).write_text(encoded + "\n", encoding="utf-8")
        print(summary(profile) if args.command == "summary" else encoded)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
