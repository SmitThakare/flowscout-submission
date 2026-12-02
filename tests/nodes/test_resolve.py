from flowscout.llm import SearchCitation, SearchResult
from flowscout.models import Company
from flowscout.nodes.resolve import after_resolve, resolve
from tests.fakes import FakeLLM


def cites(*urls):
    return [SearchCitation(url=u, title="t", cited_text=f"text from {u}") for u in urls]


def company(**kw):
    base = dict(input="model-said", name="Navimow", domain="navimow.segway.com",
                parent="Segway-Ninebot", segment="model-said", status="ok", note="")
    base.update(kw)
    return Company(**base)


def run(parse, search, make_deps, query="Navimow"):
    llm = FakeLLM({"Company": [parse]}, [search])
    out = resolve({"query": query}, make_deps(llm))
    return out["company"], llm


def test_resolve_sets_parent(make_deps):
    c, llm = run(company(), SearchResult("Navimow is by Segway", cites("https://navimow.segway.com/about"), 1),
                 make_deps)
    assert c.parent == "Segway-Ninebot"
    assert c.domain == "navimow.segway.com"
    assert c.input == "Navimow" and c.segment == "Test Segment"
    search = llm.calls[0]
    assert search["kind"] == "search" and search["max_searches"] == 2
    assert "Navimow is by Segway" in llm.calls[1]["user"]
    assert "text from https://navimow.segway.com/about" in llm.calls[1]["user"]


def test_resolve_ambiguous_stops(make_deps):
    c, _ = run(company(status="ambiguous", note="two brands"),
               SearchResult("x", cites("https://a.com"), 1), make_deps)
    assert after_resolve({"company": c}) == "stop"
    assert after_resolve({"company": company()}) == "go"


def test_resolve_domain_parent_of_citation_host_kept(make_deps):
    c, _ = run(company(domain="segway.com"), SearchResult("x", cites("https://navimow.segway.com/a"), 1),
               make_deps)
    assert c.domain == "segway.com"


def test_resolve_invented_domain_dropped(make_deps):
    c, _ = run(company(domain="made-up.com"), SearchResult("x", cites("https://navimow.segway.com/a"), 1),
               make_deps)
    assert c.domain is None


def test_resolve_no_citations_not_found_without_parse(make_deps):
    llm = FakeLLM({}, [SearchResult("nothing", [], 1)])
    out = resolve({"query": "Zzqx"}, make_deps(llm))
    c = out["company"]
    assert c.status == "not_found" and c.note and c.domain is None
    assert c.input == "Zzqx" and c.segment == "Test Segment"
    assert after_resolve(out) == "stop"


def test_resolve_url_query_host_accepted(make_deps):
    c, _ = run(company(domain="example.com"), SearchResult("x", cites("https://other.org/z"), 1),
               make_deps, query="https://www.example.com/shop")
    assert c.domain == "example.com"
