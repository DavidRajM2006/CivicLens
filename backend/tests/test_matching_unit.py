from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.matching.embeddings import TfidfProvider, get_provider, similarities
from app.matching.scoring import Item, MatchingConfig, category_score, haversine_m, is_candidate, score_pair
from app.services.priority import PriorityConfig, score_priority

NOW = datetime(2026, 1, 10, tzinfo=UTC)
CFG = MatchingConfig()


def item(category=1, group=None, days=0.0, lat=12.97, lon=77.59, area="Test Nagar"):
    return Item(category, f"Category {category}", group, NOW - timedelta(days=days), lat, lon, area)


def test_haversine_matches_known_distances():
    assert haversine_m(12.97, 77.59, 12.97, 77.59) == 0
    assert haversine_m(0, 0, 1, 0) == pytest.approx(111_195, rel=0.001)
    assert haversine_m(60, 0, 60, 1) == pytest.approx(55_597, rel=0.001)


@pytest.mark.parametrize(("a", "b", "expected"), [
    (item(1), item(1), 1.0),
    (item(1, "water"), item(2, "water"), 0.5),
    (item(1, "water"), item(2, "road"), 0.0),
    (item(1), item(2), 0.0),  # two categories without a group are not compatible
])
def test_category_compatibility(a, b, expected):
    assert category_score(a, b) == expected


@pytest.mark.parametrize(("days", "expected"), [(0, True), (14, True), (14.01, False)])
def test_time_window_boundary(days, expected):
    assert is_candidate(item(), item(days=days), CFG) is expected


@pytest.mark.parametrize(("metres", "expected"), [(0, True), (290, True), (310, False)])
def test_distance_limit(metres, expected):
    assert is_candidate(item(), item(lat=12.97 + metres / 111_195), CFG) is expected


def test_missing_coordinates_need_the_same_named_area():
    here = item(lat=None, lon=None)
    assert is_candidate(here, item(area=" test  NAGAR "), CFG)
    assert not is_candidate(here, item(area="Other Nagar"), CFG)
    assert not is_candidate(item(lat=None, lon=None, area=None), item(lat=None, lon=None, area=None), CFG)


def test_score_components_add_up_and_explain_themselves():
    result = score_pair(item(), item(days=7, lat=12.97 + 150 / 111_195), 0.8, CFG)
    assert result.score == pytest.approx(0.45 * 0.8 + 0.30 * 0.5 + 0.15 * 0.5 + 0.10, abs=0.002)
    assert sum(c["contribution"] for c in result.components) == pytest.approx(result.score, abs=0.003)
    assert all(c["reason"] for c in result.components)


def test_missing_distance_shares_its_weight():
    result = score_pair(item(lat=None, lon=None), item(), 1.0, CFG)
    assert result.score == 1.0
    assert sum(c["weight"] for c in result.components) == pytest.approx(1, abs=0.002)
    assert "Coordinates missing" in result.components[-1]["reason"]


def test_hint_follows_threshold():
    cfg = MatchingConfig(same_incident_threshold=0.6)
    assert score_pair(item(), item(), 1.0, cfg).hint == "same_incident"
    assert score_pair(item(), item(), 0.0, cfg).hint == "related"


def test_config_rejects_inconsistent_values():
    with pytest.raises(ValidationError):
        MatchingConfig(suggest_threshold=0.8, same_incident_threshold=0.5)
    with pytest.raises(ValidationError):
        MatchingConfig(weight_text=0, weight_time=0, weight_category=0)


def test_tfidf_fallback_is_deterministic_and_ranks_shared_wording():
    query = "Streetlight not working near the temple"
    others = ["The street light near the temple is not working", "Garbage piled up beside the market"]
    corpus = [query, *others, "Pothole on main road"]
    first = similarities(TfidfProvider(), query, others, corpus)
    assert first == similarities(TfidfProvider(), query, others, corpus[::-1])
    assert first[0] > 0.4 > first[1]


def test_tfidf_handles_text_without_usable_words():
    assert similarities(TfidfProvider(), "...", ["!!!"]) == [0.0]
    assert similarities(TfidfProvider(), "anything", []) == []


def test_unknown_provider_is_a_clear_error():
    with pytest.raises(RuntimeError, match="Unknown EMBEDDING_PROVIDER"):
        get_provider("nope")


def test_priority_is_bounded_and_explained():
    cfg = PriorityConfig()
    low, high = score_priority(1, 0, 1, 0, cfg), score_priority(5, 999, 50, 50, cfg)
    assert (low["score"], low["band"]) == (0, "low")
    assert (high["score"], high["band"]) == (100, "urgent")
    assert len(high["components"]) == 4 and all(c["reason"] for c in high["components"])
