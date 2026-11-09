import copy
import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from moodstream.catalog import Catalog, Category, Video, load_catalog
from moodstream.events import EventType, PlaybackEvent
from moodstream.profiles import Affinity, build_profile
from moodstream.ranking import RankingWeights, recommend_personalized
from moodstream.recommend import recommend


@pytest.fixture
def catalog():
    return load_catalog(Path(__file__).resolve().parents[1] / "fixtures/catalog.json")


def feedback(video, kind, index=0):
    return PlaybackEvent(f"e{index}", f"s{index}", video, EventType(kind),
                         datetime(2026, 11, 6, tzinfo=timezone.utc) + timedelta(seconds=index), 100, 100)


def identities(results):
    return [(r.video.source, r.video.id) for r in results]


def test_neutral_cold_start(catalog):
    profile = build_profile(catalog, [])
    result = recommend_personalized(catalog, profile, seed=42, mode="surprise")
    assert len(result) == 5
    assert all(r.explanation.preference_contribution == 0 for r in result)
    assert all(r.explanation.evidence_strength == 0 for r in result)
    assert all(r.explanation.novelty == 1 for r in result)


@pytest.mark.parametrize("kind,sign", [("explicit_like", 1), ("explicit_dislike", -1)])
def test_feedback_affects_topic_rank(catalog, kind, sign):
    profile = build_profile(catalog, [feedback("demo-space-1", kind)])
    weights = RankingWeights(focused_exploration=0, surprise_exploration=0,
                             diversity=0, balance_surprise_domains=False)
    result = recommend_personalized(catalog, profile, seed=42, mode="surprise",
                                     batch_size=24, weights=weights)
    space = [r for r in result if "astronomy" in r.video.topics]
    assert all(r.explanation.preference_contribution * sign > 0 for r in space)
    assert (result[0].video.category_ids == ("space",)) == (sign > 0)
    assert (result[-1].video.category_ids == ("space",)) == (sign < 0)


def test_explicit_overrides_passive_and_evidence_is_conservative(catalog):
    completion = feedback("demo-space-1", "play_completed")
    dislike = replace(feedback("demo-space-1", "explicit_dislike", 1), session_id="s0")
    profile = build_profile(catalog, [completion, dislike])
    result = recommend_personalized(catalog, profile, seed=1, category_id="education")
    expected = -(0.65 * (3 / 13) + 0.35 * (1 / 11)) / 1.651
    assert all(r.explanation.preference_contribution == pytest.approx(expected) for r in result)
    positive = build_profile(catalog, [feedback("demo-space-1", "explicit_like")])
    repeat = build_profile(catalog, [feedback("demo-space-1", "explicit_like", i) for i in range(2)])
    first = recommend_personalized(catalog, positive, seed=1, category_id="education")[0]
    second = recommend_personalized(catalog, repeat, seed=1, category_id="education")[0]
    assert first.explanation.topic_signal == pytest.approx(3 / 13)
    assert second.explanation.topic_signal == pytest.approx(6 / 16)
    assert 0 < first.explanation.preference_contribution < second.explanation.preference_contribution < 0.2


def test_strength_changes_effect_at_equal_affinity(catalog):
    profile = build_profile(catalog, [])
    low = replace(profile, topic_affinities={"astronomy": Affinity(score=0.5, evidence_strength=0.1)})
    high = replace(profile, topic_affinities={"astronomy": Affinity(score=0.5, evidence_strength=0.8)})
    args = dict(seed=2, category_id="education")
    first = recommend_personalized(catalog, low, **args)[0]
    second = recommend_personalized(catalog, high, **args)[0]
    assert first.explanation.topic_signal == pytest.approx(0.05)
    assert second.explanation.topic_signal == pytest.approx(0.4)
    assert second.explanation.preference_contribution > first.explanation.preference_contribution


@pytest.mark.parametrize("kinds,expected", [
    ([], 0), (["explicit_like"], 3 / 13),
    (["explicit_like", "explicit_like"], 6 / 16),
    (["explicit_like", "explicit_dislike"], 0),
])
def test_ranking_applies_confidence_once(catalog, kinds, expected):
    profile = build_profile(catalog, [feedback("demo-space-1", kind, i)
                                      for i, kind in enumerate(kinds)])
    result = recommend_personalized(catalog, profile, seed=42, category_id="education")
    for row in result:
        assert row.explanation.topic_signal == pytest.approx(expected)
        for category in ("education", "science", "space"):
            value = profile.category_affinities[category]
            effective = value.weighted_signal / (10 + value.evidence_mass)
            assert row.explanation.category_signal == pytest.approx(effective)
        assert -1 <= row.score <= 1


def test_category_affinity_alone_influences_ranking(catalog):
    profile = build_profile(catalog, [])
    profile = replace(profile, category_affinities={
        "education": Affinity(score=0.8, evidence_strength=0.8),
        "science": Affinity(score=0.8, evidence_strength=0.8),
        "space": Affinity(score=0.8, evidence_strength=0.8),
    })
    row = recommend_personalized(catalog, profile, seed=42, mode="surprise")[0]
    assert row.video.category_ids == ("space",)
    assert row.explanation.topic_signal == 0
    assert row.explanation.category_signal == pytest.approx(0.64)


@pytest.mark.parametrize("selection", [
    {"category_id": "education"}, {"category_id": "science"},
    {"category_id": "space"}, {"topic": " ASTRONOMY "},
    {"category_id": "education", "topic": "astronomy"},
])
def test_focused_filters_are_hard_constraints(catalog, selection):
    profile = build_profile(catalog, [feedback("demo-music-1", "explicit_like")])
    result = recommend_personalized(catalog, profile, seed=42, **selection)
    assert all(r.video.category_ids == ("space",) for r in result)
    # Compare eligibility against the unchanged baseline on a full five-candidate pool.
    pool = replace(catalog, videos=catalog.videos[6:11])
    assert set(identities(recommend(pool, seed=42, **selection))) == set(
        identities(recommend_personalized(pool, profile, seed=42, **selection)))


def test_surprise_exploration_and_domain_balance(catalog):
    profile = build_profile(catalog, [feedback("demo-space-1", "explicit_like", i) for i in range(100)])
    result = recommend_personalized(catalog, profile, seed=42, mode="surprise")
    assert len({r.video.category_ids for r in result[:4]}) == 4
    assert sum(r.video.category_ids == ("space",) for r in result) <= 2
    assert all(r.explanation.exploration_contribution >= 0 for r in result)
    no_explore = RankingWeights(surprise_exploration=0)
    off = recommend_personalized(catalog, profile, seed=42, mode="surprise", weights=no_explore)
    assert all(r.explanation.exploration_contribution == 0 for r in off)
    # Exploration is configurable and can change the first pick, not just its label.
    strong_explore = RankingWeights(surprise_exploration=10)
    on = recommend_personalized(catalog, profile, seed=42, mode="surprise", weights=strong_explore)
    assert off[0].video.category_ids == ("space",)
    assert on[0].video.category_ids != ("space",)


def test_topic_diversity_within_one_domain():
    catalog = Catalog((Category("root", "Root", None),), tuple(
        Video(f"v{i}", "youtube", str(i), ("root",), ("a" if i < 4 else "b",))
        for i in range(8)))
    profile = build_profile(catalog, [])
    result = recommend_personalized(catalog, profile, seed=42, category_id="root")
    assert result[0].video.topics != result[1].video.topics
    assert result[1].explanation.diversity_adjustment < 0


def test_determinism_order_and_input_purity(catalog):
    profile = build_profile(catalog, [feedback("demo-space-1", "explicit_like")])
    before = copy.deepcopy((catalog, profile))
    args = dict(seed=37, mode="surprise")
    result = recommend_personalized(catalog, profile, **args)
    reversed_catalog = Catalog(tuple(reversed(catalog.categories)), tuple(reversed(catalog.videos)))
    assert result == recommend_personalized(catalog, profile, **args)
    assert result == recommend_personalized(reversed_catalog, profile, **args)
    assert (catalog, profile) == before
    assert identities(result) != identities(recommend_personalized(catalog, profile, seed=38, mode="surprise"))
    assert len(set(identities(result))) == 5


def test_source_qualified_exclusions(catalog):
    other = replace(catalog.videos[0], source="other")
    catalog = replace(catalog, videos=catalog.videos + (other,))
    profile = build_profile(catalog, [])
    excluded = {("youtube", other.id), ("youtube", "demo-space-1")}
    result = recommend_personalized(catalog, profile, seed=42, mode="surprise",
                                     batch_size=23, exclusions=excluded)
    assert not set(identities(result)) & excluded
    assert ("other", other.id) in identities(result)
    assert len(set(identities(result))) == 23
    assert len(excluded) == 2


def test_exact_pool_small_batch_and_duplicate_catalog(catalog):
    profile = build_profile(catalog, [])
    only = replace(catalog, videos=catalog.videos[:5])
    assert len(recommend_personalized(only, profile, seed=42, category_id="music")) == 5
    assert len(recommend_personalized(only, profile, seed=42, topic="jazz", batch_size=1)) == 1
    duplicate = replace(only, videos=only.videos + (only.videos[0],))
    with pytest.raises(ValueError, match="Duplicate source/video ID"):
        recommend_personalized(duplicate, profile, seed=42, topic="jazz")


def test_multilabel_multidomain_order_is_deterministic(catalog):
    videos = tuple(replace(v, topics=("jazz", "astronomy"), category_ids=("music", "space"))
                   for v in catalog.videos)
    multi = replace(catalog, videos=videos)
    profile = build_profile(multi, [feedback("demo-space-1", "explicit_like")])
    changed = replace(multi, categories=tuple(reversed(multi.categories)), videos=tuple(
        replace(v, topics=tuple(reversed(v.topics)), category_ids=tuple(reversed(v.category_ids)))
        for v in reversed(multi.videos)))
    first = recommend_personalized(multi, profile, seed=42, mode="surprise")
    second = recommend_personalized(changed, profile, seed=42, mode="surprise")
    assert identities(first) == identities(second)
    assert [r.explanation for r in first] == [r.explanation for r in second]


@pytest.mark.parametrize("selection", [
    {"category_id": "music", "topic": "astronomy"}, {"topic": "unknown"},
    {"category_id": "education", "exclusions": {("youtube", "demo-space-1"), ("youtube", "demo-space-2")}},
    {"mode": "surprise", "batch_size": 25},
])
def test_insufficient_candidates(catalog, selection):
    with pytest.raises(ValueError, match="Need at least"):
        recommend_personalized(catalog, build_profile(catalog, []), seed=1, **selection)


@pytest.mark.parametrize("selection", [
    {}, {"mode": "invalid"}, {"mode": "surprise", "category_id": "education"},
    {"mode": "surprise", "topic": "astronomy"}, {"category_id": "missing"},
    {"topic": " "}, {"topic": "jazz", "batch_size": 0},
    {"topic": "jazz", "batch_size": True}, {"topic": "jazz", "exclusions": {"demo-music-1"}},
])
def test_invalid_requests(catalog, selection):
    with pytest.raises(ValueError):
        recommend_personalized(catalog, build_profile(catalog, []), seed=1, **selection)


@pytest.mark.parametrize("settings", [
    {"topic": 0, "category": 0}, {"diversity": -1}, {"tie_break": float("nan")},
    {"preference": True}, {"balance_surprise_domains": "yes"},
    {"preference": 0, "focused_exploration": 0, "diversity": 0, "tie_break": 0},
])
def test_invalid_weights(settings):
    with pytest.raises(ValueError):
        RankingWeights(**settings)


def test_explanations_are_stable_additive_and_bounded(catalog):
    profile = build_profile(catalog, [feedback("demo-music-1", "explicit_dislike")])
    results = recommend_personalized(catalog, profile, seed=42, mode="surprise", batch_size=24)
    for rank, row in enumerate(results, 1):
        e = row.explanation
        assert row.rank == rank
        assert row.score == e.final_score
        assert -1 <= row.score <= 1
        assert row.score == pytest.approx(sum((e.preference_contribution, e.exploration_contribution,
                                               e.diversity_adjustment, e.tie_break_contribution)))
        assert 0 <= e.evidence_strength <= 1
        assert e.novelty == 1 - e.evidence_strength
        assert "evidence=" in row.reason and "domain_balance=on" in row.reason
    assert results == recommend_personalized(catalog, profile, seed=42, mode="surprise", batch_size=24)


def test_baseline_unchanged_and_rng_isolation(catalog):
    original = recommend(catalog, seed=42, surprise=True)
    expected = random.Random(42).sample(sorted(catalog.videos, key=lambda v: (v.source, v.id)), 5)
    assert [r.video for r in original] == expected
    assert all(r.score == 5 / len(catalog.videos) for r in original)
    state = random.getstate()
    recommend_personalized(catalog, build_profile(catalog, []), seed=42, mode="surprise")
    assert random.getstate() == state
    assert recommend(catalog, seed=42, surprise=True) == original
