"""Deterministic, explainable scoring. Only `fit` comes from the model's earlier judgment."""
import math
import re
from datetime import date
from urllib.parse import urlsplit

from flowscout.models import FlowIDEstimate, Opportunity, ScoreBreakdown, Source

# Weak sources: personal social profiles and coupon/deal aggregators. They are ranked last in the brief's
# Evidence, never an opportunity's headline link, and cost a signal one confidence level.
WEAK_PROFILE_PATHS: dict[str, tuple[str, ...]] = {}
WEAK_HOSTS = {"dealspotr.com", "dealnews.com", "retailmenot.com", "slickdeals.net", "couponfollow.com",
              "couponbirds.com", "knoji.com", "wethrift.com", "joinhoney.com", "coupons.com", "savings.com",
              "offers.com", "promocodes.com",
              # personal profiles and social reposts: background only, never the support for a claim
              "facebook.com", "instagram.com", "twitter.com", "tiktok.com", "reddit.com",
              "pinterest.com", "threads.net",
              # aggregators and re-publishers of other people's text
              "webull.ca", "webull.com", "jobilize.com", "zoominfo.com", "rocketreach.co", "glassdoor.com",
              # people-search sites (B): never a source for a person or a claim
              "apollo.io", "lusha.com", "signalhire.com", "contactout.com", "theorg.com", "spokeo.com"}


def is_weak_source(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if any(host == h or host.endswith("." + h) for h in WEAK_HOSTS):
        return True
    if host == "x.com" and "/status/" in parts.path:  # an X/Twitter post (x.com is also a generic test host)
        return True
    if (host == "linkedin.com" or host.endswith(".linkedin.com")) and not parts.path.lower().startswith("/company/"):
        return True  # profiles and posts; a company's own LinkedIn page is not a repost
    return any((host == h or host.endswith("." + h)) and parts.path.lower().startswith(paths)
               for h, paths in WEAK_PROFILE_PATHS.items())


TIER_WEIGHTS = {"fetched": 8, "archive": 6, "search_citation": 3}  # a search snippet counts less than a page
FRESH_DAYS, STALE_DAYS = 30, 365
# Always-on touchpoints: there every day, so timing is never the problem (owner review Nov 29)
ALWAYS_ON = re.compile(r"\b(?:packag\w*|box|on-box|labels?|inserts?|dealer displays?|displays?|showrooms?|counter|"
                       r"websites?|product pages?|app|navimow\.com|\w+\.com|shelf|in-store|stores?)\b", re.I)


def is_always_on(opp: Opportunity) -> bool:
    return bool(ALWAYS_ON.search(f"{opp.title} {opp.touchpoint}"))


def timing_score(opp: Opportunity, sources: list[Source], today: date, live: bool = False) -> int:
    """Timing (shown instead of recency): 25 for a live campaign, an upcoming dated trigger or an always-on touchpoint
    (packaging, dealer displays, website, app); otherwise by how recent the newest current source is, so a past
    one-off event scores low."""
    if live or is_always_on(opp):
        return 25
    return recency_score(sources, today)


def recency_score(sources: list[Source], today: date) -> int:
    """25 if the newest dated source is <= 30 days old, linear down to 0 at 365 days.

    Pass only current sources (from signals that are not background or conflict)."""
    dates = [s.date for s in sources if s.date is not None]
    if not dates:
        return 0
    age = max(0, (today - max(dates)).days)  # future-dated counts as age 0
    if age <= FRESH_DAYS:
        return 25
    if age >= STALE_DAYS:
        return 0
    return round(25 * (STALE_DAYS - age) / (STALE_DAYS - FRESH_DAYS))


def evidence_score(sources: list[Source], domain: str | None = None) -> int:
    """25 with at least one page-verified primary source (the company's own site or a press-release wire); otherwise
    the sum of tier weights over distinct URLs (best tier per URL; a search snippet counts less), capped at 25.
    Unverified counts 0."""
    from flowscout.committee import official_source
    if any(not s.unverified and s.verified_via in ("fetched", "archive") and official_source(s.url, s.date, domain)
           for s in sources):
        return 25
    best: dict[str, int] = {}
    for s in sources:
        w = 0 if s.unverified else TIER_WEIGHTS.get(s.verified_via, 0)
        best[s.url] = max(best.get(s.url, 0), w)
    return min(25, sum(best.values()))


def deal_size_score(est: FlowIDEstimate) -> int:
    if est.mid >= 20000:
        return 20
    return round(20 * math.log10(1 + max(0, est.mid)) / math.log10(20001))


# Account value (shown instead of deal size): the Flowcode tier an idea could lead to, at PUBLIC prices only (the
# self-serve Growth plan on flowcode.com; the AWS Marketplace Enterprise list price). No private-demo prices.
TIERS = {"Pilot": (5, "a paid pilot"), "Growth": (12, "self-serve, $250/month"),
         "Enterprise": (20, "$144K/year list, 20K FlowIDs/month")}


def account_tier(opp: Opportunity) -> tuple[str, int, str]:
    """(tier, points, label) by how far the idea can roll out: every unit, store or dealer, or a CRM connection, can
    grow into an Enterprise account; a digital or recurring channel into Growth; a one-off event stays a pilot."""
    from flowscout.owners import idea_type
    t = idea_type(opp)
    text = f"{opp.title} {opp.touchpoint} {opp.whats_happening}"  # "three seasons through 2029" recurs
    if t in ("packaging", "dealer_retail", "crm", "company_wide"):
        tier = "Enterprise"
    elif t == "online_promo" or re.search(r"\b(?:seasons?|through 20\d\d|annual|every|recurring)\b", text, re.I):
        tier = "Growth"
    else:
        tier = "Pilot"
    pts, label = TIERS[tier]
    return tier, pts, label


def score(opp: Opportunity, today: date, current_sources: list[Source], live: bool = False,
          domain: str | None = None) -> ScoreBreakdown:
    """Realism over novelty (Si, Hashimoto, Yang, "The Ideation-Execution Gap", ICLR 2026, arXiv 2506.20803: LLM
    ideas judged more novel lose more once executed): when an idea carries feasibility and actionability, fit counts
    20 and realism 10, instead of fit 30. Saved ideas without them score exactly as before."""
    fit = min(30, max(0, opp.fit_score))
    realism = 0
    if opp.feasibility is not None and opp.actionability is not None:
        fa = max(1, min(5, opp.feasibility)) + max(1, min(5, opp.actionability))
        fit, realism = round(fit * 2 / 3), round((fa - 2) / 8 * 10)
    timing = timing_score(opp, current_sources, today, live)
    evidence = evidence_score(opp.sources, domain)
    tier, value, tier_label = account_tier(opp)
    when = ("A live or upcoming campaign" if live else "An always-on touchpoint" if is_always_on(opp)
            else "Recent news" if timing >= 15 else "Older news" if timing else "No current news")
    proof = "confirmed on an official page" if evidence == 25 else "backed by press and trade sources" \
        if evidence >= 12 else "thinly sourced"
    grow = "a paid pilot" if tier == "Pilot" else f"a {tier} account ({tier_label})"
    why = f"{when}, {proof}; it could grow into {grow}."
    return ScoreBreakdown(recency=timing, fit=fit, evidence=evidence, deal_size=value, realism=realism,
                          tier=tier, why=why)


def evidence_confidence(opp: Opportunity, domain: str | None = None) -> str:
    """Confidence from the idea's shipped evidence, not the model's own guess: high = two or more shipped claims with
    at least one on a page-verified official source (the company's site or a press wire); medium = at least one shipped
    claim; low = none left after the shipping gate (Discovery, needs confirmation)."""
    from flowscout.committee import official_source
    if opp.no_support:
        return "low"
    claims = len(opp.whats_happening_cited) or (1 if opp.whats_happening.strip() else 0)
    if not claims:
        return "low"
    official = any(not s.unverified and s.verified_via in ("fetched", "archive") and official_source(s.url, s.date, domain)
                   for s in opp.sources)
    return "high" if claims >= 2 and official else "medium"
