"""The clean submission repo (Stage C): one commit, no history, internal logs and local data left out, leak-scanned.

    python -m flowscout.submission [REF]   # builds dist/flowscout-submission (git) and dist/flowscout-v2.2.zip

The tree comes from `git archive REF`, so only tracked files are included (never .env, the database or the page
cache). The result is a fresh git repo with a single commit; push it to an empty private GitHub repo
of your own. Nothing is pushed from here.
"""
import io
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

EXCLUDED = [".env", "data/flowscout.db", "data/cache/", "docs/local/", "outputs/", "dist/",
            "docs/final-summary.md", "docs/final-log.md", "docs/overnight-log.md", "docs/overnight-summary.md",
            "docs/project-report.md", "docs/overnight-final-log.md", "docs/morning-summary.md",
            # internal docs and tooling: the brief, deck and interview prep, sharing notes, plans, agent config
            "CLAUDE.md", ".claude/", "docs/superpowers/", "docs/brief.md", "docs/deck-numbers.md",
            "docs/deck-outline.md", "docs/demo-checklist.md", "docs/interview-numbers.md", "docs/sharing.md",
            "docs/submission-email.md", "docs/navimow-demo.md"]
_LEAKS = {
    "secret": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}|\bsk-[A-Za-z0-9]{32,}|xox[abpr]-[A-Za-z0-9-]{10,}|"
                         r"AKIA[0-9A-Z]{16}|(?:ANTHROPIC_API_KEY|SLACK_BOT_TOKEN|SLACK_APP_TOKEN|APOLLO_API_KEY)"
                         r"[ \t]*=[ \t]*\S{8,}"),  # never across a line: empty .env.example values
    "internal_marker": re.compile(r"internal\s+notes|demo\s+notes|do\s+not\s+share", re.I),
    "email": re.compile(r"\b(?!git@)[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9.-]+\.[a-z]{2,}\b"),  # not SSH remotes
}
# fixtures and code that must name these patterns to test or detect them
_SCAN_SKIP = ("tests/", "flowscout/submission.py", "flowscout/evals/leaks.py", "flowscout/samples.py",
              "flowscout/nodes/account_intel.py")


def is_excluded(path: str) -> bool:
    p = path.removeprefix("./")
    return any(p == e or (e.endswith("/") and p.startswith(e)) for e in EXCLUDED)


PRIVATE_TERMS = Path(__file__).resolve().parents[1] / "docs" / "local" / "leak_terms.txt"  # gitignored


def load_private_patterns(path: Path = PRIVATE_TERMS) -> list[str]:
    """Regexes for private terms (one per line; '#' comments). They live in a gitignored file so the repo never
    contains what it guards against; a missing file means none."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [s.strip() for s in lines if s.strip() and not s.strip().startswith("#")]


def leak_scan(root: Path, private: list[str] | None = None) -> list[dict]:
    rules = dict(_LEAKS)
    pats = load_private_patterns() if private is None else private
    if pats:
        rules["private_term"] = re.compile("|".join(f"(?:{p})" for p in pats))
    hits = []
    for f in sorted(Path(root).rglob("*")):
        rel = f.relative_to(root).as_posix()
        if not f.is_file() or rel.startswith(".git/") or rel.startswith(_SCAN_SKIP):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for kind, rx in rules.items():
            for _ in rx.finditer(text):
                hits.append({"kind": kind, "file": rel})  # never the matched value
    return hits


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def build(src: Path, out: Path, ref: str = "HEAD", zip_path: Path | None = None) -> Path:
    src, out = Path(src), Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    tar = subprocess.run(["git", "-C", str(src), "archive", "--format=tar", ref], capture_output=True, check=True)
    with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
        members = [m for m in t.getmembers() if not is_excluded(m.name)]
        t.extractall(out, members=members, filter="data")
    hits = leak_scan(out)
    if hits:
        raise RuntimeError(f"leak scan failed: {hits[:10]}")
    _git(out, "init", "-q", "-b", "main")
    _git(out, "add", "-A")
    def _config(key: str) -> str:  # unset on CI machines: never fail the build for it
        p = subprocess.run(["git", "-C", str(src), "config", key], capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else ""

    name = _config("user.name") or "Flowscout"
    email = _config("user.email") or "flowscout@example.com"
    _git(out, "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m",
         "Flowscout: Flowcode opportunity agent (submission)")
    if zip_path is not None:
        Path(zip_path).parent.mkdir(parents=True, exist_ok=True)
        _git(out, "archive", "--format=zip", "--prefix=flowscout/", "-o", str(Path(zip_path).resolve()), "HEAD")
    return out


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    ref = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    repo = build(root, root / "dist" / "flowscout-submission", ref, root / "dist" / "flowscout-v2.2.zip")
    files = _git(repo, "ls-files").split()
    print(f"{repo}: 1 commit, {len(files)} files; zip: {root / 'dist' / 'flowscout-v2.2.zip'}")
