from flowscout.text import normalize, quote_in_text


def test_normalize_quotes_and_entities():
    assert quote_in_text("Navimow’s new  X3", "<p>Navimow&#39;s new X3 series</p>")
    assert not quote_in_text("launches in Mars", "<p>Navimow&#39;s new X3 series</p>")


def test_normalize_dashes_and_whitespace():
    assert normalize("A – B\n  &amp;  C") == "a - b & c"


def test_quote_markdown_bold_vs_plain_page():
    q = "**The i2 AWD Series and the X4 Series** will be available for pre-order beginning January 16."
    page = "<p>The i2 AWD Series and the X4 Series will be available for pre-order beginning January 16.</p>"
    assert quote_in_text(q, page)


def test_quote_headings_bullets_pipes_escapes():
    page = "Specs Mow area 1000 m2 Battery 5 Ah Price 999 dollars"
    assert quote_in_text("### Specs\n- Mow area 1000 m2\n- Battery 5 Ah", page)
    assert quote_in_text("| Price \\| 999 dollars |", "Price 999 dollars")


def test_quote_ellipsis_fragments_in_order():
    page = "Alpha beta gamma delta. Some filler text goes here. Epsilon zeta eta theta iota."
    assert quote_in_text("Alpha beta gamma delta … Epsilon zeta eta theta", page)
    assert quote_in_text("Alpha beta gamma delta... Epsilon zeta eta theta", page)


def test_quote_ellipsis_out_of_order_fails():
    page = "Alpha beta gamma delta. Some filler. Epsilon zeta eta theta."
    assert not quote_in_text("Epsilon zeta eta theta … Alpha beta gamma delta", page)


def test_quote_ellipsis_absent_fragment_fails():
    page = "Alpha beta gamma delta. Some filler. Epsilon zeta eta theta."
    assert not quote_in_text("Alpha beta gamma delta … totally missing words in page", page)


def test_quote_short_fragments_ignored_but_never_zero_match():
    page = "Alpha beta gamma delta and more"
    assert quote_in_text("Alpha beta gamma delta … foo bar", page)
    assert not quote_in_text("nope … foo", page)
    assert quote_in_text("Alpha beta", page)


def test_quote_page_furniture_lines_are_skipped_but_facts_are_not():
    page = "Making the most of time outdoors. Through their new campaign Owning the Turf, Navimow and the UFL team up."
    assert quote_in_text("Segway Navimow\n\nSegway Navimow\n\nThrough their new campaign Owning the Turf, Navimow", page)
    assert quote_in_text("(Image credit: Segway)\n\nThrough their new campaign Owning the Turf", page)
    # a short line with a number is a fact: it must be on the page
    assert not quote_in_text("Price $499\n\nThrough their new campaign Owning the Turf", page)
    # a long line that is not on the page still fails
    assert not quote_in_text("Segway Navimow\n\nThrough their new campaign Owning the Moon and stars", page)
    # only short lines: nothing substantial to verify
    assert not quote_in_text("Segway Navimow\n\nNavimow UFL", page)
