from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel

from flowscout.budget import BudgetTracker
from flowscout.config import CHEAP_MODEL, STRONG_MODEL
from flowscout.llm import AnthropicLLM, LLMError, LLMRefused, SearchCitation, SearchResult
from tests.fakes import FakeLLM


class Out(BaseModel):
    x: int


def u(searches=0):
    return SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=None,
                           server_tool_use=SimpleNamespace(web_search_requests=searches))


def msg(stop_reason="end_turn", content=(), usage=None, parsed=None, details=None):
    return SimpleNamespace(stop_reason=stop_reason, content=list(content), usage=usage or u(),
                           parsed_output=parsed, stop_details=details)


def test_search_with_zero_budget_does_not_call_api():
    budget = BudgetTracker(5)
    budget.reserve_searches(5)
    client = MagicMock()
    llm = AnthropicLLM(budget, client=client)
    r = llm.search(model=CHEAP_MODEL, system="s", user="u", max_searches=3)
    assert r == SearchResult(text="", citations=[], searches_used=0)
    assert client.mock_calls == []


def test_refusal_raises():
    client = MagicMock()
    client.messages.parse.return_value = msg("refusal", details=SimpleNamespace(category="cyber"))
    with pytest.raises(LLMRefused) as e:
        AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    assert e.value.category == "cyber"


def test_refusal_without_details():
    client = MagicMock()
    client.messages.parse.return_value = msg("refusal")
    with pytest.raises(LLMRefused) as e:
        AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    assert e.value.category is None


def test_parse_opus_uses_beta_with_fallback_and_adaptive_thinking():
    client = MagicMock()
    client.beta.messages.parse.return_value = msg(parsed=Out(x=1))
    llm = AnthropicLLM(BudgetTracker(), client=client)
    assert llm.parse(model=STRONG_MODEL, system="sys", user="u", schema=Out, effort="high") == Out(x=1)
    kw = client.beta.messages.parse.call_args.kwargs
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["fallbacks"] == "default"
    assert kw["thinking"] == {"type": "adaptive"}
    assert kw["output_config"] == {"effort": "high"}
    assert kw["output_format"] is Out
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in kw
    assert llm.budget.totals()["input_tokens"] == 10
    client.messages.parse.assert_not_called()


def test_parse_haiku_uses_plain_messages_without_opus_params():
    client = MagicMock()
    client.messages.parse.return_value = msg(parsed=Out(x=2))
    AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    kw = client.messages.parse.call_args.kwargs
    assert kw["max_tokens"] == 16000
    assert "thinking" not in kw and "betas" not in kw


def test_parse_max_tokens_retries_once_doubled_then_raises():
    client = MagicMock()
    client.messages.parse.side_effect = [msg("max_tokens"), msg(parsed=Out(x=3))]
    llm = AnthropicLLM(BudgetTracker(), client=client)
    assert llm.parse(model=CHEAP_MODEL, system="s", user="u", schema=Out) == Out(x=3)
    assert client.messages.parse.call_args.kwargs["max_tokens"] == 32000

    client.messages.parse.side_effect = [msg("max_tokens"), msg("max_tokens")]
    with pytest.raises(LLMError):
        llm.parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)


def _cite(url="https://a.com", title="A", text="quote"):
    return SimpleNamespace(type="web_search_result_location", url=url, title=title, cited_text=text)


def test_search_collects_citations_and_loops_on_pause_turn():
    client = MagicMock()
    b1 = SimpleNamespace(type="text", text="one ", citations=[_cite()])
    b2 = SimpleNamespace(type="text", text="two", citations=[_cite(), _cite("https://b.com", None, "q2")])
    client.messages.create.side_effect = [msg("pause_turn", [b1], u(2)), msg("end_turn", [b2], u(1))]
    llm = AnthropicLLM(BudgetTracker(15), client=client)
    r = llm.search(model=CHEAP_MODEL, system="s", user="u", max_searches=5)
    assert r.text == "one two"
    assert r.searches_used == 3
    assert r.granted == 5
    assert r.citations == [SearchCitation("https://a.com", "A", "quote"), SearchCitation("https://b.com", "", "q2")]
    first = client.messages.create.call_args_list[0].kwargs
    assert first["tools"] == [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]
    assert client.messages.create.call_count == 2
    assert llm.budget.totals()["searches"] == 3


def test_search_opus_uses_new_tool_version_via_beta():
    client = MagicMock()
    client.beta.messages.create.return_value = msg("end_turn", [], u(0))
    AnthropicLLM(BudgetTracker(), client=client).search(model=STRONG_MODEL, system="s", user="u", max_searches=2)
    kw = client.beta.messages.create.call_args.kwargs
    assert kw["tools"][0]["type"] == "web_search_20260209"
    assert kw["fallbacks"] == "default" and kw["thinking"] == {"type": "adaptive"}


def test_search_pause_turn_loop_is_capped():
    client = MagicMock()
    client.messages.create.return_value = msg("pause_turn", [], u(0))
    AnthropicLLM(BudgetTracker(), client=client).search(model=CHEAP_MODEL, system="s", user="u", max_searches=2)
    assert client.messages.create.call_count == 4


def test_fake_llm_pops_in_order_and_respects_budget():
    fake = FakeLLM({"Out": [Out(x=1), Out(x=2)]}, [SearchResult("a", [], 2)], BudgetTracker(3))
    assert fake.parse(model=CHEAP_MODEL, system="s", user="u", schema=Out).x == 1
    assert fake.parse(model=CHEAP_MODEL, system="s", user="u", schema=Out).x == 2
    assert fake.search(model=CHEAP_MODEL, system="s", user="u", max_searches=5).text == "a"
    assert fake.search(model=CHEAP_MODEL, system="s", user="u", max_searches=5) == SearchResult("", [], 0)
    assert [c["kind"] for c in fake.calls] == ["parse", "parse", "search", "search"]


def test_max_tokens_retry_passes_timeout_and_real_sdk_guard_would_fire_without_it():
    import anthropic

    real = anthropic.Anthropic(api_key="x")
    with pytest.raises(ValueError):
        real._calculate_nonstreaming_timeout(32000, None)

    client = MagicMock()
    client.messages.parse.side_effect = [msg("max_tokens"), msg(parsed=Out(x=3))]
    AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    first, second = (c.kwargs for c in client.messages.parse.call_args_list)
    assert "timeout" not in first
    assert second["max_tokens"] == 32000 and second["timeout"] == 600


def test_pause_turn_continuations_never_exceed_grant():
    client = MagicMock()
    client.messages.create.side_effect = [msg("pause_turn", [], u(2)), msg("pause_turn", [], u(1)),
                                          msg("pause_turn", [], u(5))]
    llm = AnthropicLLM(BudgetTracker(15), client=client)
    r = llm.search(model=CHEAP_MODEL, system="s", user="u", max_searches=3)
    uses = [c.kwargs["tools"][0]["max_uses"] for c in client.messages.create.call_args_list]
    assert uses == [3, 1]
    assert client.messages.create.call_count == 2
    assert r.searches_used == 3


def test_unused_searches_are_refunded():
    client = MagicMock()
    client.messages.create.return_value = msg("end_turn", [], u(2))
    budget = BudgetTracker(15)
    AnthropicLLM(budget, client=client).search(model=CHEAP_MODEL, system="s", user="u", max_searches=10)
    assert budget.searches_left() == 13


def test_refund_happens_on_error():
    client = MagicMock()
    client.messages.create.return_value = msg("refusal")
    budget = BudgetTracker(15)
    with pytest.raises(LLMRefused):
        AnthropicLLM(budget, client=client).search(model=CHEAP_MODEL, system="s", user="u", max_searches=10)
    assert budget.searches_left() == 15


def _truncation_error():
    from pydantic import TypeAdapter, ValidationError

    try:
        TypeAdapter(Out).validate_json('{"x": 1, "y": "cut off')
    except ValidationError as e:
        assert e.errors()[0]["type"] == "json_invalid"
        return e


def _schema_error():
    from pydantic import TypeAdapter, ValidationError

    try:
        TypeAdapter(Out).validate_json('{"x": "nope"}')
    except ValidationError as e:
        return e


def test_parse_truncated_json_validation_error_retries_doubled_with_timeout():
    client = MagicMock()
    client.messages.parse.side_effect = [_truncation_error(), msg(parsed=Out(x=4))]
    out = AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    assert out == Out(x=4)
    first, second = (c.kwargs for c in client.messages.parse.call_args_list)
    assert first["max_tokens"] == 16000 and second["max_tokens"] == 32000 and second["timeout"] == 600


def test_parse_truncated_json_twice_raises_llm_error():
    client = MagicMock()
    client.messages.parse.side_effect = [_truncation_error(), _truncation_error()]
    with pytest.raises(LLMError, match="truncated"):
        AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)


def test_parse_schema_mismatch_validation_error_reraises_immediately():
    from pydantic import ValidationError

    client = MagicMock()
    client.messages.parse.side_effect = [_schema_error(), msg(parsed=Out(x=1))]
    with pytest.raises(ValidationError):
        AnthropicLLM(BudgetTracker(), client=client).parse(model=CHEAP_MODEL, system="s", user="u", schema=Out)
    assert client.messages.parse.call_count == 1


def test_parse_strong_high_effort_starts_at_32000_with_timeout():
    client = MagicMock()
    client.beta.messages.parse.return_value = msg(parsed=Out(x=1))
    AnthropicLLM(BudgetTracker(), client=client).parse(model=STRONG_MODEL, system="s", user="u", schema=Out, effort="high")
    kw = client.beta.messages.parse.call_args.kwargs
    assert kw["max_tokens"] == 32000 and kw["timeout"] == 600
    AnthropicLLM(BudgetTracker(), client=client).parse(model=STRONG_MODEL, system="s", user="u", schema=Out, effort="medium")
    assert client.beta.messages.parse.call_args.kwargs["max_tokens"] == 16000
