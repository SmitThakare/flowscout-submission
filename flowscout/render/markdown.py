"""CompanyRun -> the Markdown brief a Flowcode rep reads (layout from spec section 12, addendum section 3).

Page one is an outline: three lines per top-5 opportunity (what's happening, Flowcode play, estimated
FlowIDs). Details, the product x touchpoint coverage grid, journeys, touchpoints and evidence follow.
"""
import os
import re
from datetime import date, datetime, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flowscout.account import refresh_campaigns, visible_contacts
from flowscout.catalog.knowledge import docs_products
from flowscout.config import DEFAULT_TZ
from flowscout.render.account_view import (campaign_dates, key_numbers, kit_is_current, next_moves,
                                           opportunity_campaign, partner_contact_names, pitch_guidance)
from flowscout.models import CompanyRun, Opportunity, RunMeta, Signal, Source
from flowscout.scoring import is_weak_source

TOP_N = 5
QUOTE_MAX = 200
MAX_LINKS_PER_SENTENCE = 2
HUB = "FlowHubs™"
GRID_SKIP = {"Industry extras"}  # a grab-bag row in docs/flowcode.md, not one product
_MD_LINE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|[-*+\u2022][ \t]+)", re.M)
_MD_INLINE = re.compile(r"\*+|(?<!\w)_+|_+(?!\w)|\\|\|")
_NOTE_ID = re.compile(r":[a-z_]+-\d+$")
_TEAM_ESTIMATE = re.compile(r"\bteam estimate\b", re.I)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


_BARE_URL = re.compile(r"(?:https?://|www\.)\S+")
# Pictographs, dingbats, flags and variation selectors; leaves ™ ® – € etc. alone.
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def clean_quote(q: str) -> str:
    """One-line, markdown-free, truncated quote for display."""
    q = _MD_INLINE.sub(" ", _MD_LINE.sub("", q))
    q = _BARE_URL.sub(" ", q)
    q = _EMOJI.sub(" ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q if len(q) <= QUOTE_MAX else q[:QUOTE_MAX].rstrip() + "\u2026"


def group_notes(errors: list[str]) -> list[tuple[str, int]]:
    """Collapse per-signal notes (type:<signal-id>) into (type, count), first-seen order."""
    counts: dict[str, int] = {}
    for e in errors:
        key = _NOTE_ID.sub("", e)
        counts[key] = counts.get(key, 0) + 1
    return list(counts.items())


def first_dated_source(opp: Opportunity, signals: list[Signal] | None = None) -> Source | None:
    """The headline link: a current source (dated, not background) first, otherwise any dated source.

    Weak sources (personal profiles, deal aggregators) are never the headline: None if only they are dated."""
    background = {(s.source.url, s.source.quote) for s in signals or [] if s.background}
    dated = [s for s in opp.sources if s.date is not None and not is_weak_source(s.url)]
    return next((s for s in dated if (s.url, s.quote) not in background), dated[0] if dated else None)


def model_estimate(text: str) -> str:
    """Stored runs may say "team estimate"; these numbers are the model's."""
    return _TEAM_ESTIMATE.sub("model estimate", text)


def brief_zone() -> ZoneInfo:
    """FLOWSCOUT_TZ (an IANA zone name), else DEFAULT_TZ; an unknown name falls back to DEFAULT_TZ."""
    try:
        return ZoneInfo(os.environ.get("FLOWSCOUT_TZ") or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)


def local_time(at: datetime) -> datetime:
    """A stored timestamp (UTC; naive means UTC) in the brief's zone."""
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(brief_zone())


def run_date(meta: RunMeta) -> date:
    """The run's date in the brief's zone (FLOWSCOUT_TZ), never the UTC date."""
    return local_time(meta.run_at).date()


def flowid_range(opp: Opportunity) -> str:
    e = opp.est_monthly_flowids
    return f"est. {e.low:,}–{e.high:,} FlowIDs/mo (model estimate)"


def flowid_span(opp: Opportunity) -> str:
    e = opp.est_monthly_flowids
    return f"{e.low:,}–{e.high:,} (model estimate)"


def host(url: str) -> str:
    return (urlparse(url).hostname or url).removeprefix("www.")


def num(v: float) -> str:
    return f"{v:,.0f}" if v >= 1000 else f"{v:g}"


_BASIS_LABEL = {"page_published": "page date", "url": "URL date"}


def date_label(s: Source) -> str:
    """"2025-05-30", or "2025-05-30, page date" / "…, URL date" when the date is the page's own, not stated;
    "2025-05, URL month" when the URL gives only a month (stored as day 1 for recency only)."""
    if s.date_basis == "official":  # a segment trigger's official page (rule or event), checked by the gate
        return f"{s.date.isoformat()}, official page" if s.date else "official page, undated"
    if s.date is None:
        return "undated"
    if s.date_basis == "live_page":  # undated own-domain page fetched in the last 30 days (shipping gate)
        return "live page, undated"
    if s.date_basis == "url_month":
        return f"{s.date:%Y-%m}, URL month"
    basis = _BASIS_LABEL.get(s.date_basis)
    return f"{s.date.isoformat()}, {basis}" if basis else s.date.isoformat()


def source_link(s: Source) -> str:
    return f"[{host(s.url)}]({s.url}) ({date_label(s)})"


def weak_last(sources: list[Source]) -> list[Source]:
    return sorted(sources, key=lambda s: is_weak_source(s.url))  # stable


def cited_sentences(opp: Opportunity, signals: list[Signal]) -> list[tuple[str, list[Source]]]:
    """(sentence, its sources) for "What's happening": per-sentence citations when the run has them
    (weak sources last, at most MAX_LINKS_PER_SENTENCE); stored runs get the whole text + headline link."""
    if not opp.whats_happening_cited:
        src = first_dated_source(opp, signals)
        return [(opp.whats_happening, [src] if src else [])]
    by_id = {s.id: s.source for s in signals}
    out = []
    for c in opp.whats_happening_cited:
        seen: dict[str, Source] = {}
        for i in c.signal_ids:
            if i in by_id and by_id[i].url not in seen:
                seen[by_id[i].url] = by_id[i]
        out.append((c.sentence, weak_last(list(seen.values()))[:MAX_LINKS_PER_SENTENCE]))
    return out


def happening_text(opp: Opportunity, signals: list[Signal]) -> str:
    if not opp.whats_happening_cited:
        (text, srcs), = cited_sentences(opp, signals)
        return f"{text} Source: {source_link(srcs[0])}" if srcs else text
    parts = []
    for sentence, srcs in cited_sentences(opp, signals):
        links = "; ".join(source_link(s) + (", weak source" if is_weak_source(s.url) else "") for s in srcs)
        parts.append(f"{sentence} ({links})" if links else sentence)
    return " ".join(parts)


def product_labels(opp: Opportunity) -> list[str]:
    variants = ", ".join(opp.flowhub_variants)
    return [f"{p} ({variants})" if p == HUB and variants else p for p in opp.flowcode_products]


def products_text(opp: Opportunity) -> str:
    return ", ".join(product_labels(opp))


def play_line(opp: Opportunity) -> str:
    """One-line Flowcode play; stored runs without one use why_flowcode's first sentence that names a
    product (skipping "these are proposed touchpoints" preambles)."""
    play = opp.flowcode_play.strip()
    if not play:
        sentences = _SENTENCE_END.split(opp.why_flowcode.strip())
        names = [re.sub(r"[™®]", "", p).lower() for p in opp.flowcode_products]
        play = next((s for s in sentences if any(n in re.sub(r"[™®]", "", s).lower() for n in names)),
                    next((s for s in sentences if "proposed" not in s.lower()), sentences[0]))
    return play


def play_text(opp: Opportunity) -> str:
    return f"{play_line(opp)} ({products_text(opp)})"


def assumptions_text(opp: Opportunity) -> str:
    parts = []
    for a in opp.est_monthly_flowids.assumptions:
        link = f" ([{host(a.source_url)}]({a.source_url}))" if a.source_url else ""
        mark = " (model estimate)" if a.is_estimate or not link else ""
        parts.append(f"{model_estimate(a.name)} {num(a.value)}{link}{mark}")
    return "; ".join(parts) or "none stated"


def grid_products() -> list[str]:
    return [p["name"] for p in docs_products() if p["name"] not in GRID_SKIP]


def coverage(run: CompanyRun) -> tuple[list[str], list[tuple[str, set[str]]]]:
    """Product x touchpoint grid: rows are the touchpoints opportunities use (journey steps, or the
    primary touchpoint of a single-touchpoint opportunity), columns the canonical products."""
    names = {t.id: t.name for t in run.touchpoints}
    rows: dict[str, set[str]] = {}
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        uses = ([(names.get(s.touchpoint_id, s.touchpoint_id), s.flowcode_products) for s in o.journey_steps]
                or [(o.touchpoint, o.flowcode_products)])
        for tp, products in uses:
            rows.setdefault(tp, set()).update(products)
    return grid_products(), list(rows.items())


def short_name(name: str) -> str:
    """"Claudia M." for a last name Apollo masked ("Claudia M***"); a full name is unchanged. Still never a guess."""
    return re.sub(r"\b(\w)\*+\w*$", r"\1.", name or "")


def person_source(p) -> str:
    """One quiet word for where a person comes from: the public site, or Apollo."""
    return host(p.source_url) if p.source_url else "Apollo"


def roster_line(p) -> str:
    """"Ryan Kong, General Manager, Europe Division · tmcnet.com" or "Claudia M., Director of Sales · Apollo"."""
    region = f" ({p.region})" if p.region and p.region.lower() not in p.title.lower() else ""
    verified = " · confirmed (public source)" if p.confidence == "verified" else " · likely (Apollo)" if p.provider == "apollo" else " · likely"
    return f"{short_name(p.name)}, {p.title}{region} · {person_source(p)}{verified}"


_GROUPS = [("Leadership", r"\b(ceo|cto|cfo|coo|chief|president|founder|vice president|vp)\b"),
           ("Sales & channel", r"\b(sales|retail|dealer|channel|distributor|account|country)\b"),
           ("Marketing & e-commerce", r"\b(marketing|brand|e-?commerce|digital|growth|social|content|pr)\b")]


def roster_groups(run: CompanyRun) -> tuple[list, list]:
    """(owners, groups): the people who own a top idea, with the ranks they own, first; everyone else grouped by
    function (Leadership, Sales & channel, Marketing & e-commerce, Other), in roster order."""
    owned: dict[str, list[int]] = {}
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        if o.owner is not None and o.owner.person is not None:
            owned.setdefault(o.owner.person.name, []).append(o.rank)
    owners = [(p, owned[p.name]) for p in run.roster if p.name in owned]
    groups: dict[str, list] = {g: [] for g, _ in _GROUPS} | {"Other": []}
    for p in run.roster:
        if p.name in owned:
            continue
        g = next((g for g, rx in _GROUPS if re.search(rx, p.title, re.I)), "Other")
        groups[g].append(p)
    return owners, [(g, ps) for g, ps in groups.items() if ps]


def owner_line(o: Opportunity) -> str:
    w = o.owner
    if w is None:
        return ""
    if w.person is None:
        return f"Owner: {w.role} (role only)"
    return f"Owner: **{short_name(w.person.name)}**, {w.person.title} · {person_source(w.person)}" + \
        (" · confirmed (public source)" if w.person.confidence == "verified" else "")


def _outline(opp: Opportunity, signals: list[Signal]) -> str:
    lines = [
        f"### {opp.rank}. {opp.headline or opp.title}",
        f"- **What's happening:** {happening_text(opp, signals)}",
        f"- **Flowcode play:** {play_text(opp)}",
        f"- **Est. FlowIDs/mo:** {flowid_span(opp)} · score {opp.score} · `{opp.play_type}`"
        + (f" · {opp.tier}" if opp.tier else ""),
    ]
    if opp.needs:
        lines.append(f"- **{opp.needs}**")
    if opp.owner is not None:
        lines.append(f"- {owner_line(opp)}")
    return "\n".join(lines + [""])


def _details(opp: Opportunity) -> str:
    lines = [
        f"### {opp.rank}. {opp.headline or opp.title}",
        f"`{opp.play_type}` · score {opp.score} · {flowid_range(opp)}",
        "",
        f"**Why Flowcode:** {opp.why_flowcode}",
        "",
        f"**Assumptions:** {assumptions_text(opp)}",
        "",
    ]
    if opp.suggested_package:
        lines += [f"**Suggested package:** {opp.suggested_package}", ""]
    if opp.precedent:
        p = opp.precedent
        lines += [f"**Precedent:** {p.brand}: {p.result} ([{host(p.source_url)}]({p.source_url}))", ""]
    lines += [f"**Next step:** {opp.next_step} · Buyer: {opp.buyer_role}", ""]
    return "\n".join(lines)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _first_source(run: CompanyRun, ids: list[str]) -> str:
    by_id = {s.id: s.source for s in run.signals}
    srcs = weak_last([by_id[i] for i in ids if i in by_id])
    return source_link(srcs[0]) if srcs else "no source"


def overview_section(run: CompanyRun, opps: list[Opportunity], today: date) -> list[str]:
    out = ["## Overview", ""]
    if not opps:
        return out + ["No opportunities found in this research.", ""]
    n = len(run.touchpoints)
    parent = f" ({run.company.parent})" if run.company.parent else ""
    out += [f"Flowscout found {len(opps)} sourced opportunities where Flowcode could help {run.company.name}"
            f"{parent}, across {n} touchpoints. The strongest: {opps[0].headline or opps[0].title}.", ""]
    out += [f"- {k}: {v}" for k, v in key_numbers(run, today).items()] + [""]
    out += ["### Your next three moves", ""]
    for index, m in enumerate(next_moves(run, today), 1):
        who = (f"{short_name(m.owner.person.name)}, {m.owner.person.title}" if m.owner and m.owner.person
               else f"{m.owner.role} (role only)" if m.owner
               else f"{m.contact.name}, {m.contact.title}" if m.contact
               else f"No current contact found — start with {m.role_hint}")
        camp = f" · {m.campaign.name} ({m.campaign.status})" if m.campaign else ""
        out.append(f"{index}. **{m.title}** — {who}{camp} · {pitch_guidance(m)}")
        if m.next_step:
            out.append(f"   Next step: {m.next_step}")
    out.append("")
    return out


def campaign_section(run: CompanyRun, today: date) -> list[str]:
    """One line per campaign, status and pitch window as of `today`, linked to the opportunity it supports."""
    if not run.campaigns:
        return []
    opp_titles: dict[str, list[str]] = {}
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        c = opportunity_campaign(run, o, today)
        if c:
            opp_titles.setdefault(c.id, []).append(o.title)
    out = ["## Campaign timeline", ""]
    for c in refresh_campaigns(run.campaigns, today):
        chans = f" · {', '.join(c.channels)}" if c.channels else ""
        pitch = f" · pitch: {c.pitch_window}" if c.pitch_window else ""
        deals = f" · for: {'; '.join(opp_titles[c.id])}" if c.id in opp_titles else ""
        out.append(f"- **{c.name}** ({c.status}, {campaign_dates(c, today, iso=True)}){chans}{pitch}{deals}"
                   f" · {_first_source(run, c.signal_ids)}")
    return out + [""]


def people_section(run: CompanyRun, today: date) -> list[str]:
    """Only contacts with a dated source in the last 24 months; no others are ever shown."""
    people = visible_contacts(run.contacts, today)
    owners, groups = roster_groups(run)
    if not people and not run.roster:
        return []
    titles = {o.id: o.title for o in run.opportunities}
    out = ["## People to contact", ""]
    if owners:
        out += ["### Owners of the top ideas", ""]
        out += [f"- {roster_line(p)} · owns {', '.join(f'#{r}' for r in ranks)}" for p, ranks in owners] + [""]
    if groups:
        n = sum(len(ps) for _, ps in groups)
        out += [f"### Other people found ({n})", "", "Public sources and Apollo People Search (Apollo hides most last "
                "names; names and titles only).", ""]
        for g, ps in groups:
            out += [f"**{g}:** " + "; ".join(roster_line(p) for p in ps), ""]
    if not people:
        return out
    for c in people:
        region = f" ({c.region})" if c.region else ""
        why = (f" · focus (model note): {c.focus}" if c.focus else "") + (
            f" · why them (model note): {c.relevance}" if c.relevance else "")
        deals = [titles[i] for i in c.opportunity_ids if i in titles]
        fit = f" · for: {'; '.join(deals)}" if deals else ""
        agency = f" · agency, partner of {c.partner}" if c.buying_role == "agency" and c.partner else ""
        out.append(f"- **{c.name}**, {c.title}, {c.org}{region} · {c.buying_role}{agency}{why}{fit}"
                   f" · {_first_source(run, c.signal_ids)}")
    return out + [""]


def partners_section(run: CompanyRun, today: date) -> list[str]:
    if not run.partners:
        return []
    out = ["## Partners & case studies", ""]
    contacts = visible_contacts(run.contacts, today)
    for p in run.partners:
        alt = " · alternate entry point" if p.alternate_entry else ""
        names = partner_contact_names(p, contacts)
        who = f" · contacts: {', '.join(names)}" if names else ""
        out.append(f"- **{p.name}** · {p.role}{alt}: {p.what_they_did}{who} · {_first_source(run, p.signal_ids)}")
    return out + [""]


def rep_kit_section(run: CompanyRun, today: date) -> list[str]:
    if not run.rep_kits:
        return []
    titles = {o.id: o.title for o in run.opportunities}
    out = ["## Rep kit", "", "Draft for review — check before sending.", ""]
    for k in run.rep_kits:
        out += [f"### {titles.get(k.opportunity_id, k.opportunity_id)}", ""]
        if not kit_is_current(k, run, today):
            out += ["Refresh the account research to generate a current outreach draft.", ""]
            continue
        e = k.emails[0] if k.emails else None
        if e is not None:
            to = f"{e.to_name}, {e.to_title} ({e.confidence})" if e.to_name else f"{e.to_title} (role only)"
            out += [f"To: {to}" + (" · grounded template" if k.source == "template" else ""), ""]
        elif k.contact_name:
            out += [f"To: {k.contact_name}", ""]
        out += [f"Subject: {k.email_subject}", "", k.email_body, "", "Talk track:"]
        out += [f"- {t}" for t in k.talk_track]
        out += ["", "Objections:"] + [f"- {o.objection} → {o.answer}" for o in k.objections]
        out += ["", f"Pilot: {k.pilot}", ""]
    return out


def render_markdown(run: CompanyRun, today: date | None = None) -> str:
    """Account-plan order: Overview, Top 5, Campaign timeline, People, Partners, Rep kit, Research appendix."""
    today = today or date.today()
    from flowscout.render.account_view import plan_view
    run = plan_view(run)
    m = run.meta
    head = f"{m.segment} · {run_date(m).isoformat()} · cost ${m.cost_usd:.2f}"
    out = [f"# {run.company.name} — Flowcode opportunities", "", head, ""]
    if m.partial:
        out += [f"> **Partial run:** {m.partial_reason or 'incomplete'}. Results below are what was found.", ""]

    opps = sorted(run.opportunities, key=lambda o: o.rank)
    out += overview_section(run, opps, today)
    out += ["## Top 5", ""]
    out += [_outline(o, run.signals) for o in opps[:TOP_N]] or ["No opportunities found.", ""]
    out += campaign_section(run, today) + people_section(run, today) + partners_section(run, today)
    out += rep_kit_section(run, today)

    out += ["## Research appendix", ""]
    if opps:
        out += ["## Details", ""] + [_details(o) for o in opps[:TOP_N]]

    if len(opps) > TOP_N:
        out += ["## All opportunities", ""]
        for o in opps[TOP_N:]:
            out += [f"{o.rank}. **{o.title}** · `{o.play_type}` · score {o.score} · {flowid_range(o)}"
                    f" · {o.next_step}", f"   Flowcode play: {play_text(o)}",
                    f"   Assumptions: {assumptions_text(o)}"]
        out.append("")

    cols, rows = coverage(run)
    if rows:
        out += ["## Product × touchpoint coverage", "",
                "| Touchpoint | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
        out += ["| " + _cell(tp) + " | " + " | ".join("✓" if c in used else "" for c in cols) + " |"
                for tp, used in rows]
        out.append("")

    tp_names = {t.id: t.name for t in run.touchpoints}
    journeys = [o for o in opps if o.journey_steps]
    if journeys:
        out += ["## Journeys", ""]
        for o in journeys:
            out += [f"### {o.title}", ""]
            for s in sorted(o.journey_steps, key=lambda s: s.order):
                captured = f" (captures: {', '.join(s.data_captured)})" if s.data_captured else ""
                products = f" [{', '.join(s.flowcode_products)}]" if s.flowcode_products else ""
                out.append(f"{s.order}. **{tp_names.get(s.touchpoint_id, s.touchpoint_id)}**{products}: "
                           f"{s.action}{captured}")
            out.append("")

    if run.touchpoints:
        out += ["## Touchpoint map", "", "| Touchpoint | Stage | Channel | Controlled by | Existing/new |",
                "|---|---|---|---|---|"]
        out += [f"| {_cell(t.name)} | {t.lifecycle_stage} | {t.channel_kind} | {t.controlled_by} | {t.status} |"
                for t in run.touchpoints]
        out.append("")

    out += ["## Evidence", ""]
    for s in sorted(run.signals, key=lambda s: is_weak_source(s.source.url)):
        src = s.source
        flag = f" **conflict with {', '.join(s.conflict_with) or 'another signal'}**" if s.conflict else ""
        bg = " (background)" if s.background else ""
        weak = " · weak source" if is_weak_source(src.url) else ""
        out.append(f"- {s.claim}{bg}{flag}: {source_link(src)} · tier {src.verified_via or 'unverified'}{weak}"
                   f" · \"{clean_quote(src.quote)}\"")
    if not run.signals:
        out.append("No verified evidence.")
    out.append("")

    out += ["## Low-evidence channels", ""]
    out += [f"- {c}" for c in run.low_evidence_channels] or ["None."]
    out.append("")

    out += ["## Run cost", "",
            f"- Searches: {m.searches}",
            f"- Tokens: {m.input_tokens:,} in, {m.output_tokens:,} out, {m.cache_read_tokens:,} cached",
            f"- Cost: ${m.cost_usd:.2f}",
            f"- Duration: {m.duration_s:.0f}s", ""]

    if run.errors:
        out += ["## Run notes", ""] + [f"- {k} \u00d7 {n}" for k, n in group_notes(run.errors)] + [""]
    return "\n".join(out)
