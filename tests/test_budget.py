from types import SimpleNamespace

from flowscout.budget import BudgetTracker
from flowscout.config import STRONG_MODEL
from flowscout.llm import cost_of


def usage(input=0, output=0, cache_read=0, searches=0):
    return SimpleNamespace(input_tokens=input, output_tokens=output, cache_read_input_tokens=cache_read,
                           server_tool_use=SimpleNamespace(web_search_requests=searches))


def test_cost_of_opus():
    assert cost_of(STRONG_MODEL, usage(input=1_000_000), 0) == 4.00
    assert abs(cost_of(STRONG_MODEL, usage(input=1_000_000), 2) - 4.02) < 1e-9


def test_cache_read_none_counts_as_zero():
    assert cost_of(STRONG_MODEL, usage(input=1_000_000, cache_read=None), 0) == 4.00


def test_budget_grants_until_exhausted():
    t = BudgetTracker(15)
    assert t.reserve_searches(10) == 10
    assert t.reserve_searches(10) == 5
    assert t.reserve_searches(1) == 0
    assert t.searches_left() == 0


def test_record_accumulates_totals():
    t = BudgetTracker()
    t.record(STRONG_MODEL, usage(input=1000, output=500, cache_read=200), 2)
    t.record(STRONG_MODEL, usage(input=1000, output=0, cache_read=None), 0)
    totals = t.totals()
    assert totals["searches"] == 2
    assert totals["input_tokens"] == 2000
    assert totals["output_tokens"] == 500
    assert totals["cache_read_tokens"] == 200
    # 2000 in*4 + 500 out*20 + 200 cache*0.20 per million, plus 2 searches
    assert totals["cost_usd"] == round((2000 * 4 + 500 * 20 + 200 * 0.20) / 1e6 + 0.02, 6)


def test_cache_write_priced_at_1_25x_input_and_tracked():
    u = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                        cache_creation_input_tokens=1_000_000)
    assert cost_of(STRONG_MODEL, u, 0) == 5.00
    t = BudgetTracker()
    t.record(STRONG_MODEL, u, 0)
    assert t.totals()["cache_creation_tokens"] == 1_000_000
    assert t.totals()["cost_usd"] == 5.00


def test_release_searches():
    t = BudgetTracker(15)
    t.reserve_searches(10)
    t.release_searches(8)
    assert t.searches_left() == 13
    t.release_searches(100)
    assert t.searches_left() == 15


def test_reserve_is_thread_safe():
    import threading
    b = BudgetTracker(15)
    got = []
    barrier = threading.Barrier(40)

    def work():
        barrier.wait()
        got.append(b.reserve_searches(1))

    threads = [threading.Thread(target=work) for _ in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(got) == 15
    assert b.searches_left() == 0
