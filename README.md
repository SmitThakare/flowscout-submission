# Flowscout

[![tests](https://github.com/SmitThakare/flowscout-submission/actions/workflows/tests.yml/badge.svg)](https://github.com/SmitThakare/flowscout-submission/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)

![Segway Navimow account plan](docs/img/navimow-header-glance.png)

Give it a company name or website. Flowscout researches what the company is doing **right now** (launches, retail, events, campaigns, partners, the people who own them) and returns a ranked account plan of where Flowcode could help. Every idea says **what's happening**, **why Flowcode fits** and **where it was found**: a dated source and the exact quote.

## Quick start (no API key)

```bash
git clone https://github.com/SmitThakare/flowscout-submission flowscout && cd flowscout
python3 -m venv .venv && . .venv/bin/activate      # Python 3.11+
pip install -e .
flowscout load samples/navimow.json                # the sample plan into a local database
flowscout serve                                    # open http://127.0.0.1:8000
```

On the home page, type **Segway Navimow** and click **Search**: the saved research plays back for free, then the plan opens. Approve an idea, then `flowscout export hubspot` writes the HubSpot CSV.

**Research a new company** (needs `ANTHROPIC_API_KEY` in `.env`; see `.env.example`): `flowscout company "Mammotion"`.
About 12 minutes and about $4.50 (the sample run; the in-run judge adds about $0.30). To offer **Run live** on the web page too, start it with `FLOWSCOUT_ALLOW_LIVE=1 flowscout serve`.

- **Samples:**
  - [Segway Navimow plan](samples/navimow.md) ([JSON](samples/navimow.json)): ranked ideas, the owner of each idea, one draft email per top idea;
  - [Husqvarna](samples/husqvarna.md) (earlier version: v2.1 code, Nov 27; not rerun);
  - [HubSpot import CSV](samples/hubspot_import_sample.csv);
  - Eval reports: [final (3 runs)](samples/evals/final-2026-11-29.md) and [v1 baseline](docs/evals/report.md).
- **Screenshots:** [docs/img/](docs/img/).
- **Tests:** `make test` or `pytest -q` (no network, about 10 s).

## Tradeoffs

- **A fixed graph, not an open-ended agent:** typed, testable steps and a predictable cost (at most 23 searches per company).
- **Verify, then ship:** inside every run, before ranking and emails, a gate keeps only claims whose quote is on the page,
  dated, and judged supported and not overstated (it fails closed).
- **People from public sources, plus Apollo names labelled "likely":** never emails or phones.
- **Realism over novelty:** ideas are ranked by timing and feasibility, not by how new they sound.
- **Core first, extras past the timebox:** company in, sourced plan out stands alone; evals, people, emails, watch and segment modes sit on top.

Details: [docs/design.md](docs/design.md).

## How it works

![Flowscout pipeline](docs/img/architecture.png)

A LangGraph pipeline with typed state, saved to SQLite. Haiku searches, extracts and checks quotes; Opus writes touchpoints and ideas; a Sonnet judge checks every claim
against its page before ranking (the shipping gate); ranking and owner choice are plain code; then Opus writes the emails.
File by file, with diagrams: [docs/code-walkthrough.md](docs/code-walkthrough.md).

## Research basis

Nine papers shaped how Flowscout researches, checks and ranks. The changes were measured together, v1 pipeline vs.
final ([docs/evals/final-2026-11-29.md](docs/evals/final-2026-11-29.md)), not one paper at a time. "Every run" =
inside the live pipeline; "`make eval`" = the offline quality check on saved runs. More: [docs/references.md](docs/references.md).

| Paper | What we built from it |
|---|---|
| Chaganti, [On-Device Deep Research at 4B](https://arxiv.org/abs/2607.12257) (arXiv 2026) | Every run: writers read about 1,500 characters of the real page around every quote |
| Onweller et al., [Cited but Not Verified](https://arxiv.org/abs/2605.06635) (arXiv 2026) | Every run: four checks per claim (quote on the page, dated, supported, not overstated) in the shipping gate |
| Tang, Laban, Durrett, [MiniCheck](https://arxiv.org/abs/2404.10774) (EMNLP 2024) | `make eval`: a free local fact-checker first; only hard cases go to the paid judge |
| Dhuliawala et al., [Chain-of-Verification](https://arxiv.org/abs/2309.11495) (arXiv 2023) | Every run: a skeptic step re-checks each sentence against its evidence and tones down overclaims |
| Hirsch et al., [Who is the Agent to Blame?](https://arxiv.org/abs/2608.24306) (EMNLP 2026) | Every run: numbers no source states are removed. `make eval`: each step checked against its own inputs |
| Li et al., [DeepResearch Bench II](https://arxiv.org/abs/2601.08536) (arXiv 2026) | `make eval`: 20 yes/no checks per plan (recall, analysis, presentation) |
| Bhandari et al., [Actionable Advice](https://arxiv.org/abs/2601.12338) (arXiv 2026) | `make eval`: an 8-dimension rubric for recommendations, including feasibility and actionability |
| Si, Hashimoto, Yang, [The Ideation-Execution Gap](https://arxiv.org/abs/2506.20803) (ICLR 2026) | Every run: ranking weighs realism over novelty |
| Huang et al., [CRMArena-Pro](https://arxiv.org/abs/2505.18878) (arXiv 2025) | Every run: only real Flowcode products, a question when a company name is ambiguous. `make eval`: no leaks of internal data |

Not from papers: an owner per idea (sales practice) and holding back every claim that fails a check (our own gate).

## Quality

A Sonnet judge (a different Claude model from the writers) reads each claim against its cached source page. Before = 3
runs on the v1 pipeline; final = 3 runs on the final code; shipped = the final runs after the shipping gate. Each cell is
the best of its 3 runs, as on the Papers page; means and ranges are in the
[final report](docs/evals/final-2026-11-29.md).

| Segway Navimow (best of 3 runs) | Before | Final | Shipped |
|---|---|---|---|
| Claims supported by their source page | 87% | 89% | 100%* |
| Overstated claims (lower is better) | 18% | 11% | 0%* |
| Claims passing all 4 checks (link, relevance, fact, date) | 50% | 79% | 100% |
| Cost / minutes per company (mean of 3) | $2.98 / 10 | $4.50 / 13 | — |

\* By construction: the gate ships only claims the judge called supported and not overstated. The honest gate number
is what it holds back (35% of claims, 26–48%). The 3 final runs were gated after the run (the same code now runs inside
every live run, since Dec 1), so their cost and time don't include the in-run judge.

How far to trust these numbers:
- One company, N=3; the judge varies ~8 points between passes.
- Judge is a different Claude model, not independent; a cross-provider judge is next.
- Human calibration: 8 labels so far; 200 planned.
- Emails: the judge averages 3.5–3.6/5 across six criteria on the 3 sample emails (N=3, 2 passes;
  [docs/evals/emails-2026-12-01.md](docs/evals/emails-2026-12-01.md)).

Every metric with N and caveats, including MiniCheck and the 20-check rubric:
[docs/evals/final-2026-11-29.md](docs/evals/final-2026-11-29.md) · [docs/evals/report.md](docs/evals/report.md) (v1 baseline).

## Running across thousands of companies

| | How |
|---|---|
| **Cost** | Today about $4.80 per company: $4.50 measured (mean of 3 final runs) plus about $0.30 for the in-run judge (estimate). At scale, about **$2,000–2,300 per 1,000** (projection, not built yet): warm prompt caching of the shared instructions and Flowcode catalog (cached input costs 5%; saves about $0.30–0.90 per company), the Batch API for runs that can wait (50% off) and one shared trigger search per segment. Pages are cached on disk, so every re-check and eval is free. `flowscout segment run` prices a batch and asks before spending. |
| **Speed** | About 13–14 minutes per company. Companies don't depend on each other, so total time is set by API rate limits, not code: 50 parallel workers would cover 1,000 companies in about **4.5 hours** (10 workers: about 22 hours). Today `flowscout segment run` does them one after another (parallel workers are a projection, not built yet). Each company can get faster too, by writing only the top ideas in depth and running independent steps side by side. After the first pass, only companies that changed are re-run. |
| **Freshness** | `flowscout watch check` (run it from cron; no scheduler is built in) re-reads each company's own feeds with no model calls: $0 in model calls per check; hosting and approved re-research are separate. |
| **Quality** | Every run: quote and number checks in code, then the judge and the shipping gate. On a sample: the 20-check rubric, MiniCheck and the email judge (`make eval`); human labels calibrate the judges. |

**Segment mode** (`/segment`, `flowscout segment leaderboard`, $0) ranks a segment's companies against each other from their saved plans and adds what they have in common: shared touchpoints, white space and why-now campaigns, each with a source. The segment's seed list, search queries and triggers live in [docs/industries.md](docs/industries.md). So far 2 of its 10 seed brands are researched (Segway Navimow, Husqvarna Automower); `flowscout segment run` prices the rest and asks before spending.

![Segment leaderboard](docs/img/segment.png)

## Always-on agent

1. `flowscout watch add <company>`, then `flowscout watch check` from cron. The first check records a baseline.
2. New items open one suggestion per company ("1 new video. Re-research? About $4.52", the company's last run cost) on
   `/watch`, and in Slack when a webhook is set.
3. A person approves (`flowscout watch approve <id>` or on `/watch`); the company is re-researched, and the segment
   leaderboard and the HubSpot export read the new plan.

![Watch page](docs/img/watch.png)

## What's next

- **Full per-segment trigger search:** search official rules, retail changes and events once per segment (automated,
  shared across every company in it), instead of today's small curated list.
- **A judge from another provider** and 200 human labels to calibrate it.
- **Scale levers:** warm prompt caching across companies, the Batch API and parallel workers (the projections above).
- **Export each idea's journey as a draft Flowcode setup** (today it is a written journey spec, not connected to Flowcode).

## AI usage

Built with Claude Code as a pair programmer; design, evals and gate decisions are mine.

## More

[Code walkthrough](docs/code-walkthrough.md) · [Design notes](docs/design.md) · [Value and ROI](docs/value.md) · [Examples: owners and emails](docs/examples.md) ·
[Research references](docs/references.md) · [Segment config](docs/industries.md) · [Output schema](docs/output-schema.md) ·
[Flowcode products](docs/flowcode.md) · [Eval reports](docs/evals/)
