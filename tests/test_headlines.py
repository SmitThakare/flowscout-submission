"""Headlines (owner style, Nov 29): the headline is the business outcome for the company and where it happens, at most
12 words, plain English, like a rep's pitch ("Turn TOP 14 rugby fans into French Navimow leads"). The subtitle is the
how: Flowcode product + touchpoint ("FlowURL in the X4 shipping emails → yard-prep page"). Checked in code: no arrows
in the headline, no ™/®, no jargon ("logged", "identified", "attribution", "hub"), and no number or name that isn't in
the idea's shipped claims (Flowcode product names and the company's own name are allowed). A failing pair is dropped
and the page keeps the original title."""
from flowscout.headlines import Headline, Headlines, problems, valid_headline, write_headlines
from flowscout.models import CitedSentence
from tests.fakes import FakeLLM
from tests.test_roster import opp

CLAIMS = ["Navimow became Official Supplier of the TOP 14 under a three-season agreement through 2029.",
          "The league's annual ranking of professional club pitches is now named the Navimow Pitch Ranking.",
          "The General Manager of Navimow's Europe Division called the deal an important milestone in France."]


def idea():
    return opp("TOP 14 Navimow Pitch Ranking: FlowURL and matchday Flowcodes to a French garden-match hub",
               whats=" ".join(CLAIMS)).model_copy(update={
                   "id": "opp-5", "flowcode_products": ["FlowURLs", "Flowcodes"],
                   "whats_happening_cited": [CitedSentence(sentence=s, signal_ids=["s"]) for s in CLAIMS]})


SUB = "Flowcodes on TOP 14 Pitch Ranking content → a Navimow yard-fit page"


def test_a_good_headline_is_a_plain_outcome_and_the_subtitle_is_the_how():
    o = idea()
    assert valid_headline("Turn TOP 14 rugby fans into French Navimow leads", SUB, o)
    assert problems("Turn TOP 14 rugby fans into French Navimow leads", SUB, o) == []


def test_headline_rules():
    o = idea()
    bad = {"TOP 14 fans → Flowcodes → leads": "arrow",
           "Turn TOP 14 fans into Navimow® leads": "™ or ®",
           "TOP 14 rugby fans identified and logged in a garden hub": "jargon",
           "Turn TOP 14 rugby fans into 5,000 French Navimow leads": "numbers",
           "Turn TOP 14 rugby fans into Husqvarna switchers": "names",
           "Turn every single TOP 14 rugby fan in France into a qualified Navimow lead": "words"}
    for h, why in bad.items():
        assert any(why in p for p in problems(h, SUB, o)), (h, problems(h, SUB, o))


def test_subtitle_rules():
    o = idea()
    assert any("names" in p for p in problems("Turn TOP 14 rugby fans into French Navimow leads",
                                              "FlowURLs on Stade de France screens", o))
    assert any("subtitle" in p for p in problems("Turn TOP 14 rugby fans into French Navimow leads", "", o))
    long_sub = "Flowcodes on TOP 14 Pitch Ranking content and every matchday screen → a Navimow yard-fit page"
    assert any("subtitle over" in p for p in problems("Turn TOP 14 rugby fans into French Navimow leads", long_sub, o))


def test_write_headlines_keeps_only_valid_pairs_and_retries_twice_with_the_reason():
    o, other = idea(), idea().model_copy(update={"id": "opp-9"})
    llm = FakeLLM(parse_responses={"Headlines": [
        Headlines(items=[Headline(id="opp-5", headline="Turn TOP 14 rugby fans into French Navimow leads",
                                  subtitle=SUB),
                         Headline(id="opp-9", headline="TOP 14 → Flowcodes", subtitle=SUB)]),
        Headlines(items=[Headline(id="opp-9", headline="TOP 14 → Flowcodes", subtitle=SUB)]),
        Headlines(items=[Headline(id="opp-9", headline="TOP 14 → Flowcodes", subtitle=SUB)])]})  # 2 retries fail
    assert write_headlines([o, other], llm) == {
        "opp-5": ("Turn TOP 14 rugby fans into French Navimow leads", SUB)}
    assert "through 2029" in llm.calls[0]["user"]
    assert "opp-5" not in llm.calls[1]["user"] and "arrow" in llm.calls[1]["user"] and len(llm.calls) == 3


def test_the_page_shows_the_headline_and_its_subtitle(tmp_path):
    from tests.test_account_page import account_run, page
    run = account_run()
    top = sorted(run.opportunities, key=lambda o: o.rank)[0]
    top.headline = "Sell more on Black Friday"
    top.subtitle = "FlowURLs in the Black Friday emails → product pages"
    html = page(tmp_path, run)
    assert f"{top.rank}. <strong>{top.headline}</strong>" in html
    assert "FlowURLs in the Black Friday emails → product pages" in html
