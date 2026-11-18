"""Bounded, exact formula discovery independent of the OEIS catalog."""

from collections.abc import Callable, Collection, Iterable, Sequence
from fractions import Fraction
from math import comb, gcd, lcm

from .quasipolynomial import MIN_HOLDOUT, detect_quasipolynomial

MAX_RATIO_DEGREE = 3
MAX_RECURRENCE_ORDER = 4
MAX_COEFFICIENT_DEGREE = 2
MAX_INITIAL_EXCEPTIONS = 8
MAX_PREDICTIONS = 64
MAX_TERM_BITS = 4096
MAX_COEFFICIENT_BITS = 256


class _Cancelled(Exception):
    pass


def _primitive(row: list[int]) -> list[int]:
    divisor = gcd(*row)
    return [x // divisor for x in row] if divisor > 1 else row


def _kernel(rows: Iterable[list[int]], size: int, check: Callable[[], None]) -> list[int] | None:
    """Find a unique candidate up to scale; the caller checks remaining rows."""
    basis: dict[int, list[int]] = {}
    for row in rows:
        check()
        row = _primitive(row)
        for k, pivot in sorted(basis.items()):
            if row[k]:
                row = _primitive([pivot[k] * a - row[k] * b for a, b in zip(row, pivot)])
        col = next((i for i, value in enumerate(row) if value), None)
        if col is None:
            continue
        basis[col] = row
        if len(basis) == size - 1:
            break
    else:
        return None

    vector = [Fraction(0)] * size
    free = next(i for i in range(size) if i not in basis)
    vector[free] = Fraction(1)
    for col, pivot in sorted(basis.items(), reverse=True):
        vector[col] = -sum((pivot[j] * vector[j] for j in range(col + 1, size)), Fraction(0)) / pivot[col]
    scale = lcm(*(value.denominator for value in vector))
    if next(value for value in reversed(vector) if value) < 0:
        scale = -scale
    return [int(scale * value) for value in vector]


def _polynomial_value(coefficients: list[int], n: int) -> int:
    value = 0
    for coefficient in reversed(coefficients):
        value = value * n + coefficient
    return value


def _recurrence_next(coefficients: list[list[int]], n: int, previous: list[int]) -> int | None:
    lead = _polynomial_value(coefficients[-1], n)
    if not lead:
        return None
    rhs = -sum(_polynomial_value(poly, n) * a for poly, a in zip(coefficients[:-1], previous))
    value, remainder = divmod(rhs, lead)
    return None if remainder else value


def _find_recurrence(
    train: list[int], origin: int, ratio: bool, check: Callable[[], None]
) -> list[list[int]] | None:
    if ratio:
        shapes = [(p + 1, q + 1) for p in range(MAX_RATIO_DEGREE + 1) for q in range(MAX_RATIO_DEGREE + 1)]
    else:
        # The ratio family covers order one.
        shapes = [
            (d + 1,) * (order + 1)
            for order in range(2, MAX_RECURRENCE_ORDER + 1)
            for d in range(MAX_COEFFICIENT_DEGREE + 1)
        ]
    for shape in sorted(shapes, key=lambda s: (sum(s), len(s), max(s), s)):
        check()
        order = len(shape) - 1
        size = sum(shape)
        if len(train) - order < size - 1:
            continue
        rows = (
            [
                train[i + shift] * (origin + i) ** degree
                for shift, width in enumerate(shape)
                for degree in range(width)
            ]
            for i in range(len(train) - order)
        )
        candidate = _kernel(rows, size, check)
        if candidate is None or any(abs(c).bit_length() > MAX_COEFFICIENT_BITS for c in candidate):
            continue
        polynomials = []
        offset = 0
        for width in shape:
            polynomial = candidate[offset:offset + width]
            while len(polynomial) > 1 and not polynomial[-1]:
                polynomial.pop()
            polynomials.append(polynomial)
            offset += width
        if not any(polynomials[-1]) or (not ratio and not any(polynomials[0])):
            continue
        for i in range(len(train) - order):
            check()
            if _recurrence_next(polynomials, origin + i, train[i:i + order]) != train[i + order]:
                break
        else:
            return polynomials
    return None


def _signed_sum(terms: Iterable[tuple[bool, str]]) -> str:
    pieces: list[str] = []
    for negative, text in terms:
        prefix = (" - " if negative else " + ") if pieces else ("-" if negative else "")
        pieces.append(prefix + text)
    return "".join(pieces) or "0"


def _multiple(coefficients: list[int], shift: int) -> str:
    argument = f"n + {shift}" if shift else "n"
    term = f"a({argument})"
    if coefficients in ([0], [1], [-1]):
        return {0: "0", 1: term, -1: f"-{term}"}[coefficients[0]]
    terms = []
    for power, coefficient in reversed(list(enumerate(coefficients))):
        if not coefficient:
            continue
        magnitude = abs(coefficient)
        basis = "" if power == 0 else "n" if power == 1 else f"n^{power}"
        factor = str(magnitude) if not basis else basis if magnitude == 1 else f"{magnitude}*{basis}"
        terms.append((coefficient < 0, factor))
    polynomial = _signed_sum(terms)
    if len(coefficients) > 1 or polynomial.startswith("-"):
        polynomial = f"({polynomial})"
    return f"{polynomial}*{term}"


def _recurrence_model(coefficients: list[list[int]], train: list[int], origin: int, ratio: bool) -> tuple[dict, Callable]:
    order = len(coefficients) - 1
    model = {"order": order, "seeds": train[:order], "start_index": origin}
    if ratio:
        p = [-c for c in coefficients[0]]
        q = coefficients[1]
        model.update(
            family="rational_ratio", numerator=p, denominator=q,
            formula=f"{_multiple(q, 1)} = {_multiple(p, 0)}",
        )
    else:
        terms = []
        for shift in range(order, -1, -1):
            poly = coefficients[shift]
            if poly == [0]:
                continue
            negative = poly[-1] < 0
            terms.append((negative, _multiple([-c for c in poly] if negative else poly, shift)))
        model.update(
            family="polynomial_recurrence", coefficients=coefficients,
            degree=max(map(len, coefficients)) - 1, formula=f"{_signed_sum(terms)} = 0",
        )

    def predict(values: list[int]) -> int | None:
        return _recurrence_next(coefficients, origin + len(values) - order, values[-order:])

    return model, predict


def _quasipolynomial_model(
    train: list[int], origin: int, holdout_count: int, should_stop: Callable[[], bool] | None
) -> tuple[dict, Callable] | None:
    for skip in range(MAX_INITIAL_EXCEPTIONS + 1):
        if len(train) - skip < 1 + MIN_HOLDOUT or (should_stop is not None and should_stop()):
            return None
        fit = detect_quasipolynomial(train[skip:], index_origin=origin + skip, should_stop=should_stop)
        if fit is not None and fit["period"] * MIN_HOLDOUT <= holdout_count:
            break
    else:
        return None
    period = fit["period"]
    branches = {branch["residue"]: branch for branch in fit["constituents"]}

    def predict(values: list[int]) -> int:
        index = origin + len(values)
        branch = branches[index % period]
        m = (index - branch["first_index"]) // period
        return sum(c * comb(m, k) for k, c in enumerate(branch["coefficients"]))

    return {
        "family": "quasipolynomial", "period": period, "formula": fit["formula"],
        "constituents": [{k: v for k, v in branch.items() if k not in {"fit_terms", "holdout_terms"}}
                         for branch in fit["constituents"]],
        "start_index": origin + skip, "seeds": [],
    }, predict


def discover_formulas(
    seq: Sequence[int | None], *, index_origin: int = 0, prediction_count: int = 5,
    should_stop: Callable[[], bool] | None = None,
    families: Collection[str] = ("rational_ratio", "polynomial_recurrence", "quasipolynomial"),
) -> list[dict]:
    """Fit at most one model per family on the first two thirds of the query.

    Choose the first training fit in increasing coefficient count (or fewest
    skipped terms then smallest period). Validate this frozen choice on every
    untouched term; do not try alternative models based on holdout failures.
    Only exact, integer-valued predictions are reported. Polynomial coefficient
    lists are in increasing powers of the actual index n. Extrapolation stops
    at a zero leading coefficient, noninteger output or an 8192-bit limit.
    """
    if len(seq) < 5:
        return []
    model_rows: list[dict] = []

    def check() -> None:
        if should_stop is not None and should_stop():
            raise _Cancelled

    try:
        terms = []
        for i, value in enumerate(seq):
            if i % 256 == 0:
                check()
            if value is None or abs(value).bit_length() > MAX_TERM_BITS:
                return []
            terms.append(value)
        split = len(terms) * 2 // 3
        train, holdout = terms[:split], terms[split:]

        for family in ("rational_ratio", "polynomial_recurrence", "quasipolynomial"):
            if family not in families:
                continue
            if family == "quasipolynomial":
                fitted = _quasipolynomial_model(train, index_origin, len(holdout), should_stop)
            else:
                ratio = family == "rational_ratio"
                coefficients = _find_recurrence(train, index_origin, ratio, check)
                fitted = None if coefficients is None else _recurrence_model(coefficients, train, index_origin, ratio)
            check()
            if fitted is None:
                continue
            model, predict = fitted
            values = train[:]
            for actual in holdout:
                check()
                if predict(values) != actual:
                    break
                values.append(actual)
            else:
                for _ in range(min(prediction_count, MAX_PREDICTIONS)):
                    if should_stop is not None and should_stop():
                        break
                    prediction = predict(values)
                    if prediction is None or abs(prediction).bit_length() > 2 * MAX_TERM_BITS:
                        break
                    values.append(prediction)
                validation = {
                    "fit_terms": split - (model["start_index"] - index_origin),
                    "holdout_terms": len(holdout), "holdout_passed": len(holdout),
                    "holdout_start": index_origin + split,
                }
                if family == "quasipolynomial":
                    validation["min_holdout_terms_per_class"] = len(holdout) // model["period"]
                model_rows.append({
                    **model, "index_origin": index_origin, "validation": validation,
                    "prediction_start": index_origin + len(terms), "predictions": values[len(terms):],
                })
    except _Cancelled:
        pass
    return model_rows
