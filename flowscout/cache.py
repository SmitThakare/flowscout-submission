import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from flowscout.config import CACHE_DIR


@dataclass
class CachedPage:
    url: str
    status: int
    text: str
    fetched_at: datetime
    full_text: str = ""
    published: date | None = None  # the page's publication date from its metadata, when it states one
    # False for entries cached before publication dates were extracted: an online fetch refreshes them.
    published_checked: bool = True


class PageCache:
    def __init__(self, dir: Path = CACHE_DIR) -> None:
        self.dir = Path(dir)

    def _path(self, url: str) -> Path:
        return self.dir / f"{hashlib.sha256(url.encode()).hexdigest()}.json"

    def get(self, url: str) -> CachedPage | None:
        """None on a miss, and also when the file is unreadable or corrupt (treated as a miss)."""
        p = self._path(url)
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            pub = d.get("published")
            return CachedPage(d["url"], d["status"], d["text"], datetime.fromisoformat(d["fetched_at"]),
                              d.get("full_text", ""), date.fromisoformat(pub) if pub else None,
                              "published" in d)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def put(self, url: str, status: int, text: str, fetched_at: datetime,
            full_text: str = "", published: date | None = None) -> CachedPage:
        self.dir.mkdir(parents=True, exist_ok=True)
        page = CachedPage(url, status, text, fetched_at, full_text, published)
        data = json.dumps({"url": url, "status": status, "text": text, "fetched_at": fetched_at.isoformat(),
                           "full_text": full_text, "published": published.isoformat() if published else None})
        # Write a temp file in the same dir, then rename: a concurrent reader never sees a half-written file.
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, self._path(url))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return page
