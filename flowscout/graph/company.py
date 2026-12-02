"""The company graph: resolve -> plan -> research <-> source_check -> free_sources -> account_intel -> touchpoints -> ideate
-> journeys -> skeptic -> ground -> verify_gate -> rank -> rep_kit -> glance."""
import sys
import traceback
from typing import Callable

from langgraph.graph import END, StateGraph

from flowscout.deps import Deps
from flowscout.graph.state import RunState
from flowscout.nodes.account_intel import account_intel
from flowscout.nodes.free_sources import free_sources
from flowscout.nodes.glance import glance
from flowscout.nodes.ground import ground_numbers
from flowscout.nodes.skeptic import skeptic
from flowscout.nodes.ideate import ideate_touchpoints
from flowscout.nodes.journeys import journeys_and_match
from flowscout.nodes.people_roster import people_roster
from flowscout.nodes.plan_queries import plan_queries
from flowscout.nodes.rank import rank
from flowscout.nodes.rep_kit import rep_kit
from flowscout.nodes.research import research
from flowscout.nodes.resolve import after_resolve, resolve
from flowscout.nodes.source_check import after_source_check, source_check
from flowscout.nodes.touchpoints import touchpoints
from flowscout.nodes.verify_gate import verify_gate

# Two source_check retry loops add up to 2 * 2 extra steps; leave plenty of room.
RECURSION_LIMIT = 60


OnStep = Callable[[str, dict], None]


def _report(on_step: OnStep | None, name: str, out: dict) -> dict:
    """Tell a watcher (the live-run page) that a node finished. A watcher problem never affects the run."""
    if on_step is not None:
        try:
            on_step(name, out)
        except Exception:  # noqa: BLE001
            print(traceback.format_exc(), file=sys.stderr)
    return out


def _guarded(name: str, fn: Callable, deps: Deps, on_step: OnStep | None = None) -> Callable[[RunState], dict]:
    """Run a node; on any exception record it, mark the run partial and flag it so routing ends the run."""
    def run(state: RunState) -> dict:
        try:
            return _report(on_step, name, fn(state, deps=deps))
        except Exception as exc:  # noqa: BLE001 - the run is saved with whatever exists
            print(traceback.format_exc(), file=sys.stderr)
            out: dict = {"errors": list(state.get("errors") or []) + [f"{name}: {exc}"],
                         "partial": True, "failed": True}
            if not state.get("partial_reason"):
                out["partial_reason"] = f"{name} failed: {exc}"
            return out
    return run


def _soft(name: str, fn: Callable, deps: Deps, on_step: OnStep | None = None) -> Callable[[RunState], dict]:
    """Run an optional node: on any exception log `name: msg` and continue; never partial, never failed."""
    def run(state: RunState) -> dict:
        try:
            return _report(on_step, name, fn(state, deps=deps))
        except Exception as exc:  # noqa: BLE001 - the run continues with what it has
            print(traceback.format_exc(), file=sys.stderr)
            return _report(on_step, name, {"errors": list(state.get("errors") or []) + [f"{name}: {exc}"]})
    return run


def _report_only(name: str, fn: Callable, deps: Deps, on_step: OnStep | None = None) -> Callable[[RunState], dict]:
    """A node that handles its own errors (it must fail closed, not skip): only report it to the watcher."""
    return lambda state: _report(on_step, name, fn(state, deps=deps))


def _then(target: str) -> Callable[[RunState], str]:
    return lambda state: END if state.get("failed") else target


def build_company_graph(deps: Deps, on_step: OnStep | None = None):
    g = StateGraph(RunState)
    nodes = [("resolve", resolve), ("plan_queries", plan_queries), ("research", research),
             ("source_check", source_check), ("touchpoints", touchpoints),
             ("ideate_touchpoints", ideate_touchpoints), ("journeys_and_match", journeys_and_match),
             ("rank", rank)]
    for name, fn in nodes:
        g.add_node(name, _guarded(name, fn, deps, on_step))
    g.add_node("free_sources", _soft("free_sources", free_sources, deps, on_step))
    g.add_node("account_intel", _soft("account_intel", account_intel, deps, on_step))
    g.add_node("people_roster", _soft("people_roster", people_roster, deps, on_step))  # Stage A
    g.add_node("rep_kit", _soft("rep_kit", rep_kit, deps, on_step))
    g.add_node("glance", _soft("glance", glance, deps, on_step))
    g.add_node("skeptic", _soft("skeptic", skeptic, deps, on_step))  # CoVe check (arXiv 2309.11495)
    g.add_node("ground", _soft("ground", ground_numbers, deps, on_step))  # unsourced numbers out (fix 1c)
    # shipping gate in the live path: judge + 4 checks before rank, emails and publication (fails closed)
    g.add_node("verify_gate", _report_only("verify_gate", verify_gate, deps, on_step))
    g.set_entry_point("resolve")
    g.add_conditional_edges(
        "resolve", lambda s: END if s.get("failed") or after_resolve(s) == "stop" else "plan_queries",
        ["plan_queries", END])
    g.add_conditional_edges("plan_queries", _then("research"), ["research", END])
    g.add_conditional_edges("research", _then("source_check"), ["source_check", END])
    g.add_conditional_edges(
        "source_check",
        lambda s: END if s.get("failed") else ("free_sources" if after_source_check(s) == "touchpoints"
                                               else "research"),
        ["research", "free_sources", END])
    g.add_edge("free_sources", "account_intel")  # free feeds (YouTube, newsroom, News, leadership page)
    g.add_edge("account_intel", "people_roster")
    g.add_edge("people_roster", "touchpoints")
    g.add_conditional_edges("touchpoints", _then("ideate_touchpoints"), ["ideate_touchpoints", END])
    g.add_conditional_edges("ideate_touchpoints", _then("journeys_and_match"), ["journeys_and_match", END])
    g.add_conditional_edges("journeys_and_match", _then("skeptic"), ["skeptic", END])
    g.add_edge("skeptic", "ground")
    g.add_edge("ground", "verify_gate")
    g.add_edge("verify_gate", "rank")
    g.add_conditional_edges("rank", _then("rep_kit"), ["rep_kit", END])
    g.add_edge("rep_kit", "glance")
    g.add_edge("glance", END)
    return g.compile()
