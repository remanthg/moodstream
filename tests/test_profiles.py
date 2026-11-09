import copy
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from moodstream.catalog import Catalog, Category, Video
from moodstream.events import EventType, PlaybackEvent, append_event
from moodstream.profiles import ProfileConfig, build_profile
from moodstream.profiles_cli import main


@pytest.fixture
def catalog():
    return Catalog((Category("education", "Education", None),
                    Category("space", "Space", "education")),
                   (Video("v1", "youtube", "Space", ("space",), ("astronomy",)),
                    Video("v2", "youtube", "Other", ("space",), ("history",))))


def event(kind="play_started", *, index=0, position=0, video="v1", session="s1", duration=100):
    return PlaybackEvent(f"e{index:03}", session, video, EventType(kind),
                         datetime(2026, 11, 6, tzinfo=timezone.utc) + timedelta(seconds=index),
                         position, duration)


def affinity(catalog, events, **kwargs):
    return build_profile(catalog, events, **kwargs).topic_affinities["astronomy"]


def test_cold_start_and_start_only(catalog):
    profile = build_profile(catalog, [])
    assert profile.schema_version == "2"
    assert profile.derived_at is None
    for value in (*profile.topic_affinities.values(), *profile.category_affinities.values()):
        assert value.score == value.evidence_count == value.evidence_strength == 0
    assert affinity(catalog, [event()]).score == 0


@pytest.mark.parametrize("kind,position,sign", [
    ("skip_pressed", 10, -1), ("skip_pressed", 90, -1),
    ("play_completed", 100, 1), ("replay_requested", 0, 1),
    ("explicit_like", 0, 1), ("explicit_dislike", 0, -1),
])
def test_distinct_signals(catalog, kind, position, sign):
    result = affinity(catalog, [event(kind, position=position)])
    assert result.score * sign > 0
    assert result.evidence_count == 1
    assert result.evidence_strength < 0.25


def test_graded_ratios_and_explicit_weight(catalog):
    early = affinity(catalog, [event("skip_pressed", position=10)])
    late = affinity(catalog, [event("skip_pressed", position=90)])
    assert early.score < late.score < 0
    assert early.score == pytest.approx(-0.9)
    assert early.score * early.evidence_strength == pytest.approx(-0.9 / 11)
    full = affinity(catalog, [event("play_completed", position=100)])
    partial = affinity(catalog, [event("play_completed", position=40)])
    assert 0 < partial.score < full.score
    like = affinity(catalog, [event("explicit_like")])
    assert like.score == full.score == 1
    assert like.score * like.evidence_strength > full.score * full.evidence_strength


def test_no_double_count_and_last_explicit_wins(catalog):
    events = [event(), event("play_completed", index=1, position=100),
              event("replay_requested", index=2), event("explicit_like", index=3),
              event("explicit_dislike", index=4)]
    profile = build_profile(catalog, events)
    assert len(profile.attempts) == 1
    assert profile.attempts[0].signal_event_id == "e004"
    assert profile.topic_affinities["astronomy"].evidence_count == 1
    value = profile.topic_affinities["astronomy"]
    assert value.score == -1
    assert value.score * value.evidence_strength == pytest.approx(-3 / 13)


def test_last_passive_wins_and_zero_duration(catalog):
    events = [event(), event("play_completed", index=1, position=100),
              event("skip_pressed", index=2, position=10)]
    assert affinity(catalog, events).score < 0
    assert affinity(catalog, [event("play_completed", duration=0)]).evidence_count == 0


def test_repeated_views_interleaved_videos_and_sessions(catalog):
    events = [event(), event(index=1, video="v2"),
              event("play_completed", index=2, position=100),
              event(index=3), event("play_completed", index=4, position=100),
              event("explicit_like", index=5, video="v2"),
              event("explicit_like", index=6, session="s2")]
    profile = build_profile(catalog, events)
    assert len(profile.attempts) == 4
    assert profile.topic_affinities["astronomy"].evidence_count == 3
    assert profile.topic_affinities["history"].evidence_count == 1
    two = affinity(catalog, events[:5])
    assert two.evidence_strength == pytest.approx(2 / 12)


def test_orphans_group_until_start(catalog):
    profile = build_profile(catalog, [event("skip_pressed", position=10),
                                     event("explicit_like", index=1), event(index=2)])
    assert len(profile.attempts) == 2
    assert profile.attempts[0].inferred_start
    assert not profile.attempts[1].inferred_start
    assert profile.topic_affinities["astronomy"].evidence_count == 1


def test_duplicates_and_conflicts(catalog):
    value = event("explicit_like")
    result = build_profile(catalog, [value, value])
    assert result.duplicate_count == 1
    assert result.topic_affinities == build_profile(catalog, [value]).topic_affinities
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        build_profile(catalog, [value, replace(value, video_id="v2")])


def test_unknown_and_ambiguous_ids(catalog):
    profile = build_profile(catalog, [event("explicit_like", video="missing")])
    assert profile.ignored_event_ids == {"e000": "unknown video ID"}
    assert profile.topic_affinities["astronomy"].score == 0
    ambiguous = replace(catalog, videos=catalog.videos + (replace(catalog.videos[0], source="other"),))
    assert build_profile(ambiguous, [event("explicit_like")]).ignored_event_ids == {"e000": "ambiguous video ID"}


def test_deterministic_order_and_no_mutation(catalog):
    events = [event(), event("explicit_like", index=1), event("explicit_dislike", index=2)]
    original = copy.deepcopy((catalog, events))
    result = build_profile(catalog, events)
    assert result == build_profile(catalog, reversed(events))
    assert (catalog, events) == original
    assert result.derived_at == "2026-11-06T00:00:02Z"
    # Tied times resolve lexically by event ID, regardless of input order.
    tied = [replace(e, timestamp=events[0].timestamp) for e in events]
    assert build_profile(catalog, tied) == build_profile(catalog, reversed(tied))


def test_decay_smoothing_and_category_sharing(catalog):
    value = event("explicit_like")
    profile = build_profile(catalog, [value], config=ProfileConfig(half_life_days=1),
                            as_of=value.timestamp + timedelta(days=1))
    assert profile.topic_affinities["astronomy"].evidence_mass == 1.5
    assert profile.topic_affinities["astronomy"].evidence_count == 1
    assert profile.category_affinities["space"].evidence_mass == 0.75
    assert profile.category_affinities["education"].evidence_mass == 0.75
    assert profile.attempts[0].decay_factor == 0.5
    cautious = affinity(catalog, [value], config=ProfileConfig(prior_strength=100))
    ordinary = affinity(catalog, [value])
    assert cautious.score == ordinary.score == 1
    assert cautious.evidence_strength < ordinary.evidence_strength
    assert cautious.score * cautious.evidence_strength < ordinary.score * ordinary.evidence_strength
    with pytest.raises(ValueError, match="precede"):
        build_profile(catalog, [value], as_of=value.timestamp - timedelta(days=1))
    with pytest.raises(ValueError, match="timezone"):
        build_profile(catalog, [], as_of=datetime(2026, 1, 1))


@pytest.mark.parametrize("settings", [{"prior_strength": 0}, {"explicit_weight": -1},
                                      {"half_life_days": float("nan")}, {"skip_weight": True}])
def test_invalid_configuration(settings):
    with pytest.raises(ValueError):
        ProfileConfig(**settings)


def test_cli_build_summary_and_export(tmp_path, catalog, monkeypatch, capsys):
    catalog_path = tmp_path / "catalog.json"
    from dataclasses import asdict
    catalog_path.write_text(json.dumps(asdict(catalog)), encoding="utf-8")
    events_path = tmp_path / "events.jsonl"
    append_event(events_path, event("explicit_like"))
    output = tmp_path / "profile.json"
    args = ["profile", "build", "--catalog", str(catalog_path), "--events", str(events_path),
            "--output", str(output)]
    monkeypatch.setattr("sys.argv", args)
    main()
    assert json.loads(capsys.readouterr().out) == json.loads(output.read_text())
    args[1] = "summary"
    main()
    assert "astronomy: raw_affinity=+1.0000, evidence=1, strength=0.2308, effective=+0.2308" in capsys.readouterr().out


@pytest.mark.parametrize("kinds,signal,mass,count", [
    ([], 0, 0, 0),
    (["explicit_like"], 3, 3, 1),
    (["explicit_like", "explicit_like"], 6, 6, 2),
    (["explicit_like", "explicit_dislike"], 0, 6, 2),
    (["explicit_like", "explicit_like", "explicit_dislike"], 3, 9, 3),
])
def test_raw_affinity_and_single_confidence_application(catalog, kinds, signal, mass, count):
    events = [replace(event(kind, index=i), session_id=f"session-{i}")
              for i, kind in enumerate(kinds)]
    profile = build_profile(catalog, events)
    value = profile.topic_affinities["astronomy"]
    assert value.weighted_signal == signal
    assert value.evidence_mass == mass
    assert value.evidence_count == count
    assert value.score == pytest.approx(signal / mass if mass else 0)
    assert value.evidence_strength == pytest.approx(mass / (10 + mass))
    assert value.score * value.evidence_strength == pytest.approx(signal / (10 + mass))
    if signal:
        old_ranking_signal = signal * mass / (10 + mass) ** 2
        assert abs(value.score * value.evidence_strength) > abs(old_ranking_signal)
    for label in (*profile.topic_affinities.values(), *profile.category_affinities.values()):
        assert -1 <= label.score <= 1
        assert 0 <= label.evidence_strength <= 1
        if not label.evidence_mass:
            assert label.score == label.evidence_strength == 0


def test_decay_changes_strength_not_unanimous_raw_affinity(catalog):
    value = event("explicit_like")
    normal = affinity(catalog, [value])
    decayed = affinity(catalog, [value], config=ProfileConfig(half_life_days=1),
                       as_of=value.timestamp + timedelta(days=1))
    assert normal.score == decayed.score == 1
    assert decayed.weighted_signal == decayed.evidence_mass == 1.5
    assert decayed.score * decayed.evidence_strength == pytest.approx(1.5 / 11.5)
