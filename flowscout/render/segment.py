"""Segment leaderboard and insights as Markdown (outputs/segments/<segment>.md)."""
from flowscout.render.markdown import host


def _src(s) -> str:
    return f"[{host(s.url)}]({s.url})" + (f" ({s.date})" if s.date else " (undated)")


def segment_markdown(name: str, board: list[dict], ins: dict, plan_rows: list[dict]) -> str:
    out = [f"# {name}: segment leaderboard", "",
           "Ranked by total opportunity score (sum of each company's top-5 scores); ties by est. FlowIDs. "
           "FlowIDs are model estimates. Built from saved plans: no new searches, $0.", "",
           "| # | Company | Score | Ideas | Est. FlowIDs/mo, top 3 (model estimate) | Live campaigns | Confidence | Plan date |",
           "|---|---|---|---|---|---|---|---|"]
    for p in board:
        e = p["est_monthly_flowids"]
        out.append(f"| {p['rank']} | {p['company']} | {p['total_score']} | {p['opportunity_count']} | "
                   f"{e['low']:,}–{e['high']:,} | {len(p['live_campaigns'])} | {p['confidence']} | "
                   f"{p['run_at']:%Y-%m-%d} |")
    older = [p["company"] for p in board if not p["has_campaigns"]]
    if older:
        names = older[0] if len(older) == 1 else ", ".join(older[:-1]) + " and " + older[-1]
        out += ["", f"Note: {names} {'was' if len(older) == 1 else 'were'} researched by an earlier agent "
                    "version without campaign tracking, so live campaigns show 0. Re-research to compare like for like."]
    out += ["", "## Lead idea per company", ""]
    out += [f"- **{p['company']}**: {p['top_opportunity']}" for p in board]
    out += ["", "## Common touchpoints", ""]
    out += [f"- **{c['touchpoint']}**: {', '.join(c['companies'])}. Sources: "
            + "; ".join(_src(s) for s in c["sources"]) for c in ins["common_touchpoints"]] or ["- None yet."]
    out += ["", "## White space", ""]
    out += [f"- **{w['gap']}**: {w['why_it_matters']} ({', '.join(w['companies'])}). Sources: "
            + "; ".join(_src(s) for s in w["sources"]) for w in ins["white_space"]] or [
        "- None found: every channel these brands are active on is pitched in at least one of their plans."]
    out += ["", "## Why now", ""]
    out += [f"- **{w['company']}**: {w['trigger']} ({w['status']}"
            + (f", from {w['date']}" if w["date"] else "") + (f" to {w['end']}" if w["end"] else "") + ")"
            + (f". Source: {_src(w['sources'][0])}" if w["sources"] else "") for w in ins["why_now"]] or [
        "- No live or upcoming campaigns in the saved plans."]
    missing = [r for r in plan_rows if not r["run_id"]]
    if missing:
        out += ["", "## Not researched yet", "",
                f"{len(missing)} seed companies have no plan: {', '.join(r['seed'] for r in missing)}. "
                f"About ${sum(r['est_cost'] for r in missing):.2f} to research them all "
                "(`flowscout segment run` asks before spending)."]
    return "\n".join(out) + "\n"
