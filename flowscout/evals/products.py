"""Correct Flowcode products (item 8): every product is a real Flowcode product, and the idea includes the entry
product its touchpoint needs (physical: a code; digital: a link or a FlowHub reached by link; both: one of each).
Validated by a 25-case test set (tests/fixtures/catalog_cases.json). CRMArena-Pro (Huang et al., arXiv 2505.18878)
finds leading agents reach only ~58% single-turn success on business tasks, so we check products rather than trust them.
"""
from flowscout.catalog import knowledge as kb
from flowscout.models import CompanyRun

CODES = {"Flowcodes®", "GS1 Code Templates"}
LINKS = {"FlowURLs™", "FlowHubs™"}


def real_products() -> set[str]:
    return {p["name"] for p in kb.docs_products()} | CODES | LINKS


def product_check(products: list[str], kind: str, real: set[str] | None = None) -> tuple[bool, str]:
    real = real if real is not None else real_products()
    fake = [p for p in products if p not in real]
    if fake:
        return False, f"not Flowcode products: {', '.join(fake)}"
    has_code, has_link = any(p in CODES for p in products), any(p in LINKS for p in products)
    if kind == "physical" and not has_code:
        return False, "a physical touchpoint needs a code (Flowcodes® or GS1 Code Templates)"
    if kind == "digital" and (not has_link or (has_code and "FlowURLs™" not in products and
                                                "FlowHubs™" not in products)):
        return False, "a digital touchpoint needs a link (FlowURLs™) or a FlowHub reached by link"
    if kind == "digital" and has_code and not has_link:
        return False, "a code alone can't reach a digital touchpoint"
    if kind == "both" and not (has_code and has_link):
        return False, "a physical-and-digital touchpoint needs a code and a link"
    return True, "ok"


def products_eval(run: CompanyRun) -> dict:
    kinds = {t.name: t.channel_kind for t in run.touchpoints}
    real = real_products()
    correct, failures = 0, []
    for o in sorted(run.opportunities, key=lambda o: o.rank):
        ok, reason = product_check(o.flowcode_products, kinds.get(o.touchpoint, "physical"), real)
        correct += ok
        if not ok:
            failures.append({"rank": o.rank, "title": o.title, "products": o.flowcode_products, "reason": reason})
    n = len(run.opportunities)
    return {"n": n, "correct": correct, "rate": correct / n if n else None, "failures": failures}
