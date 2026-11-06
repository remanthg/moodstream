# MoodStream

Local Python foundations for an explainable video recommendation engine.
Requires Python 3.11+. No runtime dependencies, paid services, LLMs or network
calls. This repository currently implements **step 1 only** of Recommendation
Engine V0; it does not yet implement personalized recommendations.

## Implementation plan

1. **Implemented:** validated JSON catalog, nested categories, topic filtering,
   explicit Surprise Me, seeded random baseline and JSON selection records.
2. **Next:** simulated play/skip/completion/replay events, event persistence and
   an explainable preference profile with documented signal weights.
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
