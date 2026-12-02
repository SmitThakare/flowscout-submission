from typing import TypedDict

from flowscout.models import (BrandAssets, Campaign, Company, Contact, GlanceLine, Opportunity, Partner, RepKit,
                              RosterPerson, Signal, Touchpoint)


class RunState(TypedDict, total=False):
    query: str
    company: Company
    query_plan: dict[str, list[str]]
    raw_signals: list[Signal]
    signals: list[Signal]
    low_evidence_channels: list[str]
    retry_channels: list[str]
    retries: int
    touchpoints: list[Touchpoint]
    opportunities: list[Opportunity]
    campaigns: list[Campaign]
    contacts: list[Contact]
    roster: list[RosterPerson]  # Stage A: public + Apollo people (people_roster)
    partners: list[Partner]
    rep_kits: list[RepKit]
    brand: BrandAssets
    glance: list[GlanceLine]
    generated_opportunities: list[Opportunity]  # journeys_and_match output, before the skeptic and ground
    skeptic_stats: dict  # CoVe skeptic counts: sentences, revised, dropped, hedged, flagged
    ground_stats: dict  # unsourced-number filter counts
    gate_stats: dict  # live shipping gate: claims, moved, no_support (dropped ideas), judged, errors
    gate_verdicts: list[dict]  # judge verdicts per claim and source, saved under the run id
    errors: list[str]
    partial: bool
    partial_reason: str
    failed: bool
