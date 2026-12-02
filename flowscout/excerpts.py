"""Page excerpts for the writers (item 1).

Chaganti, "On-Device Deep Research at 4B: Exposure Bounds Faithfulness, Retrieval Bounds Coverage" (arXiv 2607.12257,
Jul 2026): raising per-source exposure from 400 to 1,500 characters lifted faithfulness from 0.45 to 0.58 on
retrieved sources, for about 235 extra output tokens. Web-search citations give us ~150 characters per source, so for
every quote verified on its page (or archive copy) we cut ~1,500 characters of that page around the quote.
"""
import re

from flowscout.text import _ELLIPSIS, normalize

EXCERPT_CHARS = 1500
MIN_ANCHOR_WORDS = 4
MAX_ANCHOR_WORDS = 8


def _anchors(quote: str) -> list[list[str]]:
    """Word runs to look for, longest fragment first (markdown, line breaks and ellipses split the quote)."""
    frags = [normalize(f) for part in _ELLIPSIS.split(quote) for f in re.split(r"\n+", part)]
    words = [re.findall(r"\w+", f) for f in frags]
    return sorted((w[:MAX_ANCHOR_WORDS] for w in words if len(w) >= MIN_ANCHOR_WORDS), key=len, reverse=True)


def excerpt_around(quote: str, text: str, size: int = EXCERPT_CHARS) -> str | None:
    """About `size` characters of `text` centred on the quote, whitespace collapsed; None if the quote isn't there."""
    if not text or not quote:
        return None
    for words in _anchors(quote):
        m = re.search(r"\W+".join(map(re.escape, words)), text, re.I)
        if not m:
            continue
        window = size - 2  # room for the two ellipses
        start = max(0, (m.start() + m.end()) // 2 - window // 2)
        end = min(len(text), start + window)
        start = max(0, end - window)
        piece = text[start:end]
        if start > 0:
            piece = piece.split(None, 1)[-1] if " " in piece[:40] else piece  # drop a cut-off first word
        if end < len(text):
            piece = piece.rsplit(None, 1)[0] if " " in piece[-40:] else piece
        piece = " ".join(piece.split())
        return ("…" if start > 0 else "") + piece + ("…" if end < len(text) else "")
    return None
