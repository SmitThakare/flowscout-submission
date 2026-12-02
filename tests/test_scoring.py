from datetime import date, timedelta

from flowscout.models import FlowIDEstimate, Source
from flowscout.scoring import deal_size_score, evidence_score, recency_score

TODAY = date(2026, 11, 22)


def src(url="https://a.com/1", days=10, via="fetched"):
    return Source(url=url, date=None if days is None else TODAY - timedelta(days=days), quote="q", verified_via=via)


def est(mid):
    return FlowIDEstimate(low=0, mid=mid, high=0, assumptions=[])


def test_recency_bounds():
    assert recency_score([src(days=10)], TODAY) == 25
    assert recency_score([src(days=30)], TODAY) == 25
    assert recency_score([src(days=365)], TODAY) == 0
    assert recency_score([src(days=None)], TODAY) == 0
    assert recency_score([], TODAY) == 0


def test_recency_linear_and_future():
    assert recency_score([src(days=198)], TODAY) == round(25 * (365 - 198) / 335)
    assert recency_score([src(days=-5)], TODAY) == 25
    assert recency_score([src(days=400)], TODAY) == 0


def test_recency_uses_newest():
    old, new = src("https://a.com/old", 300), src("https://a.com/new", 5)
    assert recency_score([old, new], TODAY) == 25


def test_evidence_caps_at_25():
    assert evidence_score([src(f"https://a.com/{i}") for i in range(4)]) == 25
    assert evidence_score([src(via="search_citation")]) == 3  # a snippet counts less (owner review Nov 29)
    assert evidence_score([src(via="archive")]) == 6


def test_evidence_distinct_urls_and_unverified():
    assert evidence_score([src("https://a.com/1"), src("https://a.com/1")]) == 8
    assert evidence_score([src(via=None)]) == 0


def test_deal_size():
    assert deal_size_score(est(20000)) == 20
    assert deal_size_score(est(500000)) == 20
    assert deal_size_score(est(0)) == 0
    assert 0 < deal_size_score(est(1000)) < 20


def test_idea_confidence_follows_its_shipped_evidence_not_the_model():
    from flowscout.models import CitedSentence
    from flowscout.scoring import evidence_confidence
    from tests.test_roster import opp
    official = Source(url="https://navimow.com/news", date=date(2026, 11, 1), quote="q", verified_via="fetched")
    trade = Source(url="https://trade.example/x", date=date(2026, 11, 1), quote="q", verified_via="fetched")
    two = [CitedSentence(sentence="A.", signal_ids=["a"]), CitedSentence(sentence="B.", signal_ids=["b"])]
    o = opp("Idea").model_copy(update={"confidence": "low", "whats_happening_cited": two, "sources": [official, trade]})
    assert evidence_confidence(o, "navimow.com") == "high"  # two shipped claims, one on an official page
    assert evidence_confidence(o.model_copy(update={"sources": [trade]}), "navimow.com") == "medium"
    assert evidence_confidence(o.model_copy(update={"whats_happening_cited": two[:1]}), "navimow.com") == "medium"
    assert evidence_confidence(o.model_copy(update={"no_support": True, "whats_happening_cited": []}),
                               "navimow.com") == "low"
