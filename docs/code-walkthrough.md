# Code walkthrough: one run, file by file

![Both doors run one engine; the gate checks every claim before rank](img/code-walkthrough-pipeline.png)

1. **Entry point.** `flowscout company "Segway Navimow"` (`flowscout/cli.py`, `main()`), or Run live on the web page
   (`flowscout/web/app.py` starts a background job in `flowscout/jobs.py`). Both call the same function.
2. **Service layer.** `run_company()` in `flowscout/service.py` builds the dependencies (`flowscout/deps.py`: model
   client, database, page cache, Flowcode catalog, segment config), then runs the graph. The CLI, web app and Slack
   bot all go through this file.
3. **Graph.** `build_company_graph()` in `flowscout/graph/company.py` wires 16 steps in order. Every step takes the
   shared state (`flowscout/graph/state.py`, a typed dict) and returns only the fields it changes. Core steps stop
   the run on failure; optional steps (free sources, people, emails, glance, skeptic, ground) log an error and the
   run continues.
4. **Find** (`flowscout/nodes/`):
    - `resolve.py`: a name or URL becomes a verified `Company`; asks a question if ambiguous.
    - `plan_queries.py`: searches per channel from `docs/channels.md` and `docs/industries.md`; capped at 23.
    - `research.py`: Haiku with the web search tool, per channel in parallel; each finding becomes a `Signal` with
      URL, date and quote.
    - `source_check.py`: fetches each page (`flowscout/fetch.py`, cached by `flowscout/cache.py`) and checks the
      quote is really on it; thin channels loop back to research, at most 2 times.
5. **Understand:** `free_sources.py` (YouTube, newsroom, Google News, $0), `account_intel.py` (campaigns, partners,
   brand), `people_roster.py` (people, using `flowscout/roster.py`), `touchpoints.py` (where the brand meets people).
6. **Decide:**
    - `ideate.py` and `journeys.py`: Opus writes ideas with the Flowcode catalog summary in the prompt
      (`flowscout/catalog/context.py`); product names are checked against the catalog in code.
    - `skeptic.py`: Chain-of-Verification on each sentence.
    - `ground.py`: deletes numbers no source states.
    - `verify_gate.py`: the Sonnet judge (`flowscout/evals/verify.py`) checks each claim against its page, then
      `gate_run()` in `flowscout/gate.py` keeps only claims that pass all four checks. It fails closed: a judge error
      or an uncached page means the claim does not ship (`tests/test_live_gate.py`).
    - `rank.py`: no model call. Scores with `flowscout/scoring.py`, sets the tier, and picks the owner with
      `flowscout/owners.py`.
7. **Deliver:** `rep_kit.py` writes one email per top-3 idea (rule checks, one rewrite, then a template);
   `glance.py` writes the four-line summary.
8. **Save.** The service saves the `CompanyRun` as JSON in SQLite (`flowscout/storage.py`), saves the judge's
   verdicts, and writes a Markdown brief (`flowscout/render/markdown.py`). The web page reads it back.

## Search vs Run live on the web page

![Search replays a saved run; Run live researches. Both end on the same plan page](img/code-walkthrough-search-vs-live.png)

| | Search | Run live |
|---|---|---|
| Button sends | `mode=replay` to `POST /jobs` (`web/app.py`) | `mode=live` to `POST /jobs` (needs `FLOWSCOUT_ALLOW_LIVE=1`) |
| Handled by | `jobs.py` `start_replay()` | `jobs.py` `start_live()` (one live run at a time) |
| What runs | Loads the saved run from SQLite and replays its steps, one every 0.7 s | `service.run_company()`: the full pipeline in a background thread |
| Cost and time | $0, about 7 seconds, no model calls | About $4.50 and 12 minutes (the sample run) |
| Progress | `templates/job.html` polls `/jobs/<id>.json` every second | Same page, real steps as they finish |
| Ends on | The plan page, `GET /runs/<id>` | The same plan page |
