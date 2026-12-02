import html
import re
import unicodedata

_TRANS = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
})


_LINE_MARK = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|[-*+\u2022][ \t]+)", re.M)
_EMPHASIS = re.compile(r"\*+|(?<!\w)_+|_+(?!\w)")
_ELLIPSIS = re.compile("\u2026|\\.{3,}")
MIN_FRAGMENT_WORDS = 4


def normalize(s: str) -> str:
    s = html.unescape(s)
    s = unicodedata.normalize("NFKC", s).translate(_TRANS)
    s = _LINE_MARK.sub("", s)
    s = _EMPHASIS.sub("", s).replace("\\", "").replace("|", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _in_order(frags: list[str], hay: str) -> bool:
    pos = 0
    for f in frags:
        at = hay.find(f, pos)
        if at < 0:
            return False
        pos = at + len(f)
    return True


def quote_in_text(quote: str, text: str) -> bool:
    """Markdown- and ellipsis-tolerant containment: every fragment of >= 4 words must appear, in order.

    If that fails, each line is tried on its own: search snippets often carry page furniture that text extraction
    drops ("(Image credit: Segway)", a repeated logo caption). Short lines without a number may be skipped then;
    every line of 4+ words, and every short line with a number in it (a price, a date), must still be on the page."""
    hay = normalize(text)
    unescaped = html.unescape(quote)
    # split before normalizing: NFKC turns the ellipsis character into "..."
    frags = [normalize(f) for f in _ELLIPSIS.split(unescaped)]
    frags = [f for f in frags if len(f.split()) >= MIN_FRAGMENT_WORDS]
    if not frags:
        q = normalize(quote)
        return bool(q) and q in hay
    if _in_order(frags, hay):
        return True
    lines = [normalize(ln) for part in _ELLIPSIS.split(unescaped) for ln in re.split(r"\n+", part)]
    lines = [ln for ln in lines if len(ln.split()) >= MIN_FRAGMENT_WORDS or re.search(r"\d", ln)]
    return bool(lines) and any(len(ln.split()) >= MIN_FRAGMENT_WORDS for ln in lines) and _in_order(lines, hay)
