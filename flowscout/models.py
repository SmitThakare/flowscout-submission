import datetime as _dt
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ControlledBy = Literal["brand", "retailer", "media", "partner"]
Confidence = Literal["high", "medium", "low"]
Tier = Literal["fetched", "search_citation", "archive"]
# Where a source's date came from: stated in the quote/page text (the model's date, verified), the page's
# publication metadata, a date in the URL path (url_month: /YYYY/MM/ only, stored as day 1 for recency),
# or none. Default "none" keeps stored runs loadable.
DateBasis = Literal["stated", "page_published", "url", "url_month", "live_page", "official", "none"]
PlayType = Literal["proven", "adjacent", "new"]
Stage = Literal["discover", "consider", "buy", "set_up", "own", "repurchase_refer"]
ChannelKind = Literal["physical", "digital", "both"]


class Source(BaseModel):
    url: str
    date: date | None
    quote: str
    verified_via: Tier | None = None
    title: str = ""  # the web-search citation's page title, when there is one
    excerpt: str = ""  # ~1,500 chars of the page around the quote, when the quote was verified on the page
    unverified: bool = False  # the page (or archive) loaded but the quote is not on it: scores nothing
    date_basis: DateBasis = "none"


class Company(BaseModel):
    input: str
    name: str
    domain: str | None
    parent: str | None
    segment: str
    status: Literal["ok", "ambiguous", "not_found"] = "ok"
    note: str = ""
    clarify: str = ""  # one question back to the user when the company isn't pinned down (item 8), never a guess


class Signal(BaseModel):
    id: str
    claim: str
    channel: str
    touchpoint: str
    controlled_by: ControlledBy
    source: Source
    confidence: Confidence
    conflict: bool = False
    conflict_with: list[str] = Field(default_factory=list)
    background: bool = False


class Touchpoint(BaseModel):
    id: str
    name: str
    lifecycle_stage: Stage
    controlled_by: ControlledBy
    status: Literal["existing", "new"]
    can_place_code: bool
    signal_ids: list[str]
    rationale: str
    channel_kind: ChannelKind = "physical"  # default keeps stored runs (before the field) loadable


class JourneyStep(BaseModel):
    order: int
    touchpoint_id: str
    action: str
    flowcode_products: list[str]
    data_captured: list[str]


class Assumption(BaseModel):
    name: str
    value: float
    source_url: str | None
    is_estimate: bool


class FlowIDEstimate(BaseModel):
    low: int
    mid: int
    high: int
    assumptions: list[Assumption]


class Precedent(BaseModel):
    brand: str
    industry: str
    result: str
    source_url: str


class ScoreBreakdown(BaseModel):
    recency: int = Field(ge=0, le=25)
    fit: int = Field(ge=0, le=30)
    evidence: int = Field(ge=0, le=25)
    deal_size: int = Field(ge=0, le=20)
    # 0-10 from the idea's feasibility + actionability (item 7); 0 for ideas saved before those existed, whose
    # fit keeps its full 30
    realism: int = Field(default=0, ge=0, le=10)
    # owner review Nov 29: `recency` is shown as Timing and `deal_size` as Account value (field names kept so saved
    # runs load); the tier an idea could lead to, and a one-line reason for the score
    tier: str = ""
    why: str = ""

    @property
    def total(self) -> int:
        return self.recency + self.fit + self.evidence + self.deal_size + self.realism


class CitedSentence(BaseModel):
    """One factual sentence of "What's happening" and the ids of the signals that support it."""
    sentence: str
    signal_ids: list[str] = Field(default_factory=list)


CommitteeRoleName = Literal["economic_buyer", "technical_evaluator", "champion", "blocker"]


class CommitteeRole(BaseModel):
    """A buying-committee role for one idea (practitioner practice, not research). `title` is the role the idea needs;
    a person is attached only when verified: a quote-verified contact with a matching title, confirmed on an official
    company source (company site or press-release wire) with a URL and a date."""
    role: CommitteeRoleName
    title: str
    person: str | None = None
    person_title: str | None = None
    source_url: str | None = None
    source_date: date | None = None
    verified: bool = False
    # B: people finding (flowscout/people.py); defaults keep saved runs loadable
    confidence: Literal["verified", "likely", "role_only"] = "role_only"
    person_org: str | None = None
    quote: str | None = None  # exact sentence naming the person with their title
    quote_on_page: bool = False


class RosterPerson(BaseModel):
    """One person in a company's roster (Stage A). Only name, title, region, source/provider and date are kept: never an
    email or a phone. `name` is "First L***" when Apollo masked the last name and no public source matched it."""
    name: str
    title: str
    region: str | None = None
    source_url: str | None = None  # the public source; None for an Apollo-only person
    source_date: date | None = None
    provider: Literal["public", "apollo", "public+apollo"]
    confidence: Literal["verified", "likely"]
    quote: str | None = None  # the public sentence naming them with their title


class Owner(BaseModel):
    """Who owns one idea (Stage A): the role the idea type needs, and the roster person filling it (None: role only)."""
    role: str
    idea_type: str
    person: RosterPerson | None = None
    reason: str = ""


class Opportunity(BaseModel):
    id: str
    rank: int = 0
    title: str
    touchpoint: str
    controlled_by: ControlledBy
    lifecycle_stage: Stage
    whats_happening: str
    why_flowcode: str
    flowcode_products: list[str]
    # Defaults keep stored runs (before these fields) loadable.
    whats_happening_cited: list[CitedSentence] = Field(default_factory=list)
    flowcode_play: str = ""  # one-line play for the page-one outline
    headline: str = ""  # business outcome + where, <= 12 words (flowscout/headlines.py); shown instead of the title
    subtitle: str = ""  # the how: Flowcode product + touchpoint, one line
    flowhub_variants: list[str] = Field(default_factory=list)  # e.g. ShopperHub; docs/catalog names only
    play_type: PlayType
    precedent: Precedent | None
    journey_steps: list[JourneyStep] = Field(default_factory=list)
    signal_ids: list[str]
    sources: list[Source]
    fit_rationale: str
    fit_score: int
    # 1-5 from journeys_and_match (item 7); None for ideas saved before these existed
    feasibility: int | None = None
    actionability: int | None = None
    buying_committee: list[CommitteeRole] = Field(default_factory=list)  # item 9
    owner: Owner | None = None  # Stage A: set by rank from the company roster
    discovery: bool = False  # depends on an unconfirmed future event; ranked below confirmed, owned activity
    tier: str = ""  # "Act now" | "Plan next" | "Needs confirmation" (rank.tier); "" for runs ranked before tiers
    needs: str = ""  # "Needs: <what to confirm>" for the Needs confirmation tier
    # shipping gate (flowscout/gate.py): claims that failed quote-on-page, date or the judge; shown folded, not scored
    unverified_cited: list[CitedSentence] = Field(default_factory=list)
    no_support: bool = False  # the gate left this idea with no supported claim
    trigger_id: str = ""  # a segment-trigger idea (flowscout/triggers.py): needs confirmation until a source dates it
    # False: anchored only in past events (no live/upcoming campaign, no recent source, no dated future trigger)
    timely: bool | None = None
    est_monthly_flowids: FlowIDEstimate
    suggested_package: str = ""
    buyer_role: str
    next_step: str
    confidence: Confidence
    score: int = 0
    score_breakdown: ScoreBreakdown | None = None

    @model_validator(mode="after")
    def _needs_a_dated_source(self) -> "Opportunity":
        if not any(s.date is not None for s in self.sources):
            raise ValueError("opportunity needs at least one source with a date")
        return self


class RunMeta(BaseModel):
    run_id: str
    company: str
    segment: str
    run_at: datetime
    searches: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    duration_s: float = 0.0
    partial: bool = False
    partial_reason: str = ""
    query_plan: dict[str, list[str]] = Field(default_factory=dict)
    profile: str = "full"  # "full" or "cheap" (FLOWSCOUT_PROFILE); runs saved before this were "full"


CampaignKind = Literal["sale", "launch", "sponsorship", "event", "community", "always_on"]
CampaignStatus = Literal["live", "upcoming", "recent", "past", "unknown"]
BuyingRole = Literal["marketing", "channel_retail", "partnerships", "ecommerce_crm", "regional_gm", "product",
                     "executive", "agency", "other"]
PartnerRole = Literal["agency", "retailer", "dealer", "tech", "media", "sponsor"]


class Campaign(BaseModel):
    id: str
    name: str
    kind: CampaignKind
    start: date | None = None  # only from a cited signal's date or stated text
    end: date | None = None
    channels: list[str] = Field(default_factory=list)
    signal_ids: list[str]
    status: CampaignStatus = "unknown"  # computed by code as of the run date
    latest_source: date | None = None  # newest cited source date; over 12 months old -> never shown as current
    pitch_window: str = ""  # computed by code


class Contact(BaseModel):
    """A public, work-related contact. Name and title are verified against a cited quote or page text."""
    name: str
    title: str
    org: str
    region: str | None = None
    focus: str = ""
    buying_role: BuyingRole = "other"
    signal_ids: list[str]
    relevance: str = ""  # the model's one-line "why them": a model note, not a fact
    last_seen: date | None = None  # newest dated cited source
    # True when last_seen is missing or older than 24 months: kept in the run JSON, never shown or exported.
    stale: bool = False
    partner: str | None = None  # an agency contact's Partner name
    opportunity_ids: list[str] = Field(default_factory=list)  # set after rank: best-fit contact per opportunity


class Partner(BaseModel):
    name: str
    role: PartnerRole
    what_they_did: str
    signal_ids: list[str]
    alternate_entry: bool = False  # agencies are an alternate way in
    contact_names: list[str] = Field(default_factory=list)


class Objection(BaseModel):
    objection: str
    answer: str


class EmailVariant(BaseModel):
    """One outreach email for one audience (C). to_name is None when only the role is known."""
    audience: Literal["economic_buyer", "champion", "owner"]
    to_name: str | None = None
    to_title: str | None = None
    confidence: Literal["verified", "likely", "role_only"] = "role_only"
    subject: str
    body: str


class RepKit(BaseModel):
    opportunity_id: str
    contact_name: str | None = None
    email_subject: str  # the economic-buyer email (kept for exports and older runs)
    email_body: str
    talk_track: list[str]
    objections: list[Objection]
    pilot: str
    emails: list[EmailVariant] = Field(default_factory=list)  # economic buyer, champion
    source: Literal["model", "template"] = "model"  # template = grounded fallback built from the idea itself


class Video(BaseModel):
    """A video from the company's own YouTube channel feed."""
    id: str
    title: str
    url: str
    date: _dt.date | None = None  # module-qualified: the field name shadows the type inside the class


class BrandAssets(BaseModel):
    """Read from the company's own website: the image it sets for link previews, its logo, its latest videos."""
    logo_url: str | None = None
    image_url: str | None = None
    videos: list[Video] = Field(default_factory=list)


GlanceLabel = Literal["What they sell", "How they sell", "Size", "Why Flowcode"]


class GlanceLine(BaseModel):
    """One line of the "At a glance" card, backed by the run's own signals."""
    label: GlanceLabel
    text: str
    signal_ids: list[str]


class CompanyRun(BaseModel):
    meta: RunMeta
    company: Company
    signals: list[Signal]
    touchpoints: list[Touchpoint]
    opportunities: list[Opportunity]
    low_evidence_channels: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    campaigns: list[Campaign] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    partners: list[Partner] = Field(default_factory=list)
    rep_kits: list[RepKit] = Field(default_factory=list)
    # Defaults keep runs saved before these fields loadable.
    brand: BrandAssets | None = None
    glance: list[GlanceLine] = Field(default_factory=list)
    # Ideas as journeys_and_match wrote them, before the skeptic and the ground filter (generated vs shipped evals).
    generated_opportunities: list[Opportunity] = Field(default_factory=list)
    filter_stats: dict = Field(default_factory=dict)  # {"skeptic": {...}, "ground": {...}} counts
    roster: list[RosterPerson] = Field(default_factory=list)  # Stage A: public + Apollo people, built once per run
