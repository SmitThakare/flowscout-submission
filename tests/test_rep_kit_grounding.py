"""Review round 1: prose grounding of rep kits (names, numbers, greeting), hype deletion."""
import pytest

from tests.test_rep_kit import CONTACTS, kit, run

OPP = "opp-1"


def _kit(out):
    return next(k for k in out["rep_kits"] if k.opportunity_id == OPP)


def dropped(out, what):
    """The model's kit was rejected: A3 puts the grounded template in its place and logs why."""
    return _kit(out).source == "template" and f"repkit:ungrounded:{OPP}:{what}" in out["errors"]


def kept(out):
    return _kit(out).source == "model"


def test_clean_kit_is_kept():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, a short note on the shelf idea for the Black Friday 2026 sale. "
                                         "Could the shelf reach 200 FlowIDs a month? Would you pilot it on one placement and start in January?")])
    assert kept(out)


def test_undeclared_person_in_the_body_drops_the_kit():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, Mark Lee suggested we talk.")])
    assert dropped(out, "name:Mark Lee")


@pytest.mark.parametrize("field", ["email_subject", "pilot"])
def test_names_are_checked_in_every_field(field):
    out, _, _ = run([kit(OPP, **{field: "Idea from Mark Lee"})])
    assert dropped(out, "name:Mark Lee")


def test_names_in_talk_track_and_objections_are_checked():
    out, _, _ = run([kit(OPP, talk_track=["a", "Ask Mark Lee first", "c"])])
    assert dropped(out, "name:Mark Lee")


def test_invented_number_drops_the_kit_but_numbers_from_the_opportunity_are_fine():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, shelf quizzes lift sign-ups by 40%.")])
    assert dropped(out, "number:40")
    out, _, _ = run([kit(OPP, email_body="Hi Jane, we estimate 300 FlowIDs a month at the top end. Would you pilot it on one placement and start in January?")])
    assert kept(out)  # 300 is the opportunity's own estimate


def test_stale_contact_name_is_never_allowed():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, John Roe used to run channel.")])
    assert dropped(out, "name:John Roe")


def test_greeting_must_be_the_contact_or_no_name():
    out, _, _ = run([kit(OPP, email_body="Hi Mark, short note.")])
    assert dropped(out, "greeting:Mark")
    out, _, _ = run([kit(OPP, contact_name=None, email_body="Hello there, short note. Would you pilot it on one placement and start in January?")])
    assert kept(out)


def test_company_and_product_names_are_allowed():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, Flowcodes® and FlowHubs™ on the box make Smart Rules possible "
                                         "at Home Depot.")])
    # Home Depot is in no allowed source: the retailer must come from the opportunity's own text
    assert dropped(out, "name:Home Depot")
    o = [__import__("tests.test_render", fromlist=["make_opp"]).make_opp(1, "new")]
    o[0].whats_happening = "The X3 launches at Home Depot stores."
    out, _, _ = run([kit(OPP, email_body="Hi Jane, Flowcodes® on the shelf at Home Depot. Would you pilot it on one placement and start in January?")], o=o)
    assert kept(out)


@pytest.mark.parametrize("word", ["revolutionize", "revolutionise", "revolutionary", "game-changer", "unlock",
                                  "unlocks", "leverage", "leveraging", "synergy", "seamless", "seamlessly"])
def test_hype_words_are_deleted(word):
    out, _, _ = run([kit(OPP, email_body=f"Hi Jane, a {word} idea for the shelf. {word.capitalize()} reach.")])
    body = out["rep_kits"][0].email_body.lower()
    assert word not in body and "  " not in body and out["rep_kits"][0].email_body.startswith("Hi Jane")


def test_a_sentence_starting_with_an_unknown_name_is_caught():
    out, _, _ = run([kit(OPP, email_body="Hi Jane, short note. Mark Lee suggested we talk.")])
    assert dropped(out, "name:Mark Lee")
