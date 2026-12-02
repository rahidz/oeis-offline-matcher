"""Bounded, exact formula discovery independent of the OEIS catalog."""

from collections.abc import Callable, Collection, Iterable, Sequence
from fractions import Fraction
from itertools import islice
from math import comb, gcd, lcm

from .quasipolynomial import MIN_HOLDOUT, detect_quasipolynomial
from .recurrences import constant_recurrence

MAX_RATIO_DEGREE = 3
MAX_HOLONOMIC_ORDER = 6
MAX_COEFFICIENT_DEGREE = 3
MAX_OGF_POWER = 3
MAX_OGF_DEGREE = 2
MAX_INITIAL_EXCEPTIONS = 8
MAX_PREDICTIONS = 64
MAX_TERM_BITS = 4096
MAX_COEFFICIENT_BITS = 256
_PRIME = 2**61 - 1


class _Cancelled(Exception):
    pass


def _primitive(row: list[int]) -> list[int]:
    divisor = gcd(*row)
    return [x // divisor for x in row] if divisor > 1 else row


def _full_rank_mod_prime(rows: Iterable[list[int]], size: int, check: Callable[[], None]) -> bool:
    basis: dict[int, list[int]] = {}
    for row in rows:
        check()
        row = [value % _PRIME for value in row]
        for k, pivot in sorted(basis.items()):
            if factor := row[k]:
                row[k:] = [(a - factor * b) % _PRIME for a, b in zip(row[k:], pivot[k:])]
        col = next((i for i, value in enumerate(row) if value), None)
        if col is not None:
            if len(basis) == size - 1:
                return True
            inverse = pow(row[col], -1, _PRIME)
            basis[col] = [(inverse * value) % _PRIME for value in row]
    return False


def _kernel(
    rows: Callable[[], Iterable[list[int]]], size: int, check: Callable[[], None],
    *, required_rows: int | None = None,
) -> list[int] | None:
    """Find a unique candidate up to scale; the caller checks remaining rows."""
    # A full-rank minor mod p proves full rank over Q. Lower modular rank
    # cannot rule out an exact model (the prime might divide a minor).
    if _full_rank_mod_prime(islice(rows(), required_rows), size, check):
        return None
    basis: dict[int, list[int]] = {}
    for row in rows():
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
) -> tuple[list[list[int]], int] | None:
    constant = None
    if ratio:
        shapes = [(p + 1, q + 1) for p in range(MAX_RATIO_DEGREE + 1) for q in range(MAX_RATIO_DEGREE + 1)]
    else:
        # The ratio family covers order one.
        candidate = constant_recurrence(train, check)
        if candidate and len(candidate) > 2 and all(abs(c).bit_length() <= MAX_COEFFICIENT_BITS for c in candidate):
            constant = candidate
        shapes = [
            (d + 1,) * (order + 1)
            for order in range(2, MAX_HOLONOMIC_ORDER + 1)
            for d in range(1, MAX_COEFFICIENT_DEGREE + 1)
        ]
        if constant:
            shapes.append((1,) * len(constant))
    best = None
    for shape in sorted(shapes, key=lambda s: (sum(s), len(s), max(s), s)):
        check()
        if constant and max(shape) == 1:
            return [[c] for c in constant], 0
        order = len(shape) - 1
        size = sum(shape)
        row_count = len(train) - order
        if row_count < size - 1:
            continue
        # An eventual recurrence must retain at least one training check
        # beyond the rows needed to determine its coefficients. Work from
        # the end so one kernel handles all permitted initial skips.
        max_skip = max(0, min(MAX_INITIAL_EXCEPTIONS, row_count - size))
        if best is not None:
            max_skip = min(max_skip, best[1] - 1)

        def rows():
            for i in range(row_count - 1, -1, -1):
                powers = [(origin + i) ** degree for degree in range(max(shape))]
                yield [
                    train[i + shift] * power
                    for shift, width in enumerate(shape)
                    for power in powers[:width]
                ]

        candidate = _kernel(rows, size, check, required_rows=row_count - max_skip)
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
        for i in range(row_count - 1, -1, -1):
            check()
            if sum(_polynomial_value(poly, origin + i) * train[i + shift]
                   for shift, poly in enumerate(polynomials)):
                if i < max_skip:
                    best = polynomials, i + 1
                break
        else:
            return polynomials, 0
    return best


def _signed_sum(terms: Iterable[tuple[bool, str]]) -> str:
    pieces: list[str] = []
    for negative, text in terms:
        prefix = (" - " if negative else " + ") if pieces else ("-" if negative else "")
        pieces.append(prefix + text)
    return "".join(pieces) or "0"


def _polynomial_text(coefficients: list[int], variable: str) -> str:
    terms = []
    for power, coefficient in reversed(list(enumerate(coefficients))):
        if not coefficient:
            continue
        magnitude = abs(coefficient)
        basis = "" if power == 0 else variable if power == 1 else f"{variable}^{power}"
        factor = str(magnitude) if not basis else basis if magnitude == 1 else f"{magnitude}*{basis}"
        terms.append((coefficient < 0, factor))
    return _signed_sum(terms)


def _multiple(coefficients: list[int], shift: int) -> str:
    argument = f"n + {shift}" if shift else "n"
    term = f"a({argument})"
    if coefficients in ([0], [1], [-1]):
        return {0: "0", 1: term, -1: f"-{term}"}[coefficients[0]]
    polynomial = _polynomial_text(coefficients, "n")
    if len(coefficients) > 1 or polynomial.startswith("-"):
        polynomial = f"({polynomial})"
    return f"{polynomial}*{term}"


def _recurrence_model(
    coefficients: list[list[int]], skip: int, train: list[int], origin: int, ratio: bool, check: Callable[[], None],
) -> tuple[dict, Callable]:
    order = len(coefficients) - 1
    seed_end = skip + order
    if len(coefficients[-1]) > 1:
        for i in range(skip, len(train) - order):
            check()
            if not _polynomial_value(coefficients[-1], origin + i):
                seed_end = i + order + 1
    model = {"order": order, "seeds": train[skip:seed_end], "start_index": origin + skip}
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


def _algebraic_model(train: list[int], origin: int, check: Callable[[], None]) -> tuple[dict, Callable] | None:
    """Fit a regular branch of sum(P_k(x)*A(x)^k) = 0, with A(0) = train[0]."""
    shapes = sorted(
        ((power + 1, degree + 1) for power in range(2, MAX_OGF_POWER + 1)
         for degree in range(1, MAX_OGF_DEGREE + 1)),
        key=lambda s: (s[0] * s[1], s),
    )
    if len(train) < shapes[0][0] * shapes[0][1] - 1:
        return None
    powers: list[list[int]] = [[1], *([] for _ in range(MAX_OGF_POWER))]

    def append(value: int) -> None:
        powers[1].append(value)
        for power in range(2, len(powers)):
            powers[power].append(sum(a * b for a, b in zip(powers[1], reversed(powers[power - 1]))))

    def coefficient(power: int, index: int) -> int:
        return powers[power][index] if 0 <= index < len(powers[power]) else 0

    for height, width in shapes:
        size = height * width
        if len(train) < size - 1:
            continue

        def rows():
            for i, value in enumerate(train):
                if len(powers[1]) == i:
                    check()
                    append(value)
                yield [coefficient(k, i - d) for k in range(height) for d in range(width)]

        candidate = _kernel(rows, size, check)
        if candidate is None or any(abs(c).bit_length() > MAX_COEFFICIENT_BITS for c in candidate):
            continue
        if not any(candidate[-width:]):
            continue
        for row in rows():
            check()
            if sum(x * y for x, y in zip(candidate, row)):
                break
        else:
            # For n > 0 the coefficient at x^n depends linearly on a_n; its
            # multiplier is the implicit derivative at x=0 and A=A(0).
            lead = sum(k * candidate[k * width] * train[0] ** (k - 1) for k in range(1, height))
            if lead:
                break
    else:
        return None

    polynomials = [candidate[k:k + width] for k in range(0, size, width)]
    terms = []
    for power, poly in reversed(list(enumerate(polynomials))):
        if not any(poly):
            continue
        negative = next(c for c in reversed(poly) if c) < 0
        absolute = [-c for c in poly] if negative else poly
        text = _polynomial_text(absolute, "x")
        if power:
            term = "A(x)" if power == 1 else f"A(x)^{power}"
            if text != "1":
                term = f"({text})*{term}"
        else:
            term = text
        terms.append((negative, term))

    def predict(values: list[int]) -> int | None:
        n = len(values)
        for i in range(len(powers[1]), n):
            append(values[i])
        append(0)
        residual = sum(c * coefficient(k, n - d)
                       for k, poly in enumerate(polynomials) for d, c in enumerate(poly))
        for series in powers[1:]:
            series.pop()
        value, remainder = divmod(-residual, lead)
        return None if remainder else value

    return {
        "family": "algebraic_ogf", "coefficients": polynomials, "seeds": train[:1],
        "formula": f"{_signed_sum(terms)} = 0", "start_index": origin,
    }, predict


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
    families: Collection[str] = ("rational_ratio", "polynomial_recurrence", "quasipolynomial", "algebraic_ogf"),
) -> list[dict]:
    """Fit at most one model per family on the first two thirds of the query.

    Choose the training fit with the fewest skipped terms, breaking ties by
    coefficient count (or by smallest period). Validate this choice on every
    untouched term; do not try alternative models based on holdout failures.
    Only exact, integer-valued predictions are reported. Recurrence coefficient
    lists are in increasing powers of the actual index n; seeds include any
    training prefix needed to cross a singular index. For algebraic OGFs,
    A(x) is the series starting at index_origin and coefficients are in powers
    of x. Extrapolation stops at a singular index, noninteger output or the
    8192-bit limit.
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

        for family in ("rational_ratio", "polynomial_recurrence", "quasipolynomial", "algebraic_ogf"):
            if family not in families:
                continue
            if family == "quasipolynomial":
                fitted = _quasipolynomial_model(train, index_origin, len(holdout), should_stop)
            elif family == "algebraic_ogf":
                fitted = _algebraic_model(train, index_origin, check)
            else:
                ratio = family == "rational_ratio"
                recurrence = _find_recurrence(train, index_origin, ratio, check)
                fitted = None if recurrence is None else _recurrence_model(
                    *recurrence, train, index_origin, ratio, check,
                )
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
