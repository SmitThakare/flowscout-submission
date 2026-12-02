"""Optional people enrichment (adapter interface). OFF unless a provider key is set; nothing else in Flowscout needs it.

Flowscout's own people finding (flowscout/people.py) uses only public, work-related sources with a quote that names the
person and their title. An enrichment provider can suggest names for roles that are still "role only". Suggestions are
labelled with their provider and never count as verified. Only name, title, company and provider are kept: emails,
phone numbers and profile links in a provider's response are never read into the model or stored.

Providers:
- Apollo (APOLLO_API_KEY): People Search, POST /api/v1/mixed_people/api_search (no credits) with the key in the
  X-Api-Key header. It returns first name + masked last name ("Ko***g") and has_email flags, never emails or phones.
  (/mixed_people/search answered 403 API_INACCESSIBLE for this key, Nov 28 2026.)
"""
import os
from datetime import date as _date
from typing import Protocol

import httpx
from pydantic import BaseModel


class EnrichedPerson(BaseModel):
    name: str
    title: str
    org: str
    provider: str
    date: _date | None = None  # when the provider last refreshed the record


class Provider(Protocol):
    name: str

    def people(self, company_domain: str, titles: list[str],
               seniorities: list[str] | None = None) -> list[EnrichedPerson]: ...


class ApolloProvider:
    name = "apollo"
    URL = "https://api.apollo.io/api/v1/mixed_people/api_search"  # People Search, no credits

    def __init__(self, api_key: str, client: httpx.Client | None = None, per_page: int = 10) -> None:
        self._key = api_key
        self._client = client or httpx.Client(timeout=20)
        self._per_page = per_page

    def people(self, company_domain: str, titles: list[str],
               seniorities: list[str] | None = None) -> list[EnrichedPerson]:
        body = {"q_organization_domains_list": [company_domain], "person_titles": titles, "per_page": self._per_page}
        if seniorities:
            body["person_seniorities"] = seniorities
        r = self._client.post(self.URL, headers={"X-Api-Key": self._key, "Content-Type": "application/json"},
                              json=body)
        r.raise_for_status()
        out = []
        for p in r.json().get("people") or []:
            last = p.get("last_name") or p.get("last_name_obfuscated") or ""  # api_search masks most last names
            name = (p.get("name") or f"{p.get('first_name') or ''} {last}").strip()
            title = (p.get("title") or "").strip()
            if name and title:  # only these fields are read; contact details are ignored
                refreshed = None
                try:
                    refreshed = _date.fromisoformat(str(p.get("last_refreshed_at") or "")[:10])
                except ValueError:
                    pass
                out.append(EnrichedPerson(name=name, title=title,
                                          org=((p.get("organization") or {}).get("name") or "").strip(),
                                          provider=self.name, date=refreshed))
        return out


def providers(env=None) -> list[Provider]:
    env = os.environ if env is None else env
    return [ApolloProvider(env["APOLLO_API_KEY"])] if env.get("APOLLO_API_KEY") else []


def suggest_people(company_domain: str, titles: list[str], provs: list[Provider]) -> list[EnrichedPerson]:
    """Suggestions from every configured provider; a failing provider is skipped, never fatal."""
    out: list[EnrichedPerson] = []
    for p in provs:
        try:
            out += p.people(company_domain, titles)
        except Exception:  # noqa: BLE001
            continue
    return out
