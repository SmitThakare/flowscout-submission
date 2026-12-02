"""Eval statistics with known answers."""
import pytest

from flowscout.evals.stats import ndcg_at_k, p50_p95, precision_at_k, tpr_tnr_kappa


def test_tpr_tnr_kappa_on_a_hand_worked_example():
    # human, judge: TP=1, FN=1, TN=2, FP=0 -> TPR .5, TNR 1.0, po .75, pe .5, kappa .5
    r = tpr_tnr_kappa([(True, True), (True, False), (False, False), (False, False)])
    assert r == {"n": 4, "tpr": 0.5, "tnr": 1.0, "kappa": 0.5, "agreement": 0.75}


def test_kappa_is_none_when_chance_agreement_is_total():
    assert tpr_tnr_kappa([(True, True), (True, True)])["kappa"] is None  # only one class: kappa undefined
    assert tpr_tnr_kappa([]) == {"n": 0, "tpr": None, "tnr": None, "kappa": None, "agreement": None}


def test_ndcg_at_k():
    assert ndcg_at_k([3, 2, 1], 5) == pytest.approx(1.0)
    assert ndcg_at_k([0, 3], 2) == pytest.approx(0.6309, abs=1e-4)  # 7/log2(3) over 7
    assert ndcg_at_k([0, 0, 0], 5) is None  # nothing relevant: undefined, not zero
    # the ideal order uses every graded idea, so a 3 ranked 6th still lowers nDCG@5:
    # DCG = 1 + 7/log2(3) = 5.4165; IDCG = 7 + 7/log2(3) + 1/log2(4) = 11.9165
    assert ndcg_at_k([1, 3, 0, 0, 0, 3], 5) == pytest.approx(0.4545, abs=1e-4)


def test_precision_at_k_counts_grade_two_and_up_as_relevant():
    assert precision_at_k([3, 2, 0, 1, 3], 5) == 0.6
    assert precision_at_k([3, 1], 5) == 0.5  # fewer than k graded: divide by what was graded
    assert precision_at_k([], 5) is None


def test_p50_p95_linear():
    assert p50_p95([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == (pytest.approx(5.5), pytest.approx(9.55))
    assert p50_p95([2.5]) == (2.5, 2.5)
    assert p50_p95([]) == (None, None)
