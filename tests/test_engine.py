import json
from pathlib import Path

import pytest

from moodstream.catalog import Catalog, load_catalog
from moodstream.recommend import recommend


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "catalog.json"


def test_nested_selection_and_topic_intersection():
    catalog = load_catalog(FIXTURE)
    results = recommend(catalog, seed=7, category_id="education", topic=" ASTRONOMY ")
    assert len(results) == 5
    assert all(r.video.category_ids == ("space",) for r in results)
    assert all(r.score == 5 / 6 for r in results)
    assert [r.rank for r in results] == [1, 2, 3, 4, 5]
    assert all("category=education" in r.reason for r in results)


def test_seeded_unique_and_independent_of_fixture_order():
    catalog = load_catalog(FIXTURE)
    first = recommend(catalog, seed=42, surprise=True)
    reordered = Catalog(catalog.categories, tuple(reversed(catalog.videos)))
    assert first == recommend(reordered, seed=42, surprise=True)
    assert len({r.video.id for r in first}) == 5
    assert first != recommend(catalog, seed=43, surprise=True)


@pytest.mark.parametrize("selection", [
    {}, {"category_id": "missing"}, {"topic": ""}, {"topic": "missing"},
    {"category_id": "music", "topic": "astronomy"},
    {"surprise": True, "category_id": "music"},
    {"surprise": True, "topic": "jazz"},
])
def test_invalid_or_insufficient_selection(selection):
    with pytest.raises(ValueError):
        recommend(load_catalog(FIXTURE), seed=1, **selection)


@pytest.mark.parametrize("problem", ["duplicate_category", "cycle", "parent", "assignment", "duplicate_video", "blank_title", "bad_topics"])
def test_invalid_catalog(tmp_path, problem):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if problem == "duplicate_category":
        data["categories"].append(data["categories"][0])
    elif problem == "cycle":
        data["categories"][2]["parent_id"] = "space"
    elif problem == "parent":
        data["categories"][0]["parent_id"] = "missing"
    elif problem == "assignment":
        data["videos"][0]["category_ids"] = ["missing"]
    elif problem == "duplicate_video":
        data["videos"].append(data["videos"][0])
    elif problem == "blank_title":
        data["videos"][0]["title"] = " "
    else:
        data["videos"][0]["topics"] = "jazz"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)


def test_exactly_five_candidates():
    catalog = load_catalog(FIXTURE)
    small = Catalog(catalog.categories, catalog.videos[:5])
    assert len(recommend(small, seed=1, surprise=True)) == 5
    with pytest.raises(ValueError, match="found 4"):
        recommend(Catalog(catalog.categories, catalog.videos[:4]), seed=1, surprise=True)
