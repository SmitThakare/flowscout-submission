"""Stage A: a company-level people roster (public sources + Apollo People Search) and one owner per idea.

- Public people need an allowed source quoting them with their title (flowscout/people.py rules).
- Apollo masks last names ("Ko***g"). A masked name is unmasked ONLY by a public source with the same first name, a
  last name fitting the mask, and a compatible title or region; never guessed. Unmatched: "Ryan K***, Title (Apollo)".
- Confidence: verified = named with title in a public source <= 12 months; likely = Apollo-only or older.
- The owner follows the idea type (dealer/retail, online/promo, events, packaging, CRM) and the idea's region;
  the CEO only for company-wide ideas; no match -> role only, never a CEO default.
- Only name, title, region, source/provider and date are stored: no emails or phones anywhere.
"""
from datetime import date
from types import SimpleNamespace

from flowscout.enrichment import EnrichedPerson
from flowscout.models import Company, Contact, FlowIDEstimate, Opportunity, RosterPerson, Signal, Source
from flowscout.owners import idea_regions, idea_type, pick_owner
from flowscout.roster import build_roster, masked_parts, region_label, region_tags, unmask

TODAY = date(2026, 11, 28)
DOMAIN = "navimow.com"


def sig(sid, url, quote, d=date(2026, 10, 1), via="fetched"):
    return Signal(id=sid, claim="c", channel="people", touchpoint="t", controlled_by="brand", confidence="high",
                  source=Source(url=url, date=d, quote=quote, verified_via=via))


def contact(name, title, sid, region=None):
    return Contact(name=name, title=title, org="Navimow", region=region, signal_ids=[sid], last_seen=date(2026, 10, 1))


def apollo(name, title, d=date(2026, 11, 1)):
    return EnrichedPerson(name=name, title=title, org="Segway Navimow", provider="apollo", date=d)


def person(name, title, conf="likely", provider="apollo", region=None):
    return RosterPerson(name=name, title=title, region=region, provider=provider, confidence=conf,
                        source_url=None if provider == "apollo" else "https://navimow.com/x",
                        source_date=date(2026, 10, 1))


def opp(title, touchpoint="t", play="p", whats="w"):
    return Opportunity(id="o1", title=title, touchpoint=touchpoint, controlled_by="brand", lifecycle_stage="discover",
                       whats_happening=whats, why_flowcode="w", flowcode_products=["Flowcodes"], flowcode_play=play,
                       play_type="new", precedent=None, signal_ids=[], sources=[Source(url="https://x", date=TODAY,
                                                                                       quote="q")],
                       fit_rationale="r", fit_score=10, est_monthly_flowids=FlowIDEstimate(low=1, mid=2, high=3,
                                                                                         assumptions=[]),
                       buyer_role="b", next_step="n", confidence="medium")


# ---- regions and masked names

def test_region_tags_include_the_parent_region():
    assert region_tags("General Manager Europe") == {"eu"}
    assert region_tags("General Manager of DACH") == {"dach", "eu"}
    assert {"france", "italy", "spain", "portugal", "eu"} <= region_tags("Channel Marketing Manager - France, Italy, "
                                                                         "Spain, Portugal")
    assert region_tags("US Marketing") == {"us"} and region_tags("North America GM") == {"us"}
    assert region_tags("Marketing Specialist") == set()
    assert region_label("Channel Marketing Manager - France, Italy") == "France, Italy"
    assert region_label("EU BU General Manager") == "Europe"


def test_masked_parts():
    assert masked_parts("Ryan Ko***g") == ("Ryan", "Ko", "g")
    assert masked_parts("Ryan Xie") is None  # not masked


# ---- unmasking: only by a matching public source

def test_unmask_by_first_name_mask_and_title():
    pub = [person("Ryan Kong", "EU BU General Manager", "verified", "public"),
           person("Ryan Lee", "Product Manager", "verified", "public")]
    assert unmask(apollo("Ryan Ko***g", "General Manager Europe"), pub).name == "Ryan Kong"


def test_unmask_refuses_a_mismatched_title_and_region_or_mask():
    pub = [person("Ryan Kong", "Head of Legal, US", "verified", "public")]
    assert unmask(apollo("Ryan Ko***g", "General Manager Europe"), pub) is None  # no shared title word or region
    pub = [person("Ryan Kim", "EU BU General Manager", "verified", "public")]
    assert unmask(apollo("Ryan Ko***g", "General Manager Europe"), pub) is None  # "Kim" doesn't fit "Ko***g"
    pub = [person("Ryan Kong", "EU General Manager", "verified", "public"),
           person("Ryan Koenig", "General Manager Europe", "likely", "public")]
    assert unmask(apollo("Ryan Ko***g", "General Manager Europe"), pub) is None  # two fits: ambiguous, no guess


def test_build_roster_merges_unmasks_and_masks_the_rest():
    s = sig("pr", "https://www.prnewswire.co.uk/news-releases/x",
            "\"France is strategic,\" said Ryan Kong , EU BU General Manager at Segway Navimow.")
    contacts = [contact("Ryan Kong", "EU BU General Manager", "pr")]
    people = [apollo("Ryan Ko***g", "General Manager Europe"), apollo("Claudia Ma***z", "Director of Sales, "
                                                                     "Distributor & Dealer Channel"),
              apollo("Colin Li", "Marketing Manager")]
    roster = build_roster(contacts, {"pr": s}, DOMAIN, people, TODAY)
    by = {p.name: p for p in roster}
    kong = by["Ryan Kong"]
    assert kong.provider == "public+apollo" and kong.confidence == "verified" and kong.region == "Europe"
    assert kong.source_url == s.source.url and kong.source_date == date(2026, 10, 1)
    assert "Kong, EU" in kong.quote and " ," not in kong.quote  # "Ryan Kong , EU" spacing fixed
    assert by["Claudia M***"].provider == "apollo" and by["Claudia M***"].confidence == "likely"
    assert by["Colin Li"].confidence == "likely"  # Apollo gave the full name: not a guess, still Apollo-only
    assert not any("*" in p.name and p.provider != "apollo" for p in roster)
    assert set(RosterPerson.model_fields) == {"name", "title", "region", "source_url", "source_date", "provider",
                                              "confidence", "quote"}  # no email or phone fields


def test_a_person_named_with_their_title_in_a_public_source_is_confirmed_unless_the_source_is_old():
    # owner rule (Nov 29): named with title in a public source within 12 months = confirmed (public source)
    s = sig("t", "https://fairsonline.org/x", "Ryan Kong, EU BU General Manager, called France strategic.",
            via="search_citation")
    [p] = build_roster([contact("Ryan Kong", "EU BU General Manager", "t")], {"t": s}, DOMAIN, [], TODAY)
    assert p.confidence == "verified" and p.provider == "public"
    old = sig("t", "https://fairsonline.org/x", "Ryan Kong, EU BU General Manager, called France strategic.",
              d=date(2025, 6, 1))
    [p] = build_roster([contact("Ryan Kong", "EU BU General Manager", "t")], {"t": old}, DOMAIN, [], TODAY)
    assert p.confidence == "likely"


def test_saved_public_people_are_re_confirmed_by_the_same_rule():
    from flowscout.roster import public_confidence
    p = person("Ryan Kong", "General Manager, Europe Division", "likely", "public+apollo", "Europe")
    p = p.model_copy(update={"quote": "Ryan Kong, General Manager of the Europe Division, said ..."})
    assert public_confidence(p, TODAY).confidence == "verified"
    assert public_confidence(person("Claudia M***", "Director of Sales"), TODAY).confidence == "likely"  # Apollo only


def test_forbidden_sources_never_enter_the_roster():
    s = sig("li", "https://www.linkedin.com/in/ryan", "Ryan Kong, EU BU General Manager at Segway Navimow.")
    assert build_roster([contact("Ryan Kong", "EU BU General Manager", "li")], {"li": s}, DOMAIN, [], TODAY) == []


# ---- owner per idea

ROSTER = [person("George Ren", "CEO at Segway Navimow", "verified", "public"),
          person("Ryan Kong", "EU BU General Manager", "verified", "public+apollo", "Europe"),
          person("Antoine C***", "Channel Marketing Manager - France, Italy, Spain, Portugal"),
          person("Claudia M***", "Director of Sales, Distributor & Dealer Channel"),
          person("Xiaohua Gao", "Product Marketing"),
          person("Zhijie Lin", "US Marketing"),
          person("Colin Li", "E-commerce Manager")]


def test_idea_types():
    assert idea_type(opp("US dealer counter card with dealer-unique Flowcodes")) == "dealer_retail"
    assert idea_type(opp("Prime Day 2027 FlowURLs in email and social sale links")) == "online_promo"
    assert idea_type(opp("CES 2027 booth codes to a launch notify list")) == "events"
    assert idea_type(opp("Automower V iQ box and device label: setup code")) == "packaging"
    assert idea_type(opp("Route demo requests into the CRM with lead routing")) == "crm"
    assert idea_type(opp("Company-wide Flowcode rollout across all channels")) == "company_wide"


def test_idea_regions():
    assert idea_regions(opp("Pitch Ranking FlowURLs to a French dealer locator")) >= {"france", "eu"}
    assert idea_regions(opp("EU battery-label QR readiness")) == {"eu"}
    assert idea_regions(opp("US dealer counter card")) == {"us"}


def test_owner_follows_type_and_region_never_the_ceo_by_default():
    o = pick_owner(opp("French dealer locator FlowURLs for TOP 14 fans"), ROSTER)
    assert o.idea_type == "dealer_retail" and o.person.name == "Antoine C***"  # France-specific channel person
    # a US idea with no US channel person goes to US marketing; a dealer idea with no region to the dealer director
    assert pick_owner(opp("US dealer counter card"), ROSTER).person.name == "Zhijie Lin"
    assert pick_owner(opp("Dealer counter card for golf courses"), ROSTER).person.name == "Claudia M***"
    assert pick_owner(opp("Prime Day 2027 sale links"), ROSTER).person.name == "Colin Li"
    assert pick_owner(opp("Box and device label setup code"), ROSTER).person.name == "Xiaohua Gao"
    # EU idea with no EU product person: the EU general manager
    assert pick_owner(opp("EU battery-label QR readiness for the H5 Pro"), ROSTER).person.name == "Ryan Kong"
    # events in Europe, no events person: the EU GM, not the CEO
    assert pick_owner(opp("Terranox demo codes at the next GaLaBau trade show"), ROSTER).person.name == "Ryan Kong"
    # no match at all: role only
    o = pick_owner(opp("Route leads into the CRM"), ROSTER)
    assert o.person is None and "marketing operations" in o.role.lower()
    assert pick_owner(opp("Company-wide Flowcode rollout"), ROSTER).person.name == "George Ren"


def test_pan_eu_lead_beats_a_country_lead_for_an_eu_wide_idea_and_public_beats_apollo_on_ties():
    roster = [person("Ryan Xie", "General Manager of DACH"),
              person("Ryan Kong", "General Manager", "likely", "public+apollo", "Europe")]
    assert pick_owner(opp("Terranox demo codes at the next GaLaBau trade show"), roster).person.name == "Ryan Kong"
    roster.append(person("Sophie T***", "Country Manager France"))
    assert pick_owner(opp("French model finder for TOP 14 fans"), roster).person.name == "Sophie T***"


def test_people_from_other_regions_never_own_a_us_idea_and_us_marketing_beats_a_multi_region_gm():
    roster = [person("Sara A***", "Roborock Türkiye Country Manager"), person("Chun-Jui C***", "Marketing Manager, "
                                                                                         "Taiwan"),
              person("Yolanda W***", "General Manager, Europe and Americas"),
              person("Nicole Han", "Head of Americas Marketing")]
    o = opp("Saros 20 Black Friday-to-dock journey from the US sale page")
    assert pick_owner(o, roster).person.name == "Nicole Han"
    assert pick_owner(opp("Black Friday journey in the US and Europe"), roster).person.name == "Yolanda W***"
    assert pick_owner(opp("Box-face quiz at Best Buy"), [roster[0], roster[1]]).person is None
    assert idea_regions(opp("Box-face quiz at Best Buy")) == {"us"}
    assert idea_type(opp("Mall pop-up demo stations")) == "events"


def test_roster_keeps_only_the_companys_own_people():
    q1 = "\"Big year,\" said Max Hamilton, Executive Commercial Director at DP World Tour."
    q2 = "\"Dealers first,\" said Richard Bennett, director of sales, Husqvarna."
    by_id = {"a": sig("a", "https://www.prnewswire.com/a", q1), "b": sig("b", "https://www.prnewswire.com/b", q2)}
    cs = [Contact(name="Max Hamilton", title="Executive Commercial Director", org="DP World Tour", signal_ids=["a"],
                  last_seen=date(2026, 10, 1)),
          Contact(name="Richard Bennett", title="director of sales", org="Husqvarna North America",
                  signal_ids=["b"], last_seen=date(2026, 10, 1))]
    roster = build_roster(cs, by_id, "husqvarna.com", [], TODAY, company="Husqvarna Group")
    assert [p.name for p in roster] == ["Richard Bennett"]


def test_owner_skips_people_from_another_region():
    roster = [person("Zhijie Lin", "US Marketing")]
    assert pick_owner(opp("EU battery-label QR readiness"), roster).person is None


# ---- the node

def test_people_roster_node_calls_each_provider_per_owner_role_and_records_failures():
    calls = []

    class Prov:
        name = "apollo"

        def people(self, domain, titles, seniorities=None):
            calls.append((domain, tuple(titles)))
            if len(calls) == 2:
                raise RuntimeError("HTTP 429")
            return [apollo("Claudia Ma***z", "Director of Sales, Distributor & Dealer Channel")]

    from flowscout.nodes.people_roster import people_roster
    state = {"company": Company(input="Navimow", name="Navimow", domain=DOMAIN, parent=None, segment="s"),
             "contacts": [], "signals": [], "errors": []}
    out = people_roster(state, SimpleNamespace(people_providers=[Prov()]))
    assert len(calls) >= 5 and all(c[0] == DOMAIN for c in calls)
    assert [p.name for p in out["roster"]] == ["Claudia M***"]  # deduplicated across calls
    assert any(e.startswith("people_roster:apollo:") for e in out["errors"])


def test_people_roster_tries_the_group_domain_when_the_main_domain_is_thin_and_keeps_only_the_companys_people():
    seen = []

    class Prov:
        name = "apollo"

        def people(self, domain, titles, seniorities=None):
            seen.append(domain)
            if domain == "husqvarnagroup.com":
                return [EnrichedPerson(name="Carmen Zo***l", title="Director Channel Marketing Dealer Europe",
                                       org="Husqvarna Group", provider="apollo"),
                        EnrichedPerson(name="Ann Bo***e", title="Marketing Manager", org="Other Co", provider="apollo")]
            return []

    from flowscout.nodes.people_roster import people_roster
    state = {"company": Company(input="Husqvarna", name="Husqvarna Group", domain="husqvarna.com", parent=None,
                                segment="s"), "contacts": [], "signals": []}
    out = people_roster(state, SimpleNamespace(people_providers=[Prov()]))
    assert "husqvarnagroup.com" in seen and seen[0] == "husqvarna.com"
    assert [p.name for p in out["roster"]] == ["Carmen Z***"]


def test_people_roster_node_without_providers_is_public_only():
    from flowscout.nodes.people_roster import people_roster
    state = {"company": Company(input="Navimow", name="Navimow", domain=DOMAIN, parent=None, segment="s"),
             "contacts": [], "signals": []}
    assert people_roster(state, SimpleNamespace(people_providers=[]))["roster"] == []
    assert people_roster(state, SimpleNamespace())["roster"] == []  # old Deps without the field


# ---- Segway Navimow demo fixes

def test_the_dealer_channel_director_beats_a_retail_director_for_a_dealer_idea():
    roster = [person("Bob B***", "Director of Retail Sales"),
              person("Claudia M***", "Director of Sales, Distributor & Dealer Channel")]
    assert pick_owner(opp("Authorized dealer showroom yard-fit quiz"), roster).person.name == "Claudia M***"


def test_a_country_lead_never_owns_an_idea_that_spans_the_us_and_europe():
    roster = [person("Jessica U***", "Retail Director Germany & Austria"),
              person("Ryan Kong", "General Manager Europe", "likely", "public+apollo", "Europe"),
              person("Claudia M***", "Director of Sales, Distributor & Dealer Channel")]
    o = opp("Seacoast Power Equipment showroom display", touchpoint="Authorized dealer showrooms (US and EU)")
    assert pick_owner(o, roster).person.name == "Claudia M***"


def test_top_14_rugby_ideas_are_french():
    assert {"france", "eu"} <= idea_regions(opp("TOP 14 Navimow Pitch Ranking fan-to-shopper yard quiz"))
    roster = [person("Ryan Kong", "General Manager Europe", "likely", "public+apollo", "Europe")]
    assert pick_owner(opp("TOP 14 Navimow Pitch Ranking fan-to-shopper yard quiz"), roster).person.name == "Ryan Kong"


def test_public_people_from_earlier_runs_unmask_apollo_names():
    """The roster is per company: a public source from an earlier run (still dated, still allowed) unmasks a name."""
    s = sig("t", "https://fairsonline.org/x", "Ryan Kong, EU BU General Manager, called France strategic.")
    earlier = [RosterPerson(name="Ryan Kong", title="EU BU General Manager", region="Europe", provider="public",
                            confidence="likely", source_url=s.source.url, source_date=date(2026, 9, 10),
                            quote="Ryan Kong, EU BU General Manager, called France strategic.")]
    roster = build_roster([], {}, DOMAIN, [apollo("Ryan Ko***g", "General Manager Europe")], TODAY, known=earlier)
    [kong] = roster
    assert kong.name == "Ryan Kong" and kong.provider == "public+apollo" and kong.source_url == s.source.url
    old = [earlier[0].model_copy(update={"confidence": "verified", "source_date": date(2025, 6, 1)})]
    [p] = build_roster([], {}, DOMAIN, [], TODAY, known=old)
    assert p.confidence == "likely"  # over 12 months old: no longer verified
    too_old = [earlier[0].model_copy(update={"source_date": date(2024, 6, 1)})]
    assert build_roster([], {}, DOMAIN, [], TODAY, known=too_old) == []  # over 24 months: dropped


def test_people_roster_reads_earlier_public_people_of_the_same_company(tmp_path):
    from flowscout import storage
    from flowscout.nodes.people_roster import people_roster
    from tests.test_account_page import account_run
    conn = storage.connect(tmp_path / "t.db")
    old = account_run()
    old.company = old.company.model_copy(update={"domain": DOMAIN})
    old.roster = [RosterPerson(name="Ryan Kong", title="EU BU General Manager", provider="public",
                               confidence="likely", source_url="https://fairsonline.org/x",
                               source_date=date(2026, 9, 10))]
    storage.save_run(conn, old)
    state = {"company": Company(input="Navimow", name="Segway Navimow", domain=DOMAIN, parent=None, segment="s"),
             "contacts": [], "signals": []}
    out = people_roster(state, SimpleNamespace(people_providers=[], conn=conn), today=TODAY)
    assert [p.name for p in out["roster"]] == ["Ryan Kong"]


# ---- the page and the markdown

def test_page_and_markdown_show_each_ideas_owner_and_the_roster(tmp_path):
    from flowscout.models import Owner
    from flowscout.render.markdown import render_markdown
    from tests.test_account_page import page
    from tests.test_committee import account_run
    run = account_run()
    kong = person("Ryan Kong", "EU BU General Manager", "verified", "public+apollo", "Europe")
    claudia = person("Claudia M***", "Director of Sales, Distributor & Dealer Channel")
    run.roster = [kong, claudia]
    run.opportunities[0].owner = Owner(role="Events / brand marketing", idea_type="events", person=kong,
                                       reason="EU idea: regional general manager")
    for o in run.opportunities[1:]:
        o.owner = Owner(role="Marketing operations / CRM", idea_type="crm", reason="role only")
    html = page(tmp_path, run)
    assert "Owner" in html and "Ryan Kong" in html
    assert 'title="Why: EU idea: regional general manager"' in html  # the reason stays, as hover text
    assert "Claudia M." in html and "Apollo" in html and "M***" not in html  # Apollo-only people, labelled
    assert "Marketing operations / CRM" in html and "role only" in html
    md = render_markdown(run)
    assert "Owner: **Ryan Kong**" in md and "Claudia M." in md and "Apollo" in md and "M***" not in md


def test_people_section_leads_with_idea_owners_and_folds_the_rest(tmp_path):
    from flowscout.models import Owner
    from flowscout.render.markdown import roster_groups, short_name
    from tests.test_account_page import page
    from tests.test_committee import account_run
    assert short_name("Claudia M***") == "Claudia M." and short_name("Ryan Kong") == "Ryan Kong"
    run = account_run()
    kong = person("Ryan Kong", "General Manager, Europe Division", "likely", "public+apollo", "Europe")
    claudia = person("Claudia M***", "Director of Sales, Distributor & Dealer Channel")
    ren = person("George Ren", "CEO", "verified", "public")
    lisa = person("Lisa Lee", "E-Commerce Supervisor")
    run.roster = [kong, ren, claudia, lisa]
    ranked = sorted(run.opportunities, key=lambda o: o.rank)
    ranked[0].owner = Owner(role="r", idea_type="events", person=kong, reason="EU idea")
    owners, groups = roster_groups(run)
    assert [(p.name, ranks) for p, ranks in owners] == [("Ryan Kong", [ranked[0].rank])]
    assert dict(groups)["Leadership"] == [ren] and claudia in dict(groups)["Sales & channel"]
    assert lisa in dict(groups)["Marketing & e-commerce"]
    html = page(tmp_path, run)
    people = html[html.index('id="people"'):html.index('id="partners"')]
    assert "Owners of the top ideas" in people and "Claudia M." in people and "M***" not in people
    assert "<details" in people and "Other people found (3)" in people
    assert people.index("Ryan Kong") < people.index("<details")


# ---- role-specific people queries (within the existing caps)

def test_segment_must_cover_has_role_specific_people_queries():
    from flowscout.segments import load_active_segment
    people = [m["query"].lower() for m in load_active_segment().must_cover if m["channel"] == "people"]
    joined = " ".join(people)
    for kw in ("channel", "dealer", "e-commerce", "product marketing", "speaker"):
        assert kw in joined, kw
    assert not any("linkedin" in q for q in people)


# ---- wiring

def test_graph_runs_people_roster_after_account_intel():
    from flowscout.graph.company import build_company_graph
    g = build_company_graph(SimpleNamespace()).get_graph()
    edges = {(e.source, e.target) for e in g.edges}
    assert ("account_intel", "people_roster") in edges and ("people_roster", "touchpoints") in edges


def test_rank_sets_each_ideas_owner_from_the_roster():
    from flowscout.nodes.rank import rank
    state = {"opportunities": [opp("US dealer counter card")], "signals": [], "campaigns": [],
             "roster": [person("Zhijie Lin", "US Marketing")]}
    [o] = rank(state, SimpleNamespace(segment=None), today=TODAY)["opportunities"]
    assert o.owner.person.name == "Zhijie Lin" and o.owner.idea_type == "dealer_retail"


def test_saved_run_keeps_the_roster():
    from datetime import datetime, timezone

    from flowscout.models import RunMeta
    from flowscout.service import run_from_state
    meta = RunMeta(run_id="r", company="Navimow", segment="s", run_at=datetime.now(timezone.utc))
    company = Company(input="Navimow", name="Navimow", domain=DOMAIN, parent=None, segment="s")
    run = run_from_state(meta, company, {"roster": [person("Colin Li", "Marketing Manager")]})
    assert [p.name for p in run.roster] == ["Colin Li"]


def test_default_deps_reads_only_the_apollo_key_for_people_providers(monkeypatch):
    from flowscout import service
    monkeypatch.setenv("APOLLO_API_KEY", "k")
    assert service.default_deps(offline=True).people_providers == []  # offline: no calls
    assert [p.name for p in service.default_deps().people_providers] == ["apollo"]
    monkeypatch.delenv("APOLLO_API_KEY")
    assert service.default_deps().people_providers == []


def test_committee_quotes_have_no_space_before_a_comma():
    from flowscout.people import person_evidence
    s = sig("pr", "https://navimow.com/blogs/newsroom/a", "\"Great,\" said George Ren , CEO at Segway Navimow.")
    c = contact("George Ren", "CEO at Segway Navimow", "pr")
    assert "Ren, CEO" in person_evidence(c, {"pr": s}, DOMAIN, TODAY)["quote"]


def test_claims_narrow_a_touchpoint_that_names_both_the_us_and_europe():
    # de29 #6: a New Hampshire dealer idea whose touchpoint said "(US and EU)" went to the Germany & Austria lead
    o = opp("Seacoast Power Equipment showroom display: yard-match Flowcode to demo request",
            touchpoint="Authorized dealer and specialist retailer showrooms (US and EU)",
            whats="Seacoast Power Equipment in North Hampton, NH is an authorized Segway dealer.")
    assert idea_regions(o) == {"us"}
    roster = [person("Jessica U***", "Retail Director Germany & Austria", region="DACH"),
              person("Claudia M***", "Director of Sales, Distributor & Dealer Channel")]
    assert pick_owner(o, roster).person.name == "Claudia M***"


def test_us_venues_are_us():
    assert "us" in idea_regions(opp("Terranox waitlist codes at the next Equip Expo"))
    assert "us" in idea_regions(opp("Demo-station codes", touchpoint="CES booth (Las Vegas)"))


def test_the_next_step_names_the_ideas_owner_not_an_invented_role():
    from flowscout.models import Owner
    from flowscout.owners import owner_next_step
    freya = person("Freya Z***", "Digital Marketing Manager")
    owner = Owner(role="E-commerce / digital marketing", idea_type="online_promo", person=freya)
    step = "Ask the Head of E-commerce to confirm the X4 shipping-email schedule, then agree a baseline."
    out = owner_next_step(step, owner)
    assert out == "Ask Freya Z. (Digital Marketing Manager) to confirm the X4 shipping-email schedule, then agree a " \
                  "baseline."
    assert owner_next_step(out, owner) == out  # idempotent on a saved run
    kong = person("Ryan Kong", "General Manager, Europe Division", "verified", "public+apollo", "Europe")
    assert owner_next_step(out, Owner(role="r", idea_type="events", person=kong)).startswith(
        "Ask Ryan Kong (General Manager, Europe Division) to confirm")  # a new owner replaces the old name
    role_only = Owner(role="Events / brand marketing", idea_type="events")
    assert owner_next_step("This week, ask the events manager whether Navimow booked CES 2027.", role_only) == \
        "This week, ask the events or brand marketing lead (no named person yet) whether Navimow booked CES 2027."
    assert owner_next_step("Ask the Head of Marketing, France which TOP 14 surfaces exist.", Owner(
        role="r", idea_type="events", person=kong)) == \
        "Ask Ryan Kong (General Manager, Europe Division) which TOP 14 surfaces exist."


def test_rank_rewrites_each_next_step_to_its_owner():
    from flowscout.nodes.rank import rank
    o = opp("Black Friday email links").model_copy(update={"next_step": "Ask the Head of E-commerce to confirm dates."})
    state = {"signals": [], "campaigns": [], "opportunities": [o],
             "roster": [person("Freya Z***", "Digital Marketing Manager")]}
    [r] = rank(state, SimpleNamespace(segment=None), today=TODAY)["opportunities"]
    assert r.next_step == "Ask Freya Z. (Digital Marketing Manager) to confirm dates."


def test_an_equip_expo_idea_is_a_us_idea_with_a_us_owner_or_a_us_role():
    # owner spec: Equip Expo (Louisville) = US idea; no EU people on US ideas
    from flowscout.owners import owner_next_step
    o = opp("Terranox PM1400 pro waitlist: booth Flowcodes® at the next Equip Expo or GaLaBau",
            touchpoint="Equip Exposition booths and dealer product workshops")
    assert idea_regions(o) == {"us"}
    eu_only = [person("Ryan Kong", "General Manager, Europe Division", "verified", "public+apollo", "Europe"),
               person("Jessica U***", "Retail Director Germany & Austria", region="DACH")]
    owner = pick_owner(o, eu_only)
    assert owner.person is None and owner.role == "US events / brand marketing"
    assert owner_next_step("Ask the commercial sales lead which 2027 shows are booked.", owner) == \
        "Ask the US events or brand marketing lead (no named person yet) which 2027 shows are booked."
    us = person("Nicole Han", "US Marketing Director", region="US")
    assert pick_owner(o, eu_only + [us]).person.name == "Nicole Han"
