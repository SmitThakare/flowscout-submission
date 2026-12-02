"""Optional people enrichment: an adapter interface with an Apollo provider behind APOLLO_API_KEY (skipped with no
key). Only name, title, company and provider are kept; emails and phone numbers are never stored."""
import json

import httpx

from flowscout.enrichment import ApolloProvider, EnrichedPerson, providers, suggest_people


def apollo_transport(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"people": [
            {"name": "Ana Ruiz", "title": "Head of Retail", "organization": {"name": "Navimow"},
             "email": "ana@navimow.com", "phone_numbers": [{"raw_number": "+1 555 0100"}], "linkedin_url": "x"},
            {"name": "", "title": "No name", "organization": {"name": "Navimow"}}]})
    return httpx.MockTransport(handler)


def test_no_key_means_no_provider_and_no_suggestions():
    assert providers({}) == []
    assert suggest_people("navimow.com", ["Head of Retail"], providers({})) == []


def test_apollo_keeps_name_title_company_provider_only_and_sends_the_key_in_a_header():
    seen = []
    p = ApolloProvider("test-key", client=httpx.Client(transport=apollo_transport(seen)))
    out = p.people("navimow.com", ["Head of Retail"])
    assert out == [EnrichedPerson(name="Ana Ruiz", title="Head of Retail", org="Navimow", provider="apollo")]
    assert set(EnrichedPerson.model_fields) == {"name", "title", "org", "provider", "date"}  # no email/phone fields
    req = seen[0]
    assert req.headers["x-api-key"] == "test-key" and "test-key" not in str(req.url)
    body = json.loads(req.content)
    assert body["q_organization_domains_list"] == ["navimow.com"] and body["person_titles"] == ["Head of Retail"]


def test_apollo_calls_the_no_credit_api_search_endpoint():
    seen = []
    ApolloProvider("k", client=httpx.Client(transport=apollo_transport(seen))).people("navimow.com", ["CMO"])
    assert str(seen[0].url) == "https://api.apollo.io/api/v1/mixed_people/api_search"


def test_apollo_api_search_shape_first_name_plus_obfuscated_last_name():
    """api_search returns first_name + last_name_obfuscated (no `name`) and has_email/has_direct_phone flags only."""
    def handler(request):
        return httpx.Response(200, json={"total_entries": 2, "people": [
            {"first_name": "Ryan", "last_name_obfuscated": "Ko***g", "title": "General Manager Europe",
             "organization": {"name": "Segway Navimow"}, "has_email": True, "has_direct_phone": "Yes"},
            {"first_name": "Colin", "last_name_obfuscated": None, "last_name": "Li", "title": "Marketing Manager",
             "organization": {"name": "Segway Navimow"}}]})
    p = ApolloProvider("k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.people("navimow.com", ["general manager"]) == [
        EnrichedPerson(name="Ryan Ko***g", title="General Manager Europe", org="Segway Navimow", provider="apollo"),
        EnrichedPerson(name="Colin Li", title="Marketing Manager", org="Segway Navimow", provider="apollo")]


def test_a_provider_error_is_skipped_never_fatal():
    def boom(request):
        return httpx.Response(500, json={"error": "down"})
    p = ApolloProvider("k", client=httpx.Client(transport=httpx.MockTransport(boom)))
    assert suggest_people("navimow.com", ["CMO"], [p]) == []


def test_providers_reads_only_the_apollo_key():
    [p] = providers({"APOLLO_API_KEY": "k", "ANTHROPIC_API_KEY": "other"})
    assert isinstance(p, ApolloProvider) and p.name == "apollo"
