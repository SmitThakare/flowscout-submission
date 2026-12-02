import threading
from dataclasses import replace
from types import SimpleNamespace

from flowscout.budget import BudgetTracker
from flowscout.config import CHEAP_MODEL
from flowscout.llm import SearchResult


class FakeLLM:
    def __init__(
        self,
        parse_responses: dict[str, list] | None = None,
        search_responses: list[SearchResult] | None = None,
        budget: BudgetTracker | None = None,
    ) -> None:
        self.parse_responses = {k: list(v) for k, v in (parse_responses or {}).items()}
        self.search_responses = list(search_responses or [])
        self.budget = budget or BudgetTracker()
        self.calls: list[dict] = []
        self._lock = threading.Lock()

    def parse(self, *, model, system, user, schema, effort="medium"):
        with self._lock:
            self.calls.append({"kind": "parse", "model": model, "system": system, "user": user,
                               "schema": schema.__name__, "effort": effort})
            queue = self.parse_responses.get(schema.__name__)
            if not queue:
                raise AssertionError(f"FakeLLM: no parse response queued for {schema.__name__}")
            return queue.pop(0)

    def search(self, *, model, system, user, max_searches):
        with self._lock:
            self.calls.append({"kind": "search", "model": model, "system": system, "user": user,
                               "max_searches": max_searches})
            granted = self.budget.reserve_searches(max_searches)
            if granted == 0:
                return SearchResult(text="", citations=[], searches_used=0)
            if not self.search_responses:
                raise AssertionError("FakeLLM: no search response queued")
            result = self.search_responses.pop(0)
            self.budget.record(CHEAP_MODEL, SimpleNamespace(), result.searches_used)
            return replace(result, granted=granted)
