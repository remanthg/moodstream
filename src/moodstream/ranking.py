"""Explainable greedy personalized ranking, independent of playback navigation."""

import math
import random
from collections import Counter
from collections.abc import Set
from dataclasses import asdict, dataclass
from typing import Literal

from moodstream.catalog import Catalog, Video
from moodstream.profiles import Affinity, UserPreferenceProfile


VideoIdentity = tuple[str, str]  # (source, source-specific video ID)


@dataclass(frozen=True)
class RankingWeights:
    topic: float = 0.65
    category: float = 0.35
    preference: float = 1.0
    focused_exploration: float = 0.05
    surprise_exploration: float = 0.30
    diversity: float = 0.60
    tie_break: float = 0.001
    balance_surprise_domains: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.balance_surprise_domains, bool):
            raise ValueError("balance_surprise_domains must be boolean")
        for name, value in asdict(self).items():
            if name == "balance_surprise_domains":
                continue
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"{name} must be finite and non-negative")
        if not 0 < self.topic + self.category < math.inf:
            raise ValueError("topic and category weights must have a positive finite sum")
        for exploration in (self.focused_exploration, self.surprise_exploration):
            if not 0 < self.preference + exploration + self.diversity + self.tie_break < math.inf:
                raise ValueError("Each mode must have a positive finite total weight")


@dataclass(frozen=True)
class ScoreExplanation:
    topic_signal: float
    category_signal: float
    topic_evidence_strength: float
    category_evidence_strength: float
    evidence_strength: float
    novelty: float
    preference_contribution: float
    exploration_contribution: float
    diversity_adjustment: float
    tie_break_contribution: float
    domain_load: float
    final_score: float


@dataclass(frozen=True)
class PersonalizedRecommendation:
    video: Video
    rank: int
    score: float
    explanation: ScoreExplanation
    reason: str


def _mean(values: list[float]) -> float:
    return math.fsum(values) / len(values) if values else 0.0


def _signals(labels: tuple[str, ...], affinities: dict[str, Affinity]) -> tuple[float, float]:
    """Apply evidence strength once to each raw observed affinity."""
    values = [affinities.get(label, Affinity()) for label in labels]
    for value in values:
        if (not math.isfinite(value.score) or not -1 <= value.score <= 1
                or not math.isfinite(value.evidence_strength)
                or not 0 <= value.evidence_strength <= 1):
            raise ValueError("Profile affinity/strength must be finite and within their bounds")
    return (_mean([v.score * v.evidence_strength for v in values]),
            _mean([v.evidence_strength for v in values]))


def _jaccard(left: tuple[str, ...], right: tuple[str, ...]) -> float:
    union = set(left) | set(right)
    return len(set(left) & set(right)) / len(union) if union else 0.0


def recommend_personalized(
    catalog: Catalog,
    profile: UserPreferenceProfile,
    *,
    seed: int,
    mode: Literal["focused", "surprise"] = "focused",
    category_id: str | None = None,
    topic: str | None = None,
    batch_size: int = 5,
    weights: RankingWeights = RankingWeights(),
    exclusions: Set[VideoIdentity] | None = None,
) -> list[PersonalizedRecommendation]:
    """Rank eligible videos; never relax filters or exclusions to fill a batch.

    Category IDs can select any taxonomy depth. Filtering reuses Catalog's
    descendant closure and the baseline's exact normalized topic intersection.
    Scores are contextual greedy utilities, not probabilities or quality claims.
    """
    if mode not in ("focused", "surprise"):
        raise ValueError("mode must be focused or surprise")
    if mode == "surprise" and (category_id is not None or topic is not None):
        raise ValueError("Surprise Me cannot be combined with filters")
    if mode == "focused" and category_id is None and topic is None:
        raise ValueError("Focused mode requires a category or topic")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    excluded = set(exclusions) if exclusions is not None else set()
    for identity in excluded:
        if (not isinstance(identity, tuple) or len(identity) != 2
                or any(not isinstance(part, str) or not part.strip() for part in identity)):
            raise ValueError("Exclusions must be (source, video_id) tuples")
    if topic is not None:
        topic = topic.strip().casefold()
        if not topic:
            raise ValueError("Topic must be nonempty")
    categories = catalog.descendants(category_id) if category_id is not None else None
    eligible = sorted(
        (v for v in catalog.videos
         if (categories is None or categories.intersection(v.category_ids))
         and (topic is None or topic in v.topics)
         and (v.source, v.id) not in excluded),
        key=lambda v: (v.source, v.id),
    )
    if len({(v.source, v.id) for v in eligible}) != len(eligible):
        raise ValueError("Duplicate source/video ID in catalog")
    if len(eligible) < batch_size:
        raise ValueError(f"Need at least {batch_size} eligible videos; found {len(eligible)}")

    parents = {c.id: c.parent_id for c in catalog.categories}
    ancestors: dict[VideoIdentity, tuple[str, ...]] = {}
    roots: dict[VideoIdentity, tuple[str, ...]] = {}
    for video in eligible:
        labels = set()
        domains = set()
        for category in video.category_ids:
            current = category
            while True:
                labels.add(current)
                parent = parents[current]
                if parent is None:
                    domains.add(current)
                    break
                current = parent
        identity = (video.source, video.id)
        ancestors[identity] = tuple(sorted(labels))
        roots[identity] = tuple(sorted(domains))

    exploration = weights.surprise_exploration if mode == "surprise" else weights.focused_exploration
    normalizer = weights.preference + exploration + weights.diversity + weights.tie_break
    label_weight = weights.topic + weights.category
    rng = random.Random(seed)
    features = {}
    for video in eligible:
        identity = (video.source, video.id)
        ts, te = _signals(tuple(sorted(set(video.topics))), profile.topic_affinities)
        cs, ce = _signals(ancestors[identity], profile.category_affinities)
        preference = (weights.topic * ts + weights.category * cs) / label_weight
        evidence = (weights.topic * te + weights.category * ce) / label_weight
        features[identity] = (ts, cs, te, ce, preference, evidence, rng.random())

    selected: list[PersonalizedRecommendation] = []
    domain_counts: Counter[str] = Counter()
    while len(selected) < batch_size:
        loads = {(v.source, v.id): _mean([domain_counts[d] for d in roots[(v.source, v.id)]])
                 for v in eligible}
        minimum_load = min(loads.values())
        candidates = []
        for video in eligible:
            identity = (video.source, video.id)
            if mode == "surprise" and weights.balance_surprise_domains and loads[identity] > minimum_load:
                continue
            ts, cs, te, ce, preference, evidence, jitter = features[identity]
            similarity = max((
                0.5 * _jaccard(video.topics, previous.video.topics)
                + 0.25 * _jaccard(video.category_ids, previous.video.category_ids)
                + 0.25 * _jaccard(roots[identity], roots[(previous.video.source, previous.video.id)])
                for previous in selected
            ), default=0.0)
            pc = weights.preference * preference / normalizer
            ec = exploration * (1 - evidence) / normalizer
            dc = -weights.diversity * similarity / normalizer
            jc = weights.tie_break * jitter / normalizer
            score = math.fsum((pc, ec, dc, jc))
            explanation = ScoreExplanation(ts, cs, te, ce, evidence, 1 - evidence,
                                           pc, ec, dc, jc, loads[identity], score)
            candidates.append((video, explanation))
        # Candidates retain stable source/ID order, resolving exact utility ties.
        video, explanation = max(candidates, key=lambda row: row[1].final_score)
        reason = (
            f"{mode}; category={category_id}; topic={topic}; "
            f"preference={explanation.preference_contribution:+.6f}; "
            f"evidence={explanation.evidence_strength:.6f}; "
            f"exploration={explanation.exploration_contribution:+.6f}; "
            f"diversity={explanation.diversity_adjustment:+.6f}; "
            f"tie={explanation.tie_break_contribution:+.6f}; "
            f"domain_balance={'on' if mode == 'surprise' and weights.balance_surprise_domains else 'off'}; "
            f"domain_load={explanation.domain_load:.3f}; final={explanation.final_score:+.6f}"
        )
        selected.append(PersonalizedRecommendation(video, len(selected) + 1,
                                                   explanation.final_score, explanation, reason))
        identity = (video.source, video.id)
        for domain in roots[identity]:
            domain_counts[domain] += 1 / len(roots[identity])
        eligible = [v for v in eligible if (v.source, v.id) != identity]
    return selected
