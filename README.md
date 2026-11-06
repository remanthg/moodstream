# MoodStream

Local Python foundations for an explainable video recommendation engine.
Requires Python 3.11+. No runtime dependencies, paid services, LLMs or network
calls. This repository implements the random baseline, behaviour event tracking,
and **Milestone 2B: Explainable User Preference Profiles**. Personalized ranking
is not implemented.

## Implementation plan

1. **Implemented:** validated JSON catalog, nested categories, topic filtering,
   explicit Surprise Me, seeded random baseline and JSON selection records.
2. **Milestone 2A implemented:** simulated playback events and JSON Lines history.
   **Milestone 2B implemented:** explainable preference profiles with configurable
   signal weights and conservative smoothing.
3. **Later:** personalized scoring, novelty and topic diversity, score components,
   and repeatable comparisons against the random baseline using simulated events.

UI, playback, voice, authentication and YouTube API integration are deferred.
Discovery only handles IDs and metadata; it never extracts or downloads streams.

## Future playback navigation and architecture

The following are product requirements for future playback integration. They
are not implemented by the current recommendation engine, event schema or
profile builder.

### Selection and history responsibilities

Recommendation selection chooses a new eligible video. Playback-history
navigation moves a cursor through an ordered list of existing playback entries.
Keep these responsibilities separate: the history controller decides whether
to resume an existing entry or request a new recommendation; the selector does
not implement Previous/Next history traversal.

History entries must retain stable video identity, viewing-attempt identity and
the last playback position. Save the outgoing entry's position before a
transition, and restore the destination entry's saved position when navigating
history. Returning to an entry resumes that entry rather than silently resetting
it or treating it as a fresh recommendation.

### Transition rules

| Trigger | Required behavior |
| --- | --- |
| Natural video completion | Automatically select and play the next new eligible recommendation, producing A → B → C during continuous viewing. |
| Next at the newest history entry | Request a new eligible recommendation, append its entry, and move the cursor to it. |
| Previous | Move backward to the preceding history entry and restore its playback position. At the oldest entry, remain there. |
| Next after navigating backward | Move forward through existing history and restore playback positions. Request a new recommendation only after reaching the newest entry and pressing Next again. |

Natural completion is a distinct trigger from pressing Next. The automatic
completion rule requests a new eligible recommendation even when the cursor is
on an older entry; append the new entry at the end and move to it, retaining the
existing history. Manual Next continues to follow the cursor rules above.

For example, with history `[A, B, C]` and the cursor on C, Previous moves to B,
then Previous to A. Next resumes B, then Next resumes C; the next press selects
new D. None of these history visits is a fresh recommendation.

Previously viewed videos must be excluded from fresh recommendation selection
unless an explicit repetition policy permits them. Track viewed identities
separately from the history cursor so navigating backward does not make a video
eligible again. If no new eligible video remains, do not silently replay history;
surface the exhausted pool or request explicit repetition permission. History
navigation may revisit viewed entries without enabling repetition in selection.

### Navigation telemetry and future attempt identity

Record navigation direction separately from transition reason and from inferred
preferences. Future transition records should distinguish backward/forward/none
from reasons such as `previous_pressed`, `next_pressed`, `natural_completion`
and `explicit_replay`, and identify the outgoing and incoming history entries.
Also distinguish resuming history from selecting a new recommendation. These
are architectural requirements, not additions to today's event fields or types.

Pressing Previous must not automatically imply dislike, negative preference or
a skip penalty for the outgoing video. History traversal in either direction
does not by itself express a new preference. Any later interpretation of
navigation must remain separate, explicit and explainable; retain the original
transition facts independently of derived profile scores.

Future playback events must include an explicit `attempt_id`. A session can
contain multiple videos and repeated attempts at the same video, so session ID,
video ID and recommendation batch ID cannot substitute for it. Resuming an
existing history entry retains its attempt ID; a fresh viewing attempt, including
an explicitly requested replay, receives a new ID. This will allow event
aggregation without relying on inferred starts. The current `PlaybackEvent`
schema and Milestone 2B inference rules remain unchanged until a separate,
versioned event-schema milestone implements that design.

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
simulated metadata only; the event store does not integrate a player or rank videos.

## Explainable profiles (Milestone 2B)

Build JSON, inspect a readable summary, and optionally export a snapshot:

```powershell
.\.venv\Scripts\python.exe -m moodstream.profiles_cli build --events events.jsonl --catalog fixtures/catalog.json --output profile.json
.\.venv\Scripts\python.exe -m moodstream.profiles_cli summary --events events.jsonl --catalog fixtures/catalog.json
.\.venv\Scripts\python.exe examples/profile_demo.py
```

Both commands rebuild from full history. `--session-id` optionally restricts input;
by default all sessions belong to one local user. A missing event file is cold
start. `profile.json` is ignored by Git; keep other export paths private and out
of source control. No profile is consumed by the recommendation algorithm.

The pure `build_profile(catalog, events, config=ProfileConfig(), as_of=None)`
returns a `UserPreferenceProfile` without changing inputs. Schema version `1`
includes topic/category affinities, raw supporting attempt counts, weighted
signal totals, effective evidence mass, evidence strength, configuration,
attempt-level explanations and ignored-event diagnostics. `derived_at` is the
latest deduplicated event timestamp, including ignored events, or `null` for empty
history. A timezone-aware `as_of` can explicitly advance the reference time;
it cannot precede the history. There is no wall-clock dependency in derivation.
Retain the source catalog, events and configuration to reproduce a snapshot.

### Attempt and conflict policy

Events sort by `(UTC timestamp, event_id)`; equal-time IDs sort lexically.
Identical duplicate IDs are counted and ignored; conflicting duplicate IDs raise
an error. Unknown IDs are reported and skipped. Catalog identity is `(source, id)`
but events lack source: IDs shared across sources are reported as ambiguous and
skipped rather than arbitrarily joined. Malformed JSONL still fails via the
existing validated event loader.

Attempts are tracked separately for each `(session_id, video_id)`. Each start
begins a new attempt. Events before any start form one provisional attempt until
a start arrives; explanations mark the inferred start. A session can interleave
videos and revisit the same video. Batch IDs are context, not attempt identifiers.
A replay request signals interest in the current attempt; a subsequent start
opens the next attempt. A replay request alone does not prove another viewing.

Each attempt contributes at most one signal: latest explicit feedback wins,
overriding all passive signals. Otherwise the latest completion, skip or replay
wins. Thus contradictory explicit feedback uses the last value, and a completion
followed by a skip uses the skip. Repeated reports do not accumulate evidence.
Start-only and abandoned attempts have no signal. For inconsistent duration or
position reports, only the selected signal's validated values are used. Zero
duration makes completion/skip unscorable; explicit feedback/replay still works.

### Affinity and evidence calculations

All catalog topics and categories begin at exactly zero. There are no invented
interests. Defaults are:

| Signal | Value | Evidence weight |
| --- | --- | --- |
| Explicit like/dislike | +1 / -1 | 3 |
| Completion | position / duration | 1 |
| Skip | -(1 - position / duration) | 1 |
| Replay request | +1 | 0.75 |
| Start only | 0 | 0 |

For each informative attempt, distribute its weight evenly across unique topics;
separately distribute it across unique assigned categories and their ancestors.
This avoids multiplying evidence for heavily tagged videos. Parent categories
receive evidence too, without counting the attempt twice for a shared ancestor.

For each label, let `S = sum(signal * distributed_weight * decay)` and
`M = sum(distributed_weight * decay)`. With neutral prior `P = 10`:

- Affinity is `S / (P + M)`, bounded within -1 to +1.
- Evidence strength is `M / (P + M)`, an evidence indicator, **not a calibrated
  probability that the preference is correct**.
- Evidence count is the number of informative attempts supporting that label,
  regardless of sign, before decay. Zero-valued signals do not add evidence.

One explicit like has affinity/strength `3/13 = 0.2308` for a single topic;
two likes have `6/16 = 0.375`. Conflicting evidence can yield zero affinity with
nonzero evidence strength; inspect the attempt explanations before interpreting it.

`ProfileConfig` exposes `explicit_weight`, `completion_weight`, `skip_weight`,
`replay_weight`, `prior_strength` and optional `half_life_days`. All supplied
values must be finite and positive. Default decay is disabled. When enabled,
`decay = 2 ** (-age_in_days / half_life_days)` relative to the deterministic
reference time, using the selected signal's timestamp. CLI `--config PATH`
accepts a JSON object of overrides, for example:

```json
{"prior_strength": 20, "half_life_days": 30, "explicit_weight": 3}
```

Changing configuration and rebuilding full history revises the scoring method;
profiles are snapshots, not an irreversible learning state.

### Reproducible example and limitations

`examples/profile_demo.py` uses fixed timestamps and the synthetic space video.
Before events, every score/count/strength is zero. After an early skip at 10%
and a separate attempt with an explicit like, astronomy has `S = -0.9 + 3 = 2.1`,
`M = 4`, affinity `0.1500`, count `2`, and strength `0.2857`. It writes no files.

Attempt inference is approximate because events have no explicit attempt ID.
Missing starts can merge distinct views; extra starts can split one view.
Timestamps and catalog labels must be trustworthy. Explicit feedback is scoped
to an inferred attempt, not a permanent video-level rating. Repeated views are
treated as separate evidence, so correlated behaviour over long histories can
inflate strength. Equal-time ordering is deterministic but may not reflect user
intent. Decay and smoothing are transparent heuristics, not trained models.
No personalized ranking, YouTube integration, UI or playback is added here.
