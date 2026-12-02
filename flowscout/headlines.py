"""Headlines (owner style, Nov 29). The headline is the business outcome for the company and where it happens, at most
12 words, plain English, written like a rep's pitch ("Turn TOP 14 rugby fans into French Navimow leads"). The subtitle
is the how, one line: Flowcode product + touchpoint ("FlowURL in the X4 shipping emails → yard-prep page").

Written by the cheap model from the idea's shipped claims, then checked in code:
- headline and subtitle: at most 12 words each; headline: no arrows, no ™/®, no jargon ("logged", "identified", "attribution", "hub");
- both: every number and every name (a capitalised word or one with a digit) must be in the idea's shipped claims;
  Flowcode product names, the company's own name and a country's adjective ("French" for France) are allowed.
A pair that fails is retried (twice at most) with the reason, then dropped: the page keeps the original title. The title itself
is never changed: the owner, discovery and type rules read it."""
import re

from pydantic import BaseModel

from flowscout.config import CHEAP_MODEL
from flowscout.models import Opportunity

MAX_WORDS = 12
ARROW = "→"
_JARGON = re.compile(r"\b(?:logged|identified|attribution|attributed|hubs?|first|guaranteed?|revolutioni[sz]e\w*)\b|—",
                     re.I)
_MARKS = re.compile(r"[™®]")
_NUM = re.compile(r"\d[\d,.]*")
_TOKEN = re.compile(r"[A-Za-z0-9][\w'’-]*")
_PRODUCTS = {"flowcode", "flowcodes", "flowurl", "flowurls", "flowid", "flowids", "flowpage", "flowpages",
             "conversion", "pixel", "flowhub", "shopperhub", "qr", "flowcode's"}
_DEMONYMS = {"french": "france", "german": "germany", "european": "europe", "british": "uk", "american": "us",
             "italian": "italy", "spanish": "spain", "nordic": "nordics", "dutch": "netherlands"}


class Headline(BaseModel):
    id: str
    headline: str
    subtitle: str


class Headlines(BaseModel):
    items: list[Headline]


SYSTEM = f"""You write the headline and subtitle for each sales idea in a Flowcode account plan read by a sales rep.
Headline: the business outcome for the company and where it happens, at most {MAX_WORDS} words, plain English, \
written like a rep's pitch. No arrows, no ™ or ®, never the words "logged", "identified", "attribution" or "hub".
Subtitle: one line of at most {MAX_WORDS} words, the how: the Flowcode product and the touchpoint, optionally \
" {ARROW} " and where the scan lands.
Use only facts in the idea's claims: no number, name, place or product line the claims don't state. Plain words, no \
hype, no em dashes, never the word "first".
Examples: headline "Sell Garage M add-ons to X4 buyers while they wait for delivery", subtitle "FlowURL in the X4 \
shipping emails {ARROW} yard-prep page"; headline "Turn TOP 14 rugby fans into French Navimow leads"; headline \
"Know who's shopping at Seacoast before they buy"."""


def _claims_text(o: Opportunity) -> str:
    return " ".join(c.sentence for c in o.whats_happening_cited) or o.whats_happening


def _numbers(text: str) -> set[str]:
    return {n.rstrip(".,").replace(",", "") for n in _NUM.findall(text or "")}


def _norm(w: str) -> str:
    return re.sub(r"['’]s$", "", w.lower())


def _unknown_names(text: str, known: set[str]) -> list[str]:
    out = []
    for i, w in enumerate(_TOKEN.findall(text)):
        if not (any(ch.isupper() for ch in w) or any(ch.isdigit() for ch in w)):
            continue
        if i == 0 and w[0].isupper() and w[1:].islower() and not any(ch.isdigit() for ch in w):
            continue  # a sentence's opening verb ("Sell", "Turn")
        n = _norm(w)
        parts = [n, *n.split("-")]
        if any(x in known or _DEMONYMS.get(x) in known for x in parts):
            continue
        out.append(w)
    return out


def problems(headline: str, subtitle: str, o: Opportunity, company: str = "") -> list[str]:
    out = []
    if ARROW in headline or "->" in headline:
        out.append("no arrow in the headline")
    if _MARKS.search(headline + subtitle):
        out.append("no ™ or ® marks")
    if _JARGON.search(headline) or _JARGON.search(subtitle):
        out.append("jargon or a banned word")
    if len(headline.split()) > MAX_WORDS:
        out.append(f"headline over {MAX_WORDS} words")
    if not subtitle.strip() or "\n" in subtitle:
        out.append("needs a one-line subtitle")
    if len(subtitle.replace(ARROW, " ").split()) > MAX_WORDS:
        out.append(f"subtitle over {MAX_WORDS} words (arrow not counted)")
    claims = _claims_text(o)
    extra = _numbers(headline + " " + subtitle) - _numbers(claims)
    if extra:
        out.append(f"numbers not in the shipped claims: {', '.join(sorted(extra))}")
    known = {_norm(w) for w in _TOKEN.findall(claims)} | _PRODUCTS | \
        {_norm(w) for p in o.flowcode_products for w in _TOKEN.findall(p)} | \
        {_norm(w) for w in _TOKEN.findall(company)}
    known |= {x for w in list(known) for x in w.split("-")}
    names = _unknown_names(headline, known) + _unknown_names(subtitle, known)
    if names:
        out.append(f"names not in the shipped claims: {', '.join(dict.fromkeys(names))}")
    return out


def valid_headline(headline: str, subtitle: str, o: Opportunity, company: str = "") -> bool:
    return not problems(headline, subtitle, o, company)


def _brief(o: Opportunity, why: str = "") -> str:
    claims = "\n".join(f"  - {c.sentence}" for c in o.whats_happening_cited) or f"  - {o.whats_happening}"
    return (f"id: {o.id}\nidea: {o.title}\ntouchpoint: {o.touchpoint}\nplay: {o.flowcode_play}\n"
            f"Flowcode products: {', '.join(o.flowcode_products)}\nshipped claims (the only facts you may use):\n{claims}"
            + (f"\nyour last pair was rejected: {why}" if why else ""))


def write_headlines(opps: list[Opportunity], llm, model: str = CHEAP_MODEL,
                    company: str = "") -> dict[str, tuple[str, str]]:
    """{idea id: (headline, subtitle)} for the ideas whose pair passed the checks."""
    by_id = {o.id: o for o in opps}
    out: dict[str, tuple[str, str]] = {}
    todo = {o.id: "" for o in opps}
    for _ in range(3):  # up to two retries for the ones that failed, with the reason
        if not todo:
            break
        res = llm.parse(model=model, system=SYSTEM, schema=Headlines,
                        user="Write a headline and subtitle per idea.\n\n" +
                             "\n\n".join(_brief(by_id[i], w) for i, w in todo.items()))
        nxt = {}
        for h in res.items:
            o = by_id.get(h.id)
            if o is None or h.id not in todo:
                continue
            pair = (" ".join(h.headline.split()), " ".join(h.subtitle.split()))
            p = problems(*pair, o, company)
            if p:
                nxt[h.id] = "; ".join(p)
            else:
                out[h.id] = pair
        todo = nxt
    return out
