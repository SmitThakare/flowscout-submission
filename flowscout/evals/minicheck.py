"""MiniCheck cascade (item 3).

Tang, Laban, Durrett, "MiniCheck: Efficient Fact-Checking of LLMs on Grounding Documents" (arXiv 2404.10774,
EMNLP 2024): small fact-checkers with "GPT-4-level performance but for 400x lower cost"; MiniCheck-FT5 (770M).

Every claim goes to MiniCheck first. Claims with numbers, prices or dates, and claims MiniCheck is unsure about, go
to the Claude judge (item 2). MiniCheck is optional: if torch/transformers or the model can't load, Haiku is the
second verifier instead (recorded in the report as "haiku-fallback").
"""
import re

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL

MODEL_ID = "lytang/MiniCheck-Flan-T5-Large"
UNSURE = (0.2, 0.8)  # MiniCheck probabilities in this band go to the judge
_FACTUAL = re.compile(r"\d|[$€£¥]|\b(January|February|March|April|May|June|July|August|September|October|November|"
                      r"December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\b", re.I)
MAX_DOC_CHARS = 2400  # MiniCheck was trained on ~400-word chunks


def needs_judge(claim: str, p_supported: float) -> bool:
    """Numbers, prices and dates always get the stronger judge; so does any score in the unsure band."""
    return bool(_FACTUAL.search(claim)) or UNSURE[0] < p_supported < UNSURE[1]


def label_ids(tok) -> list[int]:
    """Token ids of the labels "0" (unsupported) and "1" (supported) as the model's FIRST output token. T5 writes
    "0" as a space marker then "0", so the first token, not the last, is the one the model emits."""
    return [tok("0", add_special_tokens=False).input_ids[0], tok("1", add_special_tokens=False).input_ids[0]]


def fit_input(tok, doc: str, claim: str, max_tokens: int = 512) -> str:
    """"premise: <doc> hypothesis: <claim>" within the model's limit, cutting the PREMISE, never the claim. (Cutting
    the joined text from the end dropped the claim itself: the model then saw no claim and said "unsupported".)"""
    tail = f" hypothesis: {claim}"
    budget = max_tokens - len(tok("premise: " + tail, add_special_tokens=False).input_ids) - 2
    doc_ids = tok(doc, add_special_tokens=False).input_ids[:max(budget, 0)]
    return f"premise: {tok.decode(doc_ids)}{tail}"


class MiniCheck:
    name = "minicheck-flan-t5-large"

    def __init__(self, model_id: str = MODEL_ID):
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        self._torch = torch
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"  # Apple GPU when there is one
        self.tok = AutoTokenizer.from_pretrained(model_id)
        self.model = AutoModelForSeq2SeqLM.from_pretrained(model_id).eval().to(self.device)
        self.ids = label_ids(self.tok)

    def score(self, doc: str, claim: str) -> float:
        torch = self._torch
        enc = self.tok(fit_input(self.tok, doc[:MAX_DOC_CHARS], claim), return_tensors="pt",
                       truncation=True, max_length=512).to(self.device)
        with torch.no_grad():
            start = torch.full((1, 1), self.model.config.decoder_start_token_id, dtype=torch.long,
                               device=self.device)
            logits = self.model(**enc, decoder_input_ids=start).logits[0, 0, self.ids]
        return float(torch.softmax(logits.float(), dim=-1)[1])


class HaikuSupport(BaseModel):
    reasoning: str
    supported: bool


class HaikuVerifier:
    """Second verifier when MiniCheck is unavailable: one cheap-model call per claim."""
    name = "haiku-fallback"

    def __init__(self, llm):
        self.llm = llm

    def score(self, doc: str, claim: str) -> float:
        v = self.llm.parse(model=CHEAP_MODEL, schema=HaikuSupport,
                           system="Does the document support every fact in the claim? Reason first, then answer.",
                           user=f"Document:\n{doc[:MAX_DOC_CHARS]}\n\nClaim: {claim}")
        return 1.0 if v.supported else 0.0


def load_verifier(llm):
    try:
        return MiniCheck()
    except Exception:  # noqa: BLE001 - install or download failed: fall back, never fail the eval
        return HaikuVerifier(llm)


def cascade_report(verdicts: list[dict], docs: dict[str, str], verifier, judge_cost_per_claim: float) -> dict:
    """MiniCheck vs the Claude judge on the same claims: raw agreement, how many claims the cascade escalates, the
    cascade's agreement with the judge, and the judge calls (and dollars) it saves."""
    n = agree = escalated = final_agree = 0
    examples = []
    for v in verdicts:
        p = verifier.score(docs.get(v["claim"], ""), v["claim"])
        mini = p >= 0.5
        esc = needs_judge(v["claim"], p)
        n += 1
        agree += mini == v["supported"]
        escalated += esc
        final = v["supported"] if esc else mini
        final_agree += final == v["supported"]
        if final != v["supported"] and len(examples) < 3:
            examples.append({"claim": v["claim"], "minicheck": round(p, 2), "judge": v["supported"],
                             "url": v.get("url", "")})
    saved = n - escalated
    return {"verifier": verifier.name, "n": n, "agreement": agree / n if n else None,
            "escalated": escalated, "escalated_share": escalated / n if n else None,
            "final_agreement": final_agree / n if n else None, "judge_calls_saved": saved,
            "cost_saved_usd": saved * judge_cost_per_claim, "disagreements": examples}
