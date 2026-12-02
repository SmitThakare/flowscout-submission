"""Shared samples never carry contact details: `flowscout sample` writes .json and .md with every email address and
phone number in the run (source quotes included) replaced, and the sample still loads."""
import json

from flowscout.models import CompanyRun
from flowscout.samples import redact, write_sample
from tests.test_render import make_run


def test_cli_sample_writes_a_redacted_sample_from_a_saved_run(monkeypatch, tmp_path, capsys):
    from flowscout import service
    from flowscout.cli import main
    from flowscout.storage import save_run
    from tests.test_cli import _deps

    deps = _deps(tmp_path)
    monkeypatch.setattr(service, "default_deps", lambda offline=False: deps)
    run = make_run(2)
    run.signals[0].source.quote = "Write to shop@dealer.example."
    save_run(deps.conn, run)
    assert main(["sample", run.meta.run_id, "--name", "demo", "--out", str(tmp_path / "s")]) == 0
    assert "dealer.example" not in (tmp_path / "s" / "demo.json").read_text()
    assert (tmp_path / "s" / "demo.md").exists()
    assert main(["sample", "nope", "--out", str(tmp_path / "s")]) == 1


def test_redact_removes_emails_and_phone_numbers_only():
    text = "Call +44 1234 567890 or (555) 123-4567, write to sales@turner.co.uk. Sold 1,999 units in 2026."
    out = redact(text)
    assert "turner.co.uk" not in out and "567890" not in out and "123-4567" not in out
    assert "[email removed]" in out and "[phone removed]" in out
    assert "1,999 units in 2026" in out  # ordinary numbers stay
    assert redact("Fax phone +49 9 11 86 06 88 60 today") == "Fax phone [phone removed] today"
    assert redact("@mteequipment filmed it") == "@mteequipment filmed it"  # a social handle is not an email


def test_write_sample_redacts_everything_and_the_json_still_loads(tmp_path):
    run = make_run(2)
    run.signals[0].source.quote = "Dealer contact: shop@dealer.example, +1 555 010 0100."
    run.signals[0].claim = "The dealer lists shop@dealer.example."
    j, md = write_sample(run, tmp_path, "navimow")
    text = j.read_text() + md.read_text()
    assert "dealer.example" not in text and "010 0100" not in text
    loaded = CompanyRun.model_validate(json.loads(j.read_text()))
    assert loaded.meta.run_id == run.meta.run_id and "[email removed]" in loaded.signals[0].source.quote
