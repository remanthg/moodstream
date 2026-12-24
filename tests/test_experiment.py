import itertools
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from moodstream.events import EventType, load_events
from moodstream.experiment import AttemptState, Experiment, load_experiment_catalog
from moodstream.experiment_cli import main, run_loop
from moodstream.profiles import build_profile
from moodstream.ranking import recommend_personalized
from moodstream.recommend import recommend


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/experiment_catalog.json"


@pytest.fixture
def data():
    return load_experiment_catalog(FIXTURE)


@pytest.fixture
def experiment(data, tmp_path):
    numbers = itertools.count()
    return Experiment(data, tmp_path / "experiment-events.jsonl", seed=42,
                      clock=lambda: datetime(2026, 11, 9, tzinfo=timezone.utc),
                      new_id=lambda: f"id-{next(numbers):04}")


def ids(rows):
    return [(row.video.source, row.video.id) for row in rows]


def test_expanded_catalog(data):
    assert len(data.catalog.videos) == 120
    roots = {c.id for c in data.catalog.categories if c.parent_id is None}
    assert roots == {"entertainment", "education", "lifestyle", "discovery"}
    for category in data.catalog.categories:
        if category.parent_id:
            videos = [v for v in data.catalog.videos if category.id in v.category_ids]
            assert len(videos) >= 10
            assert len({t for v in videos for t in v.topics}) >= 2
    assert len(data.durations) == 120
    assert len(set(data.durations.values())) > 10


@pytest.mark.parametrize("selection", [
    {"category_id": "education"}, {"category_id": "astronomy"},
    {"topic": " ASTRONOMY "}, {"category_id": "education", "topic": "cosmology"},
])
def test_selection(experiment, selection):
    experiment.select(**selection)
    rows = experiment.generate()
    assert len(rows) == 5
    closure = experiment.data.catalog.descendants(selection.get("category_id", "education"))
    assert all(closure.intersection(r.video.category_ids) for r in rows)
    if "topic" in selection:
        assert all(selection["topic"].strip().casefold() in r.video.topics for r in rows)


def test_surprise_cold_start_and_no_implicit_feedback(experiment):
    before = experiment.profile
    experiment.select(surprise=True)
    rows = experiment.generate()
    assert len({r.video.category_ids for r in rows}) >= 4
    assert all(r.explanation.preference_contribution == 0 for r in rows)
    assert experiment.events == []
    assert not experiment.events_path.exists()
    experiment.release_queue()
    assert experiment.profile == before


@pytest.mark.parametrize("action,percent,kind,fraction", [
    ("complete", None, EventType.PLAY_COMPLETED, 1),
    ("skip", 10, EventType.SKIP_PRESSED, 0.1),
    ("skip", 90, EventType.SKIP_PRESSED, 0.9),
    ("replay", None, EventType.REPLAY_REQUESTED, 0),
    ("like", None, EventType.EXPLICIT_LIKE, 0),
    ("dislike", None, EventType.EXPLICIT_DISLIKE, 0),
])
def test_feedback_recording(experiment, action, percent, kind, fraction):
    experiment.generate()
    start = experiment.choose(1)
    result = experiment.feedback(action, percent)
    assert result.event_type == kind
    assert result.session_id == start.session_id == experiment.session_id
    assert result.recommendation_batch_id == start.recommendation_batch_id
    assert result.playback_position_seconds == pytest.approx(fraction * result.video_duration_seconds)
    assert result.timestamp > start.timestamp
    assert len(load_events(experiment.events_path)) == (3 if action == "replay" else 2)
    assert len(experiment.profile.attempts) == (2 if action == "replay" else 1)


def test_multiple_attempts_one_session_and_no_navigation_dislike(experiment):
    experiment.generate()
    first = experiment.choose(1)
    experiment.feedback("like")
    experiment.feedback("skip", 10)
    second = experiment.choose(1)
    assert first.session_id == second.session_id
    assert first.event_id != second.event_id
    assert [e.event_type for e in experiment.events] == [
        EventType.PLAY_STARTED, EventType.EXPLICIT_LIKE, EventType.SKIP_PRESSED, EventType.PLAY_STARTED]
    assert len(experiment.profile.attempts) == 2


def test_profile_rebuild_and_recommendation_change(experiment):
    before = experiment.compare().personalized
    experiment.select(topic="astronomy")
    experiment.generate()
    experiment.choose(1)
    experiment.feedback("like")
    experiment.feedback("complete")
    experiment.release_queue()
    experiment.select(topic="jazz")
    experiment.generate()
    experiment.choose(1)
    experiment.feedback("dislike")
    experiment.release_queue()
    profile = experiment.profile
    assert profile.topic_affinities["astronomy"].score == 1
    assert profile.topic_affinities["astronomy"].evidence_count == 1
    assert profile.topic_affinities["jazz"].score == -1
    experiment.select(surprise=True)
    after = experiment.compare().personalized
    assert ids(before) != ids(after)
    assert after[0].video.topics == ("astronomy",)
    experiment.select(category_id="education")
    assert all(r.video.category_ids[0] in experiment.data.catalog.descendants("education")
               for r in experiment.generate())


def test_comparison_same_pool_seed_size_and_exclusions(experiment):
    experiment.select(category_id="education")
    experiment.generate()
    excluded = experiment.exclusions
    comparison = experiment.compare()
    assert comparison.eligible_count == 25
    assert comparison.exclusions == excluded
    eligible = replace(experiment.data.catalog, videos=tuple(
        v for v in experiment.data.catalog.videos
        if v.category_ids[0] in {"astronomy", "history", "technology"}
        and (v.source, v.id) not in excluded))
    assert list(comparison.random) == recommend(eligible, seed=42, category_id="education")
    assert list(comparison.personalized) == recommend_personalized(
        eligible, experiment.profile, seed=42, category_id="education")
    assert all(r.score == 5 / 25 for r in comparison.random)
    assert not excluded.intersection(ids(comparison.random) + ids(comparison.personalized))
    assert len(experiment.queue) == 5  # comparison is a preview
    assert experiment.events == []


def test_queued_and_recent_avoidance(experiment):
    first = experiment.generate()
    selected = experiment.choose(1)
    second = experiment.generate()
    assert not set(ids(first)).intersection(ids(second))
    experiment.release_queue()
    comparison = experiment.compare()
    identity = next((v.source, v.id) for v in experiment.data.catalog.videos if v.id == selected.video_id)
    assert identity in comparison.exclusions


def test_recent_window_expires_and_persists(data, tmp_path):
    path = tmp_path / "experiment.jsonl"
    experiment = Experiment(data, path, seed=42, recent_window=1)
    experiment.generate()
    first = experiment.choose(1)
    experiment.feedback("complete")
    second = experiment.choose(1)
    experiment.release_queue()
    assert ("fictional", first.video_id) not in experiment.exclusions
    assert ("fictional", second.video_id) in experiment.exclusions
    restarted = Experiment(data, path, seed=42, recent_window=1)
    assert restarted.events == experiment.events
    assert restarted.profile == experiment.profile
    assert restarted.session_id != experiment.session_id
    assert restarted.exclusions == experiment.exclusions


def test_sparse_pool_no_filter_relaxation_or_queue_mutation(experiment):
    experiment.select(topic="astronomy")
    experiment.generate()
    before = list(experiment.queue)
    with pytest.raises(ValueError, match="Need at least 5 eligible videos; found 0"):
        experiment.generate()
    assert experiment.queue == before
    assert experiment.events == []


def test_reset_cancel_and_archive(experiment):
    experiment.generate()
    experiment.choose(1)
    experiment.feedback("like")
    old = experiment.events_path.read_bytes()
    with pytest.raises(ValueError, match="cancelled"):
        experiment.reset("yes")
    assert experiment.events_path.read_bytes() == old
    archive = experiment.reset("RESET")
    assert archive.read_bytes() == old
    assert not experiment.events_path.exists()
    assert not experiment.events and not experiment.queue and not experiment.exclusions
    assert experiment.current is None
    assert all(v.evidence_strength == 0 for v in experiment.profile.topic_affinities.values())
    assert experiment.reset("RESET") is None


@pytest.mark.parametrize("action,percent", [("skip", -1), ("skip", 101), ("skip", float("nan")),
                                           ("skip", None), ("like", 50), ("bad", None)])
def test_invalid_feedback_no_write(experiment, action, percent):
    experiment.generate()
    experiment.choose(1)
    before = experiment.events_path.read_bytes()
    with pytest.raises(ValueError):
        experiment.feedback(action, percent)
    assert experiment.events_path.read_bytes() == before


def test_invalid_actions_no_events(experiment):
    for operation in (lambda: experiment.choose(1), lambda: experiment.feedback("like"),
                      lambda: experiment.select(category_id="missing"),
                      lambda: experiment.select(topic="missing"),
                      lambda: experiment.select(surprise=True, topic="jazz"),
                      lambda: experiment.generate("bad")):
        with pytest.raises(ValueError):
            operation()
    assert experiment.events == []
    assert not experiment.events_path.exists()


def test_reproducibility(data, tmp_path):
    first = Experiment(data, tmp_path / "one.jsonl", seed=7)
    second = Experiment(data, tmp_path / "two.jsonl", seed=7)
    assert first.compare() == second.compare()
    assert first.generate() == second.generate()
    for run in (first, second):
        run.choose(1)
        run.feedback("like")
        run.release_queue()
    assert first.compare() == second.compare()


def test_invalid_catalog_metadata_and_ambiguous_ids(tmp_path):
    data = json.loads(FIXTURE.read_text())
    path = tmp_path / "catalog.json"
    data["videos"][0]["duration_seconds"] = -1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="duration"):
        load_experiment_catalog(path)
    data["videos"][0]["duration_seconds"] = 100
    data["videos"].append({**data["videos"][0], "source": "other"})
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="unambiguous"):
        load_experiment_catalog(path)


def test_cli_script_invalid_input_eof_and_safe_reset(experiment):
    commands = iter(["oops", "choose bad", "feedback skip 10", "select category astronomy",
                     "recommend", "choose 1", "feedback like", "profile", "release",
                     "compare", "reset", "no", "reset", "RESET", "exit"])
    output = []
    run_loop(experiment, read=lambda _: next(commands), write=output.append)
    text = "\n".join(output)
    assert "Error:" in text and "raw_affinity=+1.0000" in text
    assert "not directly comparable" in text and "ORDER fictional:" in text
    assert "Reset cancelled" in text and "Reset complete" in text
    assert "Goodbye" in text
    assert not experiment.events_path.exists()
    def eof(_):
        raise EOFError
    run_loop(experiment, read=eof, write=output.append)
    assert "Input ended." in output


def test_cli_refuses_normal_event_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "events.jsonl"
    path.write_text("preserve me")
    monkeypatch.setattr("sys.argv", ["experiment", "--events", str(path)])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert path.read_text() == "preserve me"


def test_cli_custom_history_confirmation(tmp_path, monkeypatch):
    path = tmp_path / "custom.jsonl"
    path.write_text("")
    monkeypatch.setattr("sys.argv", ["experiment", "--catalog", str(FIXTURE), "--events", str(path)])
    monkeypatch.setattr("builtins.input", lambda _: "cancel")
    main()
    assert path.read_bytes() == b""


def test_cannot_choose_over_active_attempt(experiment):
    experiment.generate()
    experiment.choose(1)
    current = experiment.current
    queue = list(experiment.queue)
    before = experiment.events_path.read_bytes()
    with pytest.raises(ValueError, match="attempt is active"):
        experiment.choose(1)
    assert experiment.current is current
    assert current.state == AttemptState.ACTIVE
    assert experiment.queue == queue
    assert experiment.events_path.read_bytes() == before
    experiment.feedback("skip", 25)
    experiment.choose(1)
    assert experiment.current.start_event_id != current.start_event_id


@pytest.mark.parametrize("first,second", [
    ("complete", "skip"), ("skip", "complete"),
    ("complete", "complete"), ("skip", "skip"),
])
def test_terminal_actions_cannot_follow_terminal_actions(experiment, first, second):
    experiment.generate()
    experiment.choose(1)
    experiment.feedback(first, 25 if first == "skip" else None)
    before = experiment.events_path.read_bytes()
    state = experiment.current.state
    position = experiment.current.position
    with pytest.raises(ValueError, match="already"):
        experiment.feedback(second, 50 if second == "skip" else None)
    assert experiment.current.state == state
    assert experiment.current.position == position
    assert experiment.events_path.read_bytes() == before


@pytest.mark.parametrize("action", ["like", "dislike"])
def test_explicit_feedback_during_playback_is_not_terminal(experiment, action):
    experiment.generate()
    start = experiment.choose(1)
    experiment.feedback(action)
    assert experiment.current.start_event_id == start.event_id
    assert experiment.current.state == AttemptState.ACTIVE
    with pytest.raises(ValueError, match="active"):
        experiment.choose(1)
    experiment.feedback("complete")
    assert experiment.current.state == AttemptState.COMPLETED
    assert len(experiment.profile.attempts) == 1


@pytest.mark.parametrize("terminal", ["complete", "skip"])
@pytest.mark.parametrize("explicit", ["like", "dislike"])
def test_post_terminal_feedback_targets_last_closed_attempt(experiment, terminal, explicit):
    experiment.generate()
    start = experiment.choose(1)
    experiment.feedback(terminal, 10 if terminal == "skip" else None)
    state = experiment.current.state
    rating = experiment.feedback(explicit)
    assert experiment.current.state == state
    assert experiment.current.start_event_id == start.event_id
    attempt = experiment.profile.attempts[0]
    assert attempt.attempt_id == start.event_id
    assert attempt.signal_event_id == rating.event_id
    assert len(experiment.profile.attempts) == 1
    experiment.choose(1)
    new_rating = experiment.feedback("like")
    attempts = experiment.profile.attempts
    assert rating.event_id in attempts[0].event_ids
    assert new_rating.event_id in attempts[1].event_ids
    assert new_rating.event_id not in attempts[0].event_ids


@pytest.mark.parametrize("terminal", [None, "complete", "skip"])
def test_replay_creates_distinct_attempt(experiment, terminal):
    experiment.generate()
    first = experiment.choose(1)
    old_attempt = experiment.current
    if terminal:
        experiment.feedback(terminal, 40 if terminal == "skip" else None)
    queue = list(experiment.queue)
    request = experiment.feedback("replay")
    new_attempt = experiment.current
    assert old_attempt.state != AttemptState.ACTIVE
    assert new_attempt is not old_attempt
    assert new_attempt.state == AttemptState.ACTIVE
    assert new_attempt.position == 0
    assert new_attempt.start_event_id != first.event_id
    assert experiment.queue == queue
    restarted = experiment.events[-1]
    assert restarted.event_type == EventType.PLAY_STARTED
    assert restarted.video_id == request.video_id == first.video_id
    assert restarted.session_id == request.session_id == first.session_id
    assert restarted.timestamp > request.timestamp
    before_feedback = experiment.profile
    assert len(before_feedback.attempts) == 2
    assert request.event_id in before_feedback.attempts[0].event_ids
    assert before_feedback.attempts[1].signal_event_id is None
    experiment.feedback("complete")
    assert experiment.current.state == AttemptState.COMPLETED
    assert len(experiment.profile.attempts) == 2


def test_profile_reconstruction_for_replayed_video(experiment):
    experiment.generate()
    first = experiment.choose(1)
    experiment.feedback("complete")
    positive = experiment.feedback("like")
    request = experiment.feedback("replay")
    second_start = experiment.current.start_event_id
    negative = experiment.feedback("dislike")
    experiment.feedback("complete")
    loaded = load_events(experiment.events_path)
    profile = build_profile(experiment.data.catalog, loaded)
    assert profile == experiment.profile
    assert len(profile.attempts) == 2
    first_attempt, second_attempt = profile.attempts
    assert first_attempt.attempt_id == first.event_id
    assert second_attempt.attempt_id == second_start
    assert first_attempt.signal_event_id == positive.event_id
    assert request.event_id in first_attempt.event_ids
    assert second_attempt.signal_event_id == negative.event_id
    video = experiment.current.queued.video
    for topic in video.topics:
        value = profile.topic_affinities[topic]
        assert value.evidence_count == 2
        assert value.evidence_mass == 6
        assert value.score == value.weighted_signal == 0
        assert value.evidence_strength == 6 / 16


def test_fresh_recommendation_can_start_same_video_after_closed_attempt(data, tmp_path):
    experiment = Experiment(data, tmp_path / "repeat.jsonl", seed=42, recent_window=0)
    experiment.select(topic="astronomy")
    experiment.generate()
    first = experiment.choose(1)
    experiment.feedback("complete")
    experiment.release_queue()
    experiment.generate()
    second = experiment.choose(1)
    assert second.video_id == first.video_id
    assert second.event_id != first.event_id
    assert len(experiment.profile.attempts) == 2


def test_replay_start_failure_leaves_old_attempt_closed(experiment, monkeypatch):
    import moodstream.experiment as module

    experiment.generate()
    experiment.choose(1)
    append = module.append_event
    def fail_start(path, event):
        if event.event_type == EventType.PLAY_STARTED:
            raise OSError("simulated disk failure")
        append(path, event)
    monkeypatch.setattr(module, "append_event", fail_start)
    with pytest.raises(OSError, match="disk failure"):
        experiment.feedback("replay")
    assert experiment.current.state == AttemptState.REPLAYED
    assert experiment.events[-1].event_type == EventType.REPLAY_REQUESTED
    assert load_events(experiment.events_path) == experiment.events
    with pytest.raises(ValueError, match="already replayed"):
        experiment.feedback("skip", 10)


def test_cli_reports_state_and_new_replay_attempt(experiment):
    commands = iter(["recommend", "choose 1", "feedback like", "choose 1",
                     "feedback complete", "feedback skip 10", "feedback like",
                     "feedback replay", "feedback complete", "choose 1", "exit"])
    output = []
    run_loop(experiment, read=lambda _: next(commands), write=output.append)
    text = "\n".join(output)
    assert "An attempt is active" in text
    assert "already completed" in text
    assert "Replay started a distinct attempt" in text
    assert "Attempt state: active" in text
    assert "Attempt state: completed" in text
