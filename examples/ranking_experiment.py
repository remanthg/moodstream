"""Reproducible synthetic comparison; not a validation of real-world quality."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from moodstream.catalog import load_catalog
from moodstream.events import EventType, PlaybackEvent
from moodstream.profiles import Affinity, UserPreferenceProfile, build_profile
from moodstream.ranking import PersonalizedRecommendation, recommend_personalized
from moodstream.recommend import recommend


def synthetic_feedback(liked: str, disliked: str) -> list[PlaybackEvent]:
    """Six independent simulated sessions; no files, player or network involved."""
    start = datetime(2026, 11, 6, tzinfo=timezone.utc)
    events = []
    for attempt in range(6):
        for offset, (video, kind) in enumerate(((liked, EventType.EXPLICIT_LIKE),
                                               (disliked, EventType.EXPLICIT_DISLIKE))):
            index = 2 * attempt + offset
            events.append(PlaybackEvent(f"event-{index:02}", f"session-{attempt}", video,
                                        kind, start + timedelta(seconds=index), 50, 100))
    return events


def show(title: str, rows: list[PersonalizedRecommendation]) -> None:
    print("\n" + title)
    for row in rows:
        video = row.video
        e = row.explanation
        print(f"{row.rank}. {video.source}:{video.id} | {video.title} | {','.join(video.category_ids)} | score={row.score:+.6f}")
        print(f"   topic_signal={e.topic_signal:+.6f}; category_signal={e.category_signal:+.6f}; {row.reason}")


def legacy_profile(profile: UserPreferenceProfile) -> UserPreferenceProfile:
    """Experiment only: reconstruct old smoothed scores from identical totals.

    Running these through the unchanged ranker demonstrates old double damping.
    This does not convert or persist production profile snapshots.
    """
    def old_scores(values: dict[str, Affinity]) -> dict[str, Affinity]:
        return {label: replace(value, score=value.weighted_signal /
                               (profile.config.prior_strength + value.evidence_mass))
                for label, value in values.items()}

    return replace(profile, schema_version="1",
                   topic_affinities=old_scores(profile.topic_affinities),
                   category_affinities=old_scores(profile.category_affinities))


def main() -> None:
    catalog = load_catalog(Path(__file__).resolve().parents[1] / "fixtures/catalog.json")
    neutral = build_profile(catalog, [])
    learned = build_profile(catalog, synthetic_feedback("demo-space-1", "demo-music-1"))
    switched = build_profile(catalog, synthetic_feedback("demo-music-1", "demo-space-1"))
    print("SYNTHETIC DEMONSTRATION ONLY; no claim of statistically validated quality.")
    history = synthetic_feedback("demo-space-1", "demo-music-1")
    contradictory = [history[0], replace(history[2], event_type=EventType.EXPLICIT_DISLIKE)]
    print("\nSAME EVENTS/CATALOG: ASTRONOMY EFFECTIVE SIGNAL, OLD VS NEW")
    for label, events in (("neutral", []), ("one like", history[:1]),
                          ("two likes", [history[0], history[2]]),
                          ("contradictory", contradictory), ("six likes", history)):
        profile = build_profile(catalog, events)
        current = profile.topic_affinities["astronomy"]
        old = legacy_profile(profile).topic_affinities["astronomy"]
        print(f"{label}: raw={current.score:+.6f}; strength={current.evidence_strength:.6f}; "
              f"old_effective={old.score * old.evidence_strength:+.6f}; "
              f"new_effective={current.score * current.evidence_strength:+.6f}")
    one_like = build_profile(catalog, history[:1])
    show("ONE LIKE / OLD DOUBLE DAMPING", recommend_personalized(
        catalog, legacy_profile(one_like), mode="surprise", seed=42))
    show("SAME ONE LIKE / NEW SINGLE DAMPING", recommend_personalized(
        catalog, one_like, mode="surprise", seed=42))
    show("SIX SESSIONS / OLD DOUBLE DAMPING", recommend_personalized(
        catalog, legacy_profile(learned), mode="surprise", seed=42))
    print("\nRANDOM BASELINE (score is inclusion probability, not ranking utility)")
    for row in recommend(catalog, seed=42, surprise=True):
        print(f"{row.rank}. {row.video.source}:{row.video.id} | {row.video.title} | "
              f"{','.join(row.video.category_ids)} | inclusion_probability={row.score:.6f} | {row.reason}")
    show("NEUTRAL PROFILE / SURPRISE", recommend_personalized(catalog, neutral, mode="surprise", seed=42))
    after = recommend_personalized(catalog, learned, mode="surprise", seed=42)
    reversed_preferences = recommend_personalized(catalog, switched, mode="surprise", seed=42)
    show("AFTER: LIKE ASTRONOMY / DISLIKE JAZZ (six sessions)", after)
    show("CHANGED PREFERENCES: LIKE JAZZ / DISLIKE ASTRONOMY", reversed_preferences)
    assert after[0].video.category_ids == ("space",)
    assert reversed_preferences[0].video.category_ids == ("music",)
    # Even a disliked domain remains the hard explicit selection.
    focused = recommend_personalized(catalog, learned, category_id="entertainment", topic=" JAZZ ", seed=42)
    show("FOCUSED: ENTERTAINMENT + JAZZ (selection overrides historical interests)", focused)
    assert all(row.video.category_ids == ("music",) for row in focused)
    excluded = {(focused[0].video.source, focused[0].video.id)}
    filtered = recommend_personalized(catalog, learned, category_id="entertainment", topic="jazz",
                                       exclusions=excluded, seed=42)
    show(f"SAME FOCUS WITH CALLER EXCLUSION {sorted(excluded)}", filtered)
    assert not excluded.intersection((row.video.source, row.video.id) for row in filtered)
    print("\nChecks passed: changed interests change first pick; focused constraints and exclusions hold.")


if __name__ == "__main__":
    main()
