import threading

from flowscout.config import MAX_SEARCHES


class BudgetExceeded(Exception):
    pass


class BudgetTracker:
    """Tracks per-run web searches, tokens and cost."""

    def __init__(self, max_searches: int = MAX_SEARCHES) -> None:
        self.max_searches = max_searches
        self._lock = threading.RLock()
        self._reserved = 0
        self.searches = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read_tokens = 0
        self.cache_creation_tokens = 0
        self.cost_usd = 0.0

    def searches_left(self) -> int:
        with self._lock:
            return max(self.max_searches - self._reserved, 0)

    def reserve_searches(self, n: int) -> int:
        with self._lock:
            granted = max(min(n, self.searches_left()), 0)
            self._reserved += granted
            return granted

    def release_searches(self, n: int) -> None:
        with self._lock:
            self._reserved = max(self._reserved - max(n, 0), 0)

    def record(self, model: str, usage, searches: int) -> None:
        from flowscout.llm import cost_of

        with self._lock:
            self.searches += searches
            self.input_tokens += getattr(usage, "input_tokens", 0) or 0
            self.output_tokens += getattr(usage, "output_tokens", 0) or 0
            self.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
            self.cache_creation_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0
            self.cost_usd += cost_of(model, usage, searches)

    def totals(self) -> dict:
        with self._lock:
            return {
                "searches": self.searches,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "cache_read_tokens": self.cache_read_tokens,
                "cache_creation_tokens": self.cache_creation_tokens,
                "cost_usd": round(self.cost_usd, 6),
            }
