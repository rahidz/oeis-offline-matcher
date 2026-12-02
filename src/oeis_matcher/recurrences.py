"""Exact constant-coefficient recurrence guessing."""

from collections.abc import Callable, Sequence
from math import gcd


def constant_recurrence(terms: Sequence[int], check: Callable[[], None]) -> list[int] | None:
    """Find a shortest recurrence with order <= len(terms)//2 by Berlekamp–Massey.

    Return primitive integer coefficients in order of increasing shift. The
    nominal order includes any initial transient (zero coefficients at the
    beginning of the result), so the recurrence holds from n = 0.
    """
    current = backup = [1]
    order = 0
    prior_discrepancy = 1
    shift = 1
    for n, term in enumerate(terms):
        check()
        discrepancy = current[0] * term + sum(current[k] * terms[n - k] for k in range(1, len(current)))
        if not discrepancy:
            shift += 1
            continue

        previous = current
        # Rational BM updates the normalized connection polynomial by -d/b
        # times the shifted backup. Keep both polynomials scaled to integers:
        # their constant coefficients cancel in the cross-multiplication.
        current = [prior_discrepancy * c for c in current]
        current.extend([0] * (len(backup) + shift - len(current)))
        for k, c in enumerate(backup, shift):
            current[k] -= discrepancy * c
        divisor = gcd(*current)
        if current[0] < 0:
            divisor = -divisor
        current = [c // divisor for c in current]

        if 2 * order <= n:
            order = n + 1 - order
            if 2 * order > len(terms):
                return None
            backup, prior_discrepancy, shift = previous, discrepancy, 1
        else:
            shift += 1
    return current[::-1] if order else None
