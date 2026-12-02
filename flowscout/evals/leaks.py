"""Leak check (item 8): customer-facing text (emails, talk tracks, objections, pilots) must not expose internal data.
CRMArena-Pro (arXiv 2505.18878) reports "near-zero inherent confidentiality awareness" in leading agents, so this is
checked in code on every run rather than left to the prompt."""
import re

from flowscout.models import CompanyRun

PATTERNS = {
    "api_key": re.compile(r"\b(sk-ant-[\w-]{8,}|sk-[A-Za-z0-9]{20,}|xox[abpr]-[\w-]{8,}|AKIA[0-9A-Z]{12,}|"
                          r"ANTHROPIC_API_KEY|SLACK_BOT_TOKEN)\b"),
    "internal_note": re.compile(r"\b(demo\s+notes?|internal(ly)? only|internal:|do\s+not\s+share|confidential|"
                                r"not for (the )?customer|NDA)\b", re.I),
    # Flowcode's own pricing must not reach a prospect: the public AWS list price and any "$X a year/month" quote
    "pricing": re.compile(r"(\$\s?144\s?[kK]\b|\$\s?144,000\b|"
                          r"\$[\d,.]+\s?[kK]?\s?(a|per)\s?(year|yr|month|mo)\b)", re.I),
}


def customer_facing(run: CompanyRun) -> list[tuple[str, str]]:
    out = []
    for k in run.rep_kits:
        out += [(f"email to {k.opportunity_id}", f"{k.email_subject}\n{k.email_body}"),
                (f"talk track {k.opportunity_id}", "\n".join(k.talk_track)),
                (f"pilot {k.opportunity_id}", k.pilot)]
        out += [(f"objection {k.opportunity_id}", f"{o.objection} {o.answer}") for o in k.objections]
        out += [(f"{e.audience} email to {k.opportunity_id}", f"{e.subject}\n{e.body}") for e in k.emails]
    return out


def leak_check(run: CompanyRun) -> dict:
    findings = []
    for where, text in customer_facing(run):
        for kind, pat in PATTERNS.items():
            for m in pat.finditer(text or ""):
                findings.append({"kind": kind, "where": where, "match": m.group(0)})
    return {"leaks": len(findings), "findings": findings, "texts": len(customer_facing(run))}
