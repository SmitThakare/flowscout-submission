from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from flowscout.budget import BudgetTracker
from flowscout.config import CHEAP_MODEL, PRICES, STRONG_MODEL, WEB_SEARCH_USD_PER_SEARCH

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MAX_TOKENS = 16000
HIGH_EFFORT_MAX_TOKENS = 32000  # strong model at effort high: thinking tokens count toward max_tokens
MAX_PAUSE_TURNS = 3
RETRY_TIMEOUT = 600
CACHE_WRITE_MULTIPLIER = 1.25


class LLMError(Exception):
    pass


class LLMRefused(LLMError):
    def __init__(self, category: str | None = None) -> None:
        self.category = category
        super().__init__(f"model refused the request (category={category})")


@dataclass
class SearchCitation:
    url: str
    title: str
    cited_text: str


@dataclass
class SearchResult:
    text: str
    citations: list[SearchCitation] = field(default_factory=list)
    searches_used: int = 0
    granted: int = 0  # searches the budget granted for this call


class LLM(Protocol):
    budget: BudgetTracker

    def parse(self, *, model: str, system: str, user: str, schema: type[T], effort: str = "medium") -> T: ...

    def search(self, *, model: str, system: str, user: str, max_searches: int) -> SearchResult: ...


def cost_of(model: str, usage, searches: int) -> float:
    in_p, out_p, cache_p = PRICES[model]
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cache = getattr(usage, "cache_read_input_tokens", 0) or 0
    write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return (inp * in_p + out * out_p + cache * cache_p + write * in_p * CACHE_WRITE_MULTIPLIER) / 1_000_000 + searches * WEB_SEARCH_USD_PER_SEARCH


def _searches_in(usage) -> int:
    stu = getattr(usage, "server_tool_use", None)
    return (getattr(stu, "web_search_requests", 0) or 0) if stu else 0


def _is_truncated_json(exc: ValidationError) -> bool:
    """The SDK validates the text while parsing; cut-off output surfaces as a json_invalid error."""
    return any(e.get("type") == "json_invalid" for e in exc.errors())


def _check_refusal(response) -> None:
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        raise LLMRefused(getattr(details, "category", None) if details else None)


class AnthropicLLM:
    def __init__(self, budget: BudgetTracker, client: anthropic.Anthropic | None = None) -> None:
        self.budget = budget
        self.client = client if client is not None else anthropic.Anthropic()

    @staticmethod
    def _opus_kwargs(model: str, effort: str) -> dict:
        if model != STRONG_MODEL:
            return {}
        return {
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": effort},
        }

    @staticmethod
    def _system(system: str) -> list[dict]:
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def _api(self, model: str):
        return self.client.beta.messages if model == STRONG_MODEL else self.client.messages

    def parse(self, *, model: str, system: str, user: str, schema: type[T], effort: str = "medium") -> T:
        max_tokens = HIGH_EFFORT_MAX_TOKENS if model == STRONG_MODEL and effort == "high" else DEFAULT_MAX_TOKENS
        for attempt in range(2):
            # Non-streaming calls above ~21k max_tokens trip the SDK's streaming guard
            # unless an explicit timeout is passed.
            extra = {"timeout": RETRY_TIMEOUT} if attempt or max_tokens > DEFAULT_MAX_TOKENS else {}
            try:
                response = self._api(model).parse(
                    model=model,
                    max_tokens=max_tokens,
                    system=self._system(system),
                    messages=[{"role": "user", "content": user}],
                    output_format=schema,
                    **self._opus_kwargs(model, effort),
                    **extra,
                )
            except ValidationError as e:
                if not _is_truncated_json(e):
                    raise
                # Output cut off mid-JSON: the SDK raises before returning the message, same as max_tokens.
                if attempt == 0:
                    max_tokens *= 2
                    continue
                raise LLMError("response truncated twice; output truncated") from e
            self.budget.record(model, response.usage, 0)
            _check_refusal(response)
            if response.stop_reason == "max_tokens":
                if attempt == 0:
                    max_tokens *= 2
                    continue
                raise LLMError("response hit max_tokens twice; output truncated")
            if response.parsed_output is None:
                raise LLMError("no parsed output returned")
            return response.parsed_output
        raise LLMError("unreachable")  # pragma: no cover

    def search(self, *, model: str, system: str, user: str, max_searches: int) -> SearchResult:
        granted = self.budget.reserve_searches(max_searches)
        if granted == 0:
            return SearchResult(text="", citations=[], searches_used=0)
        tool_type = "web_search_20250305" if model == CHEAP_MODEL else "web_search_20260209"
        messages: list = [{"role": "user", "content": user}]
        texts: list[str] = []
        citations: list[SearchCitation] = []
        seen: set[tuple[str, str]] = set()
        used = 0
        try:
            for turn in range(MAX_PAUSE_TURNS + 1):
                remaining = granted - used
                if turn and remaining <= 0:
                    break
                tools = [{"type": tool_type, "name": "web_search", "max_uses": remaining}]
                response = self._api(model).create(
                    model=model,
                    max_tokens=DEFAULT_MAX_TOKENS,
                    system=self._system(system),
                    messages=messages,
                    tools=tools,
                    **self._opus_kwargs(model, "medium"),
                )
                n = _searches_in(response.usage)
                used += n
                self.budget.record(model, response.usage, n)
                _check_refusal(response)
                if response.stop_reason == "max_tokens":
                    raise LLMError("search response hit max_tokens")
                for block in response.content:
                    if getattr(block, "type", None) != "text":
                        continue
                    texts.append(block.text)
                    for c in getattr(block, "citations", None) or []:
                        if getattr(c, "type", None) != "web_search_result_location":
                            continue
                        key = (c.url, c.cited_text)
                        if key not in seen:
                            seen.add(key)
                            citations.append(SearchCitation(c.url, c.title or "", c.cited_text))
                if response.stop_reason != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": response.content})
        finally:
            self.budget.release_searches(granted - used)
        return SearchResult(text="".join(texts), citations=citations, searches_used=used, granted=granted)
