# MoodStream

Local Python foundations for an explainable video recommendation engine.
Requires Python 3.11+. No runtime dependencies, paid services, LLMs or network
calls. This repository implements the random baseline and **Milestone 2A:
Behaviour Event Tracking**; it does not yet implement personalized recommendations.

## Implementation plan

1. **Implemented:** validated JSON catalog, nested categories, topic filtering,
   explicit Surprise Me, seeded random baseline and JSON selection records.
2. **Milestone 2A implemented:** simulated playback events and JSON Lines history.
   **Next:** an explainable preference profile with documented signal weights.
3. **Later:** personalized scoring, novelty and topic diversity, score components,
   and repeatable comparisons against the random baseline using simulated events.

UI, playback, voice, authentication and YouTube API integration are deferred.
Discovery only handles IDs and metadata; it never extracts or downloads streams.

## Layout

```text
src/moodstream/   models, validated loading, selection and CLI
fixtures/        synthetic catalog with configurable taxonomy
tests/           pytest behavior and validation checks
```

## Local setup and validation

Run from this repository directory (the directory containing `pyproject.toml`).
On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m moodstream.cli --catalog fixtures/catalog.json --surprise --seed 42
.\.venv\Scripts\python.exe -m moodstream.cli --catalog fixtures/catalog.json --category education --topic astronomy --seed 7
```

On other platforms use `.venv/bin/python` instead. The editable install is the
development build; no separate application build or formatter is configured.
To build a distributable wheel if needed:

```powershell
.\.venv\Scripts\python.exe -m pip wheel . --no-deps --wheel-dir dist
```

## Catalog and selection contract

`fixtures/catalog.json` is the schema example. Each category has a stable `id`,
display `name` and nullable `parent_id`. Parent relationships can nest arbitrarily;
cycles, duplicate IDs and missing references are rejected. Videos have `source`,
source-specific `id`, `title`, nonempty `category_ids` and nonempty `topics` lists.
Video identity is `(source, id)`, allowing future content sources. The fixture
contains 24 synthetic metadata records; its IDs are placeholders, not playable
YouTube IDs or API-derived metadata.

Selecting a category includes every descendant. Topic matching is exact after
trimming and case folding. Category and topic filters intersect. Surprise Me
uses the full catalog and cannot be combined with filters. An unknown category
or fewer than five eligible videos raises a clear error; there is no silent
fallback that changes the selection. Five unique videos are sampled without
replacement from a stable source/ID ordering with a local random generator.
The same catalog, query, seed and Python runtime reproduce the output regardless
of fixture row order. Tests use Python 3.11; pin the runtime for experiments.

The CLI writes JSON to stdout, including algorithm version, seed, selection,
rank, score and selection reason. Redirect stdout to retain an experiment log.
The baseline `score` is the uniform inclusion probability `5 / eligible_count`,
not an estimate of relevance; ranks reflect random sample order. No viewing
history or preference signal is applied yet.

## Behaviour events (Milestone 2A)

The separate event CLI leaves recommendation commands unchanged. From the project
root, simulate an event and display a session's history:

```powershell
.\.venv\Scripts\python.exe -m moodstream.events_cli record --session-id demo-session --video-id demo-space-1 --event-type play_started --position 0 --duration 120 --batch-id demo-batch
.\.venv\Scripts\python.exe -m moodstream.events_cli record --session-id demo-session --video-id demo-space-1 --event-type skip_pressed --position 25 --duration 120
.\.venv\Scripts\python.exe -m moodstream.events_cli history --session-id demo-session
```

After reinstalling editable mode (`.\.venv\Scripts\python.exe -m pip install -e '.[dev]'`),
the same commands are available via `.\.venv\Scripts\moodstream-events.exe`.
Both subcommands accept `--file PATH`; the default is `events.jsonl` in the current
directory, ignored by Git. Keep custom event storage paths out of source control.
Record prints the saved event as JSON; history prints a JSON array in append order.

`PlaybackEvent` in `src/moodstream/events.py` has these fields:

| Field | Contract |
| --- | --- |
| `event_id` | Nonempty string; CLI generates a UUID unless `--event-id` is supplied |
| `session_id`, `video_id` | Required nonempty strings |
| `event_type` | `play_started`, `play_completed`, `skip_pressed`, `replay_requested`, `explicit_like`, `explicit_dislike` |
| `timestamp` | Aware Python datetime, serialized as UTC ISO 8601 ending in `Z` |
| `playback_position_seconds` | Finite non-negative number, no greater than duration |
| `video_duration_seconds` | Finite non-negative number; zero is allowed |
| `recommendation_batch_id` | Optional nonempty string, otherwise JSON `null` |

Identifiers reject surrounding whitespace. `--timestamp` accepts an ISO 8601
datetime with timezone (for example `2026-11-06T12:00:00Z`); offsets are normalized
to UTC. Omit it for current UTC. Naive timestamps, unknown event types, boolean
or non-finite playback values are rejected before writing.

`append_event(path, event)` appends one JSON object per line and creates parent
directories. `load_events(path, session_id=...)` returns typed `PlaybackEvent`
objects, preserving file order even if timestamps are out of order. Missing files
return empty history; malformed rows raise an error with a line number.
Unterminated files are refused on append to prevent joining event records.
Storage is intended for a single local writer; it does not deduplicate IDs,
enforce playback transitions or provide concurrent-writer locking. Events are
simulated metadata only; no preference learning or player integration is included.
