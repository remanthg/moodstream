# MoodStream

Local Python foundations for an explainable video recommendation engine.
Requires Python 3.11+. No runtime dependencies, paid services, LLMs or network
calls. This repository implements the random baseline, behaviour event tracking,
explainable user preference profiles, and **Milestone 3A: Explainable Personalized
Recommendation Ranking**. The original random baseline remains available.

## Implementation plan

1. **Implemented:** validated JSON catalog, nested categories, topic filtering,
   explicit Surprise Me, seeded random baseline and JSON selection records.
2. **Milestone 2A implemented:** simulated playback events and JSON Lines history.
   **Milestone 2B implemented:** explainable preference profiles with configurable
   signal weights and conservative smoothing.
3. **Milestone 3A implemented:** personalized scoring, novelty and topic diversity,
   score explanations, caller exclusions and a reproducible synthetic comparison
   against the random baseline. This comparison is not empirical quality validation.
4. **Milestone 3B implemented:** terminal experiment runner, separate expanded
   synthetic catalog, explicit simulated feedback, persistent history, recent
   exclusions and side-by-side ranking comparisons.
   **Milestone 3B.1 implemented:** validated attempt transitions and explicit replay starts.

UI, playback, voice, authentication and YouTube API integration are deferred.
Discovery only handles IDs and metadata; it never extracts or downloads streams.

## Future playback navigation and architecture

The following are product requirements for future playback integration. Playback
and navigation are not implemented. The personalized selector supports caller
exclusions; the existing event schema and profile builder do not track navigation.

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
of source control. Profiles can be passed explicitly to the personalized ranker;
the random recommendation algorithm does not consume profiles.

The pure `build_profile(catalog, events, config=ProfileConfig(), as_of=None)`
returns a `UserPreferenceProfile` without changing inputs. Schema version `2`
includes topic/category affinities, raw supporting attempt counts, weighted
signal totals, effective evidence mass, evidence strength, configuration,
attempt-level explanations and ignored-event diagnostics. `derived_at` is the
latest deduplicated event timestamp, including ignored events, or `null` for empty
history. A timezone-aware `as_of` can explicitly advance the reference time;
it cannot precede the history. There is no wall-clock dependency in derivation.
Retain the source catalog, events and configuration to reproduce a snapshot.
Version 2 changes `Affinity.score` to raw observed affinity; version 1 used a
smoothed affinity. Rebuild version 1 snapshots from the original history before
using them with the current semantics. The ranker does not auto-migrate snapshots.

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

- Raw observed affinity (`Affinity.score`) is `S / M` when `M > 0`, otherwise
  zero, bounded within -1 to +1. It describes the direction and magnitude of
  observed feedback, not confidence in that observation.
- Evidence strength is `M / (P + M)`, an evidence indicator, **not a calibrated
  probability that the preference is correct**.
- Evidence count is the number of informative attempts supporting that label,
  regardless of sign, before decay. Zero-valued signals do not add evidence.

The effective ranking signal remains `raw_affinity * evidence_strength`.
For `M > 0`, this is `(S/M) * M/(P+M) = S/(P+M)`: confidence dampening occurs
exactly once. The old implementation multiplied that smoothed affinity by strength
again, yielding `S*M/(P+M)^2`. For zero evidence, both raw affinity and strength
are zero, so the effective signal is zero without division by zero.

One explicit like has raw affinity `1`, strength `3/13 = 0.2308`, and effective
signal `0.2308` for a single topic. Two likes still have raw affinity `1`, but
strength and effective signal increase to `6/16 = 0.375`. A raw affinity of `1`
from one observation does not mean high confidence. Equal likes and dislikes
yield raw affinity and effective signal zero with nonzero evidence strength.
Inspect the attempt explanations before interpreting contradictory evidence.
CLI summaries label `raw_affinity`, `strength`, and `effective` separately.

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
`M = 4`, raw affinity `0.5250`, count `2`, strength `0.2857`, and effective signal
`0.1500`. It writes no files. The prior controls evidence strength, not raw affinity;
decay changes weighted totals and strength, and may change raw affinity when
observations with different signs or magnitudes age differently.

Attempt inference is approximate because events have no explicit attempt ID.
Missing starts can merge distinct views; extra starts can split one view.
Timestamps and catalog labels must be trustworthy. Explicit feedback is scoped
to an inferred attempt, not a permanent video-level rating. Repeated views are
treated as separate evidence, so correlated behaviour over long histories can
inflate strength. Equal-time ordering is deterministic but may not reflect user
intent. Decay and smoothing are transparent heuristics, not trained models.
Milestone 2B derives profiles only; Milestone 3A consumes them as described below.

## Personalized ranking (Milestone 3A)

Run all tests and the reproducible experiment from the project root:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe examples/ranking_experiment.py
```

The experiment uses the existing synthetic catalog and fixed timestamps/seed. It
prints the random baseline, neutral recommendations, a rebuilt profile after six
synthetic like/dislike sessions, a second profile with reversed interests,
focused recommendations, and a caller exclusion. IDs, titles, categories, score
components and reasons are printed. It writes no data and asserts that changed
interests change the first pick while focused constraints and exclusions hold.
Synthetic examples demonstrate mechanics, not statistically validated quality.
It also reconstructs the old smoothed affinity from the exact same evidence
totals, comparing old double-dampened and new single-dampened signals and rankings.
For example, one like changes the astronomy signal from `0.053254` to `0.230769`;
two likes change it from `0.140625` to `0.375000`. Cold start stays at zero.

### Separate opt-in interface

```python
from moodstream.catalog import load_catalog
from moodstream.events import load_events
from moodstream.profiles import build_profile
from moodstream.ranking import RankingWeights, recommend_personalized

catalog = load_catalog("fixtures/catalog.json")
profile = build_profile(catalog, load_events("events.jsonl"))
focused = recommend_personalized(
    catalog, profile, mode="focused", category_id="education", topic="astronomy",
    seed=42, batch_size=5, exclusions={("youtube", "demo-space-1")},
)
surprise = recommend_personalized(
    catalog, profile, mode="surprise", seed=42,
    weights=RankingWeights(surprise_exploration=0.4),
)
```

`category_id` selects a domain or any nested subcategory using the existing
`Catalog.descendants` traversal. Focused mode requires category and/or topic;
category descendants and trimmed, case-folded exact topic matching intersect,
matching baseline filtering semantics. Selection is a hard constraint regardless
of learned interests. Surprise accepts no selection filters and spans the catalog.
The existing `recommend(...)`, its CLI, signature, seeded random sample and
inclusion-probability scores are unchanged. No dependencies were added.

### Formula and score meanings

For each candidate, average `affinity.score * affinity.evidence_strength` over
unique topics to get `T`, and over assigned categories plus their unique ancestors
to get `C`. Missing profile labels are neutral. Both are in `[-1, 1]`. Likewise
average evidence strengths to get `Et` and `Ec` in `[0, 1]`.

With default topic/category weights `wt=0.65`, `wc=0.35`:

```text
P = (wt*T  + wc*C)  / (wt+wc)     # confidence-gated preference
E = (wt*Et + wc*Ec) / (wt+wc)     # mean evidence strength
N = 1 - E                        # unfamiliar-label exploration proxy
D = max similarity to an already selected video (0 for the first pick)
J = seeded uniform value in [0,1), drawn once per source/ID in sorted order
Z = wp + wn + wd + wj
final = (wp*P + wn*N - wd*D + wj*J) / Z
```

Defaults: `wp=1`, `wn=0.05` focused or `0.30` surprise, `wd=0.60`, `wj=0.001`.
All are exposed as fields of `RankingWeights`, along with `topic` and `category`.
Weights must be finite and non-negative; label weights and each mode's total
must be positive. Values can be zero to disable individual contributions.
Normalization uses configured weights, never per-pool min/max scaling, so sparse
pools do not amplify weak interests. Final utility is bounded to `[-1,1]`.

Each `PersonalizedRecommendation` contains the video, selection rank, final
`score`, typed `ScoreExplanation`, and a readable reason. Explanations expose raw
topic/category signals, each evidence strength, combined strength, novelty,
normalized preference/exploration/diversity/tie-break contributions, domain load,
and final score. The four normalized contributions sum to the final score.
These are heuristic ranking utilities, **not inclusion probabilities, predicted
likes or calibrated relevance probabilities**. Baseline probabilities remain
separately labeled in the experiment.

### Evidence, cold start and diversity

Profile derivation is unchanged: explicit feedback overrides passive signals
within the existing inferred attempt. Positive and negative raw affinity signs
carry through to ranking; dislikes are soft penalties, not content bans.
Multiplying raw affinity by evidence strength applies confidence dampening once.
One like's topic signal is `1 * (3/13)`, approximately `0.2308`; two likes yield
`0.3750`. Raw affinity stays at `1` for unanimous positive feedback while growing
evidence strength increases its ranking influence. No extra prior smoothing is
applied in the ranker. Counts, weighting, attempt aggregation and decay are unchanged.

A neutral profile yields `P=0`, `E=0`, and equal novelty for every candidate.
Initial choices therefore come from seeded tie-breaking, diversity and Surprise
domain balance, without invented interests. A positive cold-start utility comes
from exploration, not inferred affinity. Novelty means unfamiliar labels; it
does not guarantee a never-watched video.

Greedy selection recomputes `D` after each pick. Pairwise similarity is
`0.5*topic_Jaccard + 0.25*assigned_category_Jaccard + 0.25*root_domain_Jaccard`.
Taking the maximum discourages near-duplicates while allowing homogeneous focused
pools to fill. Jaccard is shared-label count divided by union-label count.

Surprise additionally defaults to balancing root domains: at each step, consider
only candidates with the lowest mean selected count across their root domains,
then maximize utility. A selected multi-domain video contributes `1/domain_count`
to each root's count. Exhausted domains naturally stop participating. This
scheduling constraint prevents a preferred domain monopolizing a batch when
alternatives exist. It may admit a negatively scored domain; caller selection
and exclusion rules remain stronger than this scheduling policy. Set
`balance_surprise_domains=False` to opt out. Exploration weights control novelty
independently of balancing; neither produces a long-term diversity guarantee.

Ranks reflect greedy selection order. Scores are evaluated at that step and may
not be globally descending, especially under domain scheduling. Exact ties fall
back to source/ID ordering. All label reductions are sorted; catalog video,
category and label row order does not change results with identical inputs, seed
and runtime. Ranking uses a local random generator, leaving global RNG state alone.

### Exclusions, sparse pools and limits

`exclusions` accepts a set of `(source, video_id)` tuples. Bare IDs are rejected;
excluding a YouTube ID does not exclude another source's same ID. The caller owns
the played/queued exclusion window and repetition policy. The ranker neither
reads playback history nor permanently excludes past viewing. Omit an identity
only when the caller's repetition policy permits it. Results are unique by
source/ID, and no filters or exclusions are relaxed to fill a batch. If fewer
than `batch_size` candidates remain (default five), raise `ValueError`, matching
the baseline's insufficient-pool behavior. A batch size must be a positive integer.

Assumptions: use a validated catalog and a profile derived for that taxonomy.
The profile's existing event join lacks source information and skips ambiguous
IDs; this milestone does not change that policy. Label evidence may generalize
across videos/sources, whereas exclusions always use exact source/ID identity.
Balancing root domains can overrepresent weak or disliked domains. Shared topics,
taxonomy depth, correlated viewing, stale profiles and user-configured extreme
weights can affect quality. Greedy selection is not globally optimal and the
small fixture has identical labels within each domain, limiting within-domain
experiments. No performance or real-world quality claim is made. Playback,
history navigation, YouTube integration and model training remain out of scope.

## Interactive experiment runner (Milestone 3B)

Start from the project root after the existing editable development install:

```powershell
.\.venv\Scripts\python.exe -m moodstream.experiment_cli --seed 42 --recent-window 10
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe examples/interactive_experiment_demo.py
```

Omitting `--seed` chooses and prints a new seed. The separate
`fixtures/experiment_catalog.json` contains 120 fictional videos: four root
domains, three subcategories per domain, ten videos per subcategory, and two
topics per subcategory. Each topic has five videos. Identities use the `fictional`
source and stable `exp-...` IDs. Durations vary from 180 seconds upward. An
experiment-only metadata wrapper reads `duration_seconds`; the core catalog,
Video, event, profile and ranking models/algorithms are unchanged. The original
24-video fixture is preserved.

Type `help` for all commands or `list` for category IDs and topics. Example:

```text
compare
select topic astronomy
recommend
queue
choose 1
feedback like
feedback complete
release
select topic jazz
recommend
choose 1
feedback dislike
feedback skip 10
release
profile
select surprise
compare
select category education
recommend
exit
```

`select category ID [TOPIC]` supports any taxonomy depth and optional intersecting
topic. `select topic TOPIC` focuses on an exact normalized topic. `select surprise`
removes focus filters. `recommend` defaults to personalized ranking;
`recommend random` selects the baseline instead. Each successful generation adds
five entries to a run-local queue. Use the numbers displayed by `queue` for
`choose NUMBER`; numbers shift as entries are consumed. Changing focus does not
discard an earlier queue: use `release` to explicitly release unselected entries.
Selection, comparisons, releasing entries and exiting create no feedback.

Choosing an entry explicitly starts a simulated attempt at position zero and
records `play_started`. Feedback is then recorded only when entered:

| Command | Effect |
| --- | --- |
| `feedback complete` | Close the active attempt at its full duration. |
| `feedback skip 10` (or `90`) | Close the active attempt at the entered percentage. |
| `feedback like` / `feedback dislike` | Add preference feedback without closing playback. |
| `feedback replay` | Record a replay request and explicitly start the same video as a distinct attempt at zero. |

Complete explicitly sets the position to the video's duration; skip requires a
finite percentage in `[0, 100]`. Like and dislike retain the last entered
position (initially zero), without implying completion. The replay request records
the old position and is followed by a fresh start at zero. A new `choose` also
records a new start. Each CLI run has one session ID independent of its many starts. Current event schemas
have no attempt ID or source field: start events delimit attempts under the
existing builder, and experiment catalogs must have unambiguous video IDs across
sources. Queues and exclusions still use `(source, video_id)` identities.

### Attempt lifecycle (Milestone 3B.1)

The runner tracks an active or closed attempt independently of preference scores.
`current` retains the latest closed attempt solely to associate timely explicit
feedback safely. The transition rules are:

| State | Input | Result |
| --- | --- | --- |
| No attempt or closed attempt | `choose N` | Write a start for the chosen entry; become active. |
| Active | `choose N` | Reject without changing the queue, state or event file. |
| Active | Complete / Skip | Write the entered terminal event; become completed / skipped. |
| Completed / Skipped / Replayed | Complete / Skip | Reject contradictory or repeated terminal events. |
| Active or latest closed attempt | Like / Dislike | Write explicit feedback; leave playback state unchanged. |
| Active or latest closed attempt | Replay | Write a request on the old attempt, then a fresh start for the same video; new attempt is active. |

Replay closes an active old attempt as replayed; an already completed/skipped old
attempt keeps its terminal state. Replay is an explicit repetition request, so
it can restart the same video despite fresh-recommendation exclusions. It does
not consume another queue entry and never writes an inferred skip or completion.
The unchanged profile builder attaches the request to the old attempt and the
fresh start to a new attempt. Its existing rule that explicit feedback overrides
passive signals, or otherwise the latest passive signal wins, still applies.
The new start alone contributes no positive preference evidence.

After completion/skip, like/dislike applies to that closed attempt until another
attempt starts. After a new choice or replay, feedback applies only to the new
current attempt; this CLI cannot target an older attempt by ID. A like/dislike
during playback leaves it active: explicitly complete or skip it before choosing
another video. Changing focus, releasing queued entries and exiting do not
silently terminate playback or fabricate a negative event. Restarting the CLI
does not restore an active/closed feedback target from previous sessions.

No event-schema change is needed for these serialized, latest-attempt-only
operations. The existing missing-attempt-ID limitation still prevents arbitrary
late feedback to older attempts, concurrent attempts and robust attribution of
externally interleaved logs. Legacy JSONL histories remain readable; validation
does not rewrite old contradictory sequences. Replay uses two append operations:
if the fresh-start write fails after the request is saved, the old attempt stays
closed and the error is surfaced. The log may then contain a request without a
start; no new viewing is inferred. There is no multi-event transaction guarantee.

### Comparison and repeat policy

`compare` is a preview; it does not queue either result or write events. Both
algorithms receive the same eligible candidate pool after focus filters and
source-qualified exclusions, the same five-item size, and the same displayed
seed. It prints identities, titles, topics, categories, score components where
available, and a table of selection/order differences. Random inclusion
probabilities and personalized ranking utilities are **not directly comparable**.

The default exclusion window covers the last ten explicitly selected videos,
all currently queued entries and the active attempt. `--recent-window N` configures
the number of selected occurrences retained; zero disables the historical window,
while queued/active entries remain excluded. Old selections expire as newer ones
arrive, so this is not a permanent watched-content ban. The profile still uses
full event history. If fewer than five candidates remain, generation fails
explicitly and preserves the queue; it never broadens focus or repeats excluded
videos. A five-video topic can exhaust after one queued batch; release the queue,
broaden selection or explicitly restart/reset the experiment as appropriate.

### Persistence and safe reset

Default storage is `.moodstream-experiment/events.jsonl`, separate from normal
user history and ignored by Git. Restarting loads that history and rebuilds the
profile and recent selections; each run gets a new session. Queued entries and
the active attempt are not persisted. Rankings are reproducible with the same
catalog, loaded feedback, selection, queue/recent exclusions, seed and runtime.
UUIDs and event timestamps are live metadata; they are not byte-for-byte
deterministic. Decay, if used outside this runner's defaults, depends on timestamps.

Use `--events PATH.jsonl` for another experiment file and `--catalog PATH` for a
compatible catalog with durations. Existing custom histories require typing
`USE` before loading/appending. The CLI refuses the normal root `events.jsonl`
path. Keep custom paths and archives out of Git; the default experiment directory
and `experiment-events*.jsonl` names are ignored.

`reset` displays the exact path and requires typing **RESET** at a separate
prompt. Cancellation changes nothing. Confirmation renames the history to a
unique sibling `*.reset-<uuid>.jsonl` archive, clears in-memory events, queue,
current selection attempt and recent exclusions, and returns the profile to
neutral. The Moodchart filter remains selected. A new active history file is
created only by the next explicitly recorded action. Archives are not loaded
automatically. No history is silently deleted or overwritten. EOF, Ctrl+C and
`exit` stop safely without adding terminal playback events.

`experiment.py` contains business state and persistence orchestration;
`experiment_cli.py` contains terminal parsing/display with injectable input/output.
The scripted demo drives the real CLI in a subprocess with temporary history,
checks the neutral-to-astronomy-positive/jazz-negative profile, and verifies a
changed Surprise ranking and continued Education focus. It records six entered
events: two starts, like/complete, and dislike/skip. Its commands are explicit
synthetic actions, not evidence of statistically validated recommendation quality.
This is a single-process local experiment: no concurrent-writer locking, real
player, Next/Previous navigation, source ingestion or trained models are added.
