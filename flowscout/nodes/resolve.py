"""resolve: turn a company name or URL into a verified Company."""
from typing import Literal
from urllib.parse import urlparse

from flowscout.config import CHEAP_MODEL
from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.models import Company

RESOLVE_SEARCH_SYSTEM = (
    "You identify companies. Find the company's official website and its current owner or parent "
    "company, if any. Report only what the sources say."
)
RESOLVE_SEARCH_USER = (
    "Company or URL: {query}\n"
    "Find the official site (domain) and the current owner/parent company. "
    "If the name could mean several different companies, say so."
)
RESOLVE_PARSE_SYSTEM = (
    "Extract a Company record from the search evidence. Rules: use only the evidence given; never "
    "invent a domain or parent (use null when unknown); `domain` is the bare official host such as "
    "example.com; set status to \"ambiguous\" if the name fits several distinct companies, "
    "\"not_found\" if the evidence shows no such company, otherwise \"ok\"; explain any non-ok status "
    "in `note`. When the status is not \"ok\", write `clarify`: one short question back to the user that names the "
    "candidates with their websites (e.g. \"Did you mean Apollo.io, the sales platform, or Apollo Global "
    "Management?\"); never pick one. Copy the user's input into `input` and any segment into `segment`; they are "
    "overwritten."
)
RESOLVE_PARSE_USER = (
    "Input: {query}\n\nSearch answer:\n{text}\n\nCitations:\n{citations}"
)
NOT_FOUND_NOTE = "No web sources found for this name; could not verify the company."


def _host(url_or_host: str) -> str:
    s = url_or_host.strip().lower()
    if "//" not in s:
        s = "//" + s
    host = urlparse(s).hostname or ""
    return host.removeprefix("www.")


def _domain_supported(domain: str, hosts: set[str]) -> bool:
    d = _host(domain)
    return bool(d) and any(h == d or h.endswith("." + d) for h in hosts)


def resolve(state: RunState, deps: Deps) -> dict:
    query = state["query"]
    result = deps.llm.search(
        model=CHEAP_MODEL,
        system=RESOLVE_SEARCH_SYSTEM,
        user=RESOLVE_SEARCH_USER.format(query=query),
        max_searches=2,
    )
    if not result.citations:
        return {"company": Company(
            input=query, name=query, domain=None, parent=None,
            segment=deps.segment.name, status="not_found", note=NOT_FOUND_NOTE,
        )}
    citations = "\n".join(f"- {c.url}: {c.cited_text}" for c in result.citations)
    parsed = deps.llm.parse(
        model=CHEAP_MODEL,
        system=RESOLVE_PARSE_SYSTEM,
        user=RESOLVE_PARSE_USER.format(query=query, text=result.text, citations=citations),
        schema=Company,
    )
    hosts = {_host(c.url) for c in result.citations}
    if query.strip().lower().startswith(("http://", "https://")):
        hosts.add(_host(query))
    hosts.discard("")
    domain = parsed.domain if parsed.domain and _domain_supported(parsed.domain, hosts) else None
    company = parsed.model_copy(update={"input": query, "segment": deps.segment.name, "domain": domain})
    if company.status != "ok" and not company.clarify.strip():  # ask, never guess (item 8)
        company = company.model_copy(update={
            "clarify": f"Which company do you mean by “{query.strip()}”: can you give its website?"})
    return {"company": company}


def after_resolve(state: RunState) -> Literal["stop", "go"]:
    return "go" if state["company"].status == "ok" else "stop"
