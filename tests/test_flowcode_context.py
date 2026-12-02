from datetime import datetime, timezone

from flowscout.catalog.build import Case, FlowcodeCatalog
from flowscout.catalog.context import (MAX_CONTEXT_CHARS, allowed_variants, flowcode_context,
                                       touchpoint_checklist)
from flowscout.catalog.knowledge import (CaseUsage, ProductCapability, ProductProfile, Proof,
                                         build_channel_matrix)
from flowscout.models import Touchpoint
from flowscout.segments import SegmentConfig

SEG = SegmentConfig(name="Home Robotics", covers=[], seed_companies=[], discovery_queries=[],
                    nearest_flowcode_industries=["Tech & Telco", "Retail & CPG"], lead_use_case="x",
                    pain="y", signals_to_look_for=[], raw_markdown="seg")
NOW = datetime(2026, 11, 1, tzinfo=timezone.utc)


def usage(tp, kind="physical", products=("Flowcodes®",), variant=""):
    return CaseUsage(touchpoint=tp, channel_kind=kind, flowcode_products=list(products), flowhub_variant=variant,
                     journey_steps=["scan", "quiz"], data_captured=["email"], results=["62% conversion"],
                     quote="q", labels_verified=True)


CASES = [
    Case(brand="Milwaukee Bucks", industry="Sports & Ent", source_url="https://www.flowcode.com/case-study/bucks",
         usage=[usage("seat tag", variant="FanHub")]),
    Case(brand="LOVE CORN", industry="Retail & CPG", source_url="https://www.flowcode.com/case-study/love-corn",
         results=["62% CRM conversion"], usage=[usage("packaging"),
                                                usage("short URL in social", "digital", ("FlowURLs™",))]),
]
PROFILES = [
    ProductProfile(name="FlowURLs™", what_it_is="Branded short links that identify each click.",
                   capabilities=[ProductCapability(capability="UTM management", quote="q", source_url="u")],
                   best_channels=["email", "SMS", "social"], channel_kind="digital",
                   proof=[Proof(brand="WATERPIK", result="76% conversion", source_url="u")], source_urls=["u"]),
    ProductProfile(name="FlowHubs™", what_it_is="Mobile hubs.", channel_kind="both", variants=["FanHub", "ShopperHub"],
                   source_urls=["u"]),
]


def cat(**kw):
    base = dict(built_at=NOW, cases=CASES, product_profiles=PROFILES,
                channel_matrix=build_channel_matrix(PROFILES, CASES))
    base.update(kw)
    return FlowcodeCatalog(**base)


def test_docs_fallback_without_catalog():
    text = flowcode_context(None, SEG)
    for p in ["Flowcodes®", "FlowURLs™", "FlowHubs™", "GS1 Code Templates", "FlowID", "Smart Rules"]:
        assert p in text
    assert "physical" in text and "digital" in text and "email" in text  # channel matrix rows
    assert "ShopperHub" in text  # FlowHub variants from docs
    assert len(text) <= MAX_CONTEXT_CHARS


def test_profiles_matrix_and_nearest_industry_chains_first():
    text = flowcode_context(cat(), SEG)
    assert "Branded short links that identify each click." in text
    assert "UTM management" in text and "WATERPIK: 76% conversion" in text
    assert "email, SMS, social" in text
    chains = text[text.index("usage chains"):]
    assert chains.index("LOVE CORN") < chains.index("Milwaukee Bucks")  # nearest industry first
    assert "short URL in social [digital]" in chains and "FlowURLs™" in chains
    assert "seat tag [physical]" in chains and "FanHub" in chains


def test_context_is_bounded_with_a_huge_catalog():
    many = [Case(brand=f"Brand {i}", industry="Retail & CPG", source_url=f"https://x/{i}",
                 usage=[usage(f"touchpoint {i} " + "x" * 200)]) for i in range(300)]
    profiles = [p.model_copy(update={"what_it_is": "w" * 3000}) for p in PROFILES]
    text = flowcode_context(cat(cases=many, product_profiles=profiles), SEG)
    assert len(text) <= MAX_CONTEXT_CHARS
    assert "FlowURLs™" in text and "usage chains" in text and "Channel" in text


def test_cases_without_usage_chains_still_listed():
    old = [Case(brand="Welch's", industry="Retail & CPG", touchpoints=["beverage packaging"],
                flowcode_products=["Flowcodes®"], results=["14k fans"], source_url="https://x/welchs")]
    text = flowcode_context(FlowcodeCatalog(built_at=NOW, cases=old), SEG)
    assert "Welch's" in text and "beverage packaging" in text and "14k fans" in text


def test_allowed_variants_come_from_docs_and_catalog_only():
    v = allowed_variants(None)
    assert {"ShopperHub", "FanHub", "MediaHub", "GuestHub", "MedHub", "AutoHub"} <= set(v)
    assert "LawnHub" not in v
    extra = ProductProfile(name="FlowHubs™", what_it_is="x", variants=["CampusHub"], source_urls=["u"])
    assert "CampusHub" in allowed_variants(cat(product_profiles=[extra]))


def test_touchpoint_checklist_from_case_usage_chains():
    items = touchpoint_checklist(cat())
    joined = " | ".join(items)
    assert "seat tag" in joined and "packaging" in joined and "short URL in social" in joined
    assert len(items) == len({i.split(" (")[0].lower() for i in items})  # distinct types


def test_touchpoint_checklist_fallbacks():
    old = [Case(brand="NFL Shop", industry="Sports & Ent", touchpoints=["TV broadcast spot"], source_url="u")]
    assert any("TV broadcast spot" in i for i in touchpoint_checklist(FlowcodeCatalog(built_at=NOW, cases=old)))
    docs = touchpoint_checklist(None)
    assert any("packaging" in i for i in docs) and any("email" in i for i in docs)


def test_touchpoint_channel_kind_defaults_to_physical_for_stored_runs():
    t = Touchpoint.model_validate({"id": "tp-1", "name": "Shelf", "lifecycle_stage": "buy",
                                   "controlled_by": "retailer", "status": "existing", "can_place_code": True,
                                   "signal_ids": ["s1"], "rationale": "r"})
    assert t.channel_kind == "physical"


def test_every_canonical_product_fits_even_with_long_profiles():
    from flowscout.catalog.knowledge import docs_products
    long = [ProductProfile(name=p["name"], what_it_is="w " * 400, channel_kind="both", source_urls=["u"],
                           capabilities=[ProductCapability(capability="c " * 100, quote="q", source_url="u")] * 6,
                           best_channels=["channel " * 5] * 12,
                           proof=[Proof(brand="B", result="r " * 100, source_url="u")] * 3)
            for p in docs_products()]
    text = flowcode_context(cat(product_profiles=long), SEG)
    profiles = text[:text.index("Channel -> product matrix")]
    for p in docs_products():
        assert f"- {p['name']} [" in profiles
    assert len(text) <= MAX_CONTEXT_CHARS


def test_usage_chains_spread_across_brands():
    many = [Case(brand="Same", industry="Retail & CPG", source_url="https://x/s",
                 usage=[usage(f"tp {i}") for i in range(10)]),
            Case(brand="Other", industry="Retail & CPG", source_url="https://x/o", usage=[usage("box")]),
            Case(brand="Empty", industry="Retail & CPG", source_url="https://x/e",
                 usage=[usage("nothing", products=())])]
    text = flowcode_context(cat(cases=many), SEG)
    chains = text[text.index("usage chains"):]
    assert chains.count("- Same (") == 2 and "- Other (" in chains
    assert "nothing [physical]" not in chains  # a chain with no Flowcode product teaches nothing


def real_shaped_catalog():
    """Variants as the real crawl produced them (Flowtag, Hub Builder, Internal/External FlowHub)."""
    hubs = ProductProfile(name="FlowHubs™", what_it_is="Mobile hubs.", channel_kind="both", source_urls=["u"],
                          variants=["Hub Builder", "Internal FlowHub", "External FlowHub", "CampusHub"])
    codes = ProductProfile(name="Flowcodes®", what_it_is="Codes.", channel_kind="both", source_urls=["u"],
                           variants=["Flowtag", "Internal FlowHub", "External FlowHub"])
    smart = ProductProfile(name="Smart Rules", what_it_is="Routing.", channel_kind="both", source_urls=["u"],
                           variants=["FanHub"])
    cases = [Case(brand="Bucks", industry="Sports & Ent", source_url="https://x/b",
                  usage=[usage("seat tag", variant="Hub Builder")]),
             Case(brand="Clinic", industry="Healthcare", source_url="https://x/c",
                  usage=[usage("waiting room", variant="Internal FlowHub")])]
    profiles = [hubs, codes, smart]
    return cat(product_profiles=profiles, cases=cases, channel_matrix=build_channel_matrix(profiles, cases))


def test_allowed_variants_on_real_shaped_catalog():
    v = allowed_variants(real_shaped_catalog())
    assert v == ["ShopperHub", "FanHub", "MediaHub", "GuestHub", "MedHub", "AutoHub", "CampusHub"]


def test_context_shows_hub_features_not_as_variants_and_docs_industry_variants():
    text = flowcode_context(real_shaped_catalog(), SEG)
    hub_line = next(x for x in text.splitlines() if x.startswith("- FlowHubs™ ["))
    assert "variants: CampusHub" in hub_line
    assert "features: Hub Builder, Internal FlowHub, External FlowHub" in hub_line
    code_line = next(x for x in text.splitlines() if x.startswith("- Flowcodes® ["))
    assert "variants:" not in code_line and "features: Flowtag" in code_line
    assert "Internal FlowHub" not in code_line  # hub features belong to FlowHubs™ only
    assert "Sports & Ent -> FanHub" in text and "Healthcare -> MedHub" in text
    matrix = text.split("Channel -> product matrix")[1].split("channel_kind of")[0]
    assert "Hub Builder" not in matrix and "Flowtag" not in matrix
