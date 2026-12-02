"""Stage C item 10: the clean submission repo. One commit, no history; no .env, database, page cache or docs/local;
internal logs left out (final-summary, final-log, overnight-log, overnight-summary, project-report); no shared doc
links to a file that isn't there; a leak scan of the tree finds nothing."""
import subprocess
from pathlib import Path

from flowscout.submission import EXCLUDED, build, is_excluded, leak_scan, load_private_patterns

ROOT = Path(__file__).resolve().parents[1]


def test_exclusions():
    for p in (".env", "data/flowscout.db", "data/cache/x.html", "docs/local/notes.md", "docs/final-summary.md",
              "docs/final-log.md", "docs/overnight-log.md", "docs/overnight-summary.md", "docs/project-report.md",
              "docs/overnight-final-log.md", "docs/morning-summary.md",
              "outputs/navimow.md", "dist/x.zip",
              # Nov 30: internal docs and tooling never ship
              "CLAUDE.md", ".claude/skills/x/SKILL.md", "docs/superpowers/plans/p.md", "docs/deck-numbers.md",
              "docs/deck-outline.md", "docs/demo-checklist.md", "docs/interview-numbers.md", "docs/sharing.md",
              "docs/submission-email.md", "docs/brief.md", "docs/navimow-demo.md"):
        assert is_excluded(p), p
    for p in ("README.md", "data/flowcode_catalog.json", "samples/navimow.md", "docs/design.md", "docs/value.md",
              "docs/examples.md", "docs/references.md", "docs/img/architecture.png", ".env.example"):
        assert not is_excluded(p), p


def test_readme_links_resolve_to_shipped_files():
    import re
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    tracked = set(subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout.split())
    links = [t for t in re.findall(r"\]\(([^)#\s]+)", text) if not t.startswith(("http://", "https://", "mailto:"))]
    assert links
    for link in links:
        path = link.rstrip("/")
        shipped = [f for f in tracked if (f == path or f.startswith(path + "/")) and not is_excluded(f)]
        assert shipped, link


def test_leak_terms_default_to_the_gitignored_local_file():
    from flowscout.submission import PRIVATE_TERMS
    assert PRIVATE_TERMS.name == "leak_terms.txt" and PRIVATE_TERMS.parent.name == "local"


def test_shared_docs_dont_link_excluded_files():
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout.split()
    for f in tracked:
        if is_excluded(f) or not f.endswith(".md"):
            continue
        text = (ROOT / f).read_text(encoding="utf-8")
        for ex in EXCLUDED:
            if ex.endswith(".md"):
                assert f"]({Path(ex).name})" not in text and f"]({ex})" not in text, (f, ex)


def test_leak_scan_flags_secrets_internal_prices_and_emails(tmp_path):
    (tmp_path / "a.md").write_text("key sk-ant-abcdefghijklmnopqrstuvwxyz0123 and Starter at $1,234K and ana@navimow.com")
    kinds = {h["kind"] for h in leak_scan(tmp_path, private=[r"\$1,234K"])}
    assert {"secret", "private_term", "email"} <= kinds
    (tmp_path / "a.md").write_text("Public list price $144K on AWS Marketplace.")
    (tmp_path / ".env.example").write_text("SLACK_BOT_TOKEN=\nSLACK_APP_TOKEN=\nAPOLLO_API_KEY=\n")
    (tmp_path / "b.md").write_text("git remote add origin git@github.com:someone/repo.git")
    assert leak_scan(tmp_path) == []


def test_build_works_without_a_git_identity(tmp_path, monkeypatch):
    """CI has no git user.name/email: the build must still commit (with a neutral identity)."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    out = build(ROOT, tmp_path / "s", ref="HEAD")
    assert subprocess.run(["git", "-C", str(out), "log", "--oneline"], capture_output=True, text=True).stdout


def test_build_makes_one_commit_with_no_excluded_files(tmp_path):
    out = build(ROOT, tmp_path / "flowscout-submission", ref="HEAD", zip_path=tmp_path / "s.zip")
    log = subprocess.run(["git", "-C", str(out), "log", "--oneline"], capture_output=True, text=True).stdout
    assert len(log.strip().splitlines()) == 1
    files = subprocess.run(["git", "-C", str(out), "ls-files"], capture_output=True, text=True).stdout.split()
    assert "README.md" in files and not any(is_excluded(f) for f in files)
    assert (tmp_path / "s.zip").exists()


def test_private_patterns_live_in_a_gitignored_file_not_in_code(tmp_path):
    """The internal demo price must never be written in the repo: the scanner reads it from docs/local/ (gitignored)."""
    f = tmp_path / "private-terms.txt"
    f.write_text("# comment\n\n\\$1,234K\n")
    assert load_private_patterns(f) == [r"\$1,234K"]
    assert load_private_patterns(tmp_path / "missing.txt") == []
    src = (ROOT / "flowscout" / "submission.py").read_text()
    assert "internal_price" not in src and ("private " + "demo") not in src
    assert is_excluded("docs/local/private-terms.txt")


def test_shipped_code_reads_no_file_from_an_excluded_path():
    """Nov 30: .claude/ is left out of the submission, so the product must not load config from it."""
    from flowscout.nodes.plan_queries import CHANNELS_PATH
    rel = CHANNELS_PATH.relative_to(ROOT).as_posix()
    assert not is_excluded(rel) and CHANNELS_PATH.exists(), rel
    for f in (ROOT / "flowscout").rglob("*.py"):
        if f.name != "submission.py":
            assert '".claude"' not in f.read_text(encoding="utf-8"), f
