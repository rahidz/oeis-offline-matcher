from math import comb, factorial

from oeis_matcher.formulas import discover_formulas


def test_catalan_ratio_fits_then_validates_with_absolute_indices():
    terms = [comb(2*n, n) // (n+1) for n in range(25)]
    (model,) = [m for m in discover_formulas(terms[:20], index_origin=-3) if m["family"] == "rational_ratio"]
    assert model["numerator"] == [14, 4]
    assert model["denominator"] == [5, 1]
    assert model["formula"] == "(n + 5)*a(n + 1) = (4*n + 14)*a(n)"
    assert model["seeds"] == [1]
    assert model["start_index"] == -3
    assert model["validation"] == {"fit_terms": 13, "holdout_terms": 7, "holdout_passed": 7, "holdout_start": 10}
    assert model["prediction_start"] == 17
    assert model["predictions"] == terms[20:25]
    assert not any(m["family"] == "rational_ratio" for m in discover_formulas([*terms[:19], terms[19] + 1]))


def test_recurrence_with_polynomial_coefficients():
    terms = [2, 5]
    for n in range(-2, 26):
        terms.append((n + 3) * terms[-1] + (2 * n + 7) * terms[-2])
    (model,) = [
        m for m in discover_formulas(terms[:25], index_origin=-2) if m["family"] == "polynomial_recurrence"
    ]
    assert model["order"] == 2
    assert model["degree"] == 1
    assert model["coefficients"] == [[-7, -2], [-3, -1], [1]]
    assert model["seeds"] == [2, 5]
    assert model["predictions"] == terms[25:30]


def test_constant_coefficient_recurrence_with_initial_zero():
    models = discover_formulas([0, 1, 1, 2, 3, 5, 8, 13, 21, 34])
    (model,) = models
    assert model["family"] == "polynomial_recurrence"
    assert model["formula"] == "a(n + 2) - a(n + 1) - a(n) = 0"
    assert model["seeds"] == [0, 1]
    assert model["predictions"] == [55, 89, 144, 233, 377]


def test_eventual_quasipolynomial_retains_absolute_index_and_validates_each_residue():
    terms = [99, 98, 97, 96, *(n*n // 4 for n in range(4, 40))]
    (model,) = [m for m in discover_formulas(terms, index_origin=-5) if m["family"] == "quasipolynomial"]
    assert model["period"] == 2
    assert model["start_index"] == -1
    assert model["validation"]["min_holdout_terms_per_class"] == 7
    assert model["validation"]["fit_terms"] == 22
    assert model["predictions"] == [n*n // 4 for n in range(40, 45)]
    assert "a(2m - 1)" in model["formula"]
    assert not any(
        m["family"] == "quasipolynomial"
        for m in discover_formulas([*terms[:-1], terms[-1] + 1], index_origin=-5)
    )


def test_formula_survives_a_singular_or_nonintegral_first_prediction():
    for terms in ([factorial(n) for n in reversed(range(13))], [2**n for n in reversed(range(13))]):
        (model,) = [m for m in discover_formulas(terms) if m["family"] == "rational_ratio"]
        assert model["validation"]["holdout_passed"] == 5
        assert model["predictions"] == []


def test_formula_search_limits():
    terms = [2**n for n in range(20)]
    assert discover_formulas([*terms, None]) == []
    assert discover_formulas(terms, should_stop=lambda: True) == []
    models = discover_formulas(terms, prediction_count=100)
    assert len(models[0]["predictions"]) == 64
    assert not any(
        m["family"] == "quasipolynomial"
        for m in discover_formulas([*(2 ** (i*i + 8) for i in range(9)), *(n*n // 4 for n in range(9, 60))])
    )
