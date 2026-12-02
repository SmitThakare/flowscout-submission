"""Item 3: MiniCheck (arXiv 2404.10774) on every claim; numbers, prices, dates and unsure scores escalate to the
Claude judge; if MiniCheck can't install or load, Haiku is the second verifier."""
from flowscout.config import CHEAP_MODEL
from flowscout.evals import minicheck as mc
from tests.fakes import FakeLLM


class Fixed:
    """A verifier that returns a fixed probability per claim."""
    name = "fixed"

    def __init__(self, scores):
        self.scores = scores

    def score(self, doc, claim):
        return self.scores[claim]


def test_escalation_rules():
    assert mc.needs_judge("Navimow sells the X3 for $999.", 0.95)  # a price
    assert mc.needs_judge("The sale runs until December 2, 2026.", 0.95)  # a date
    assert mc.needs_judge("Navimow sells through dealers.", 0.5)  # MiniCheck unsure
    assert not mc.needs_judge("Navimow sells through dealers.", 0.97)
    assert not mc.needs_judge("Navimow sells through dealers.", 0.03)


def test_cascade_report_agreement_escalation_and_savings():
    verdicts = [  # the Claude judge's verdicts from item 2, on the same claims
        {"claim": "A dealer program exists.", "supported": True},
        {"claim": "The X3 costs $999.", "supported": False},
        {"claim": "Navimow sponsors the UFL.", "supported": True},
        {"claim": "Navimow is the market leader.", "supported": True},
    ]
    scores = {"A dealer program exists.": 0.97, "The X3 costs $999.": 0.9, "Navimow sponsors the UFL.": 0.55,
              "Navimow is the market leader.": 0.04}
    rep = mc.cascade_report(verdicts, docs={v["claim"]: "page" for v in verdicts}, verifier=Fixed(scores),
                            judge_cost_per_claim=0.01)
    assert rep["n"] == 4 and rep["agreement"] == 0.5  # agrees on claims 1 and 3 (0.55 rounds to supported)
    assert rep["escalated"] == 2 and rep["escalated_share"] == 0.5  # the price claim and the unsure one
    assert rep["final_agreement"] == 0.75  # escalated claims take the judge's verdict; claim 4 still disagrees
    assert rep["judge_calls_saved"] == 2 and abs(rep["cost_saved_usd"] - 0.02) < 1e-9
    assert rep["verifier"] == "fixed"


def test_label_ids_are_the_first_token_of_each_label():
    class Tok:  # T5 splits "0" into the space marker then "0"; the model answers with the FIRST token
        def __call__(self, text, add_special_tokens=False):
            return type("E", (), {"input_ids": {"0": [3, 632], "1": [209]}[text]})()

    assert mc.label_ids(Tok()) == [3, 209]


def test_the_claim_always_survives_truncation():
    class WordTok:  # one token per word, like a tokenizer with a 512-token limit
        def __call__(self, text, add_special_tokens=False):
            return type("E", (), {"input_ids": list(range(len(text.split())))})()

        def decode(self, ids):
            return " ".join(["page"] * len(ids))

    text = mc.fit_input(WordTok(), "page " * 3000, "Navimow sells through dealers.", max_tokens=512)
    assert text.endswith("hypothesis: Navimow sells through dealers.")
    assert len(text.split()) <= 512


def test_falls_back_to_haiku_when_minicheck_cannot_load(monkeypatch):
    def boom(*a, **k):
        raise ImportError("no torch")

    monkeypatch.setattr(mc.MiniCheck, "__init__", boom)
    llm = FakeLLM(parse_responses={"HaikuSupport": [mc.HaikuSupport(reasoning="r", supported=True)]})
    v = mc.load_verifier(llm)
    assert isinstance(v, mc.HaikuVerifier) and v.name == "haiku-fallback"
    assert v.score("page text", "a claim") == 1.0 and llm.calls[0]["model"] == CHEAP_MODEL
