from pathlib import Path

CHEAP_MODEL = "claude-haiku-5-5"
STRONG_MODEL = "claude-opus-5-5"
# Eval judge: a different model from both generators, so it does not grade its own family's writing.
JUDGE_MODEL = "claude-sonnet-5-5"

# (input, output, cache-read) USD per million tokens
PRICES: dict[str, tuple[float, float, float]] = {
    CHEAP_MODEL: (0.10, 0.50, 0.01),
    STRONG_MODEL: (4.00, 20.00, 0.20),
    JUDGE_MODEL: (2.00, 10.00, 0.10),
}

# $10 per 1,000 searches. Unconfirmed against live pricing page.
WEB_SEARCH_USD_PER_SEARCH = 0.01
MAX_SEARCHES = 23


def profile() -> str:
    """'full' (default) or 'cheap' (env FLOWSCOUT_PROFILE): cheap keeps excerpts only where claims are written
    (journeys_and_match, ~1,000 chars) and runs the CoVe skeptic on the top 5 ideas only."""
    import os
    return "cheap" if os.environ.get("FLOWSCOUT_PROFILE", "").strip().lower() == "cheap" else "full"


CHEAP_EXCERPT_CHARS = 1000
CHEAP_SKEPTIC_TOP = 5
MAX_SOURCE_AGE_DAYS = 365
# Zone for run dates in briefs and the web app (env FLOWSCOUT_TZ overrides); never the process zone.
DEFAULT_TZ = "America/New_York"

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
OUTPUTS_DIR = ROOT_DIR / "outputs"
DB_PATH = DATA_DIR / "flowscout.db"
CACHE_DIR = DATA_DIR / "cache"
CATALOG_PATH = DATA_DIR / "flowcode_catalog.json"
