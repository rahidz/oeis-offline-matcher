"""A checkpoint points to the next unevaluated item, not the last item attempted."""

from fractions import Fraction
from itertools import islice


def _encode_key(value):
    if isinstance(value, tuple):
        return [_encode_key(part) for part in value]
    if isinstance(value, Fraction):
        return {"fraction": [value.numerator, value.denominator]}
    if isinstance(value, int) and value.bit_length() > 2_048:
        return {"integer": hex(value)}
    return value


def _decode_key(value):
    if isinstance(value, list):
        return tuple(_decode_key(part) for part in value)
    if isinstance(value, dict):
        return Fraction(*value["fraction"]) if "fraction" in value else int(value["integer"], 16)
    return value


class SearchCursor:
    def __init__(self, row=None, save=None):
        row = row or {}
        self.resume = tuple(row.get("position") or ())
        self.position = self.resume
        self.checks = row.get("checks", 0)
        self.work = row.get("work", 0)
        self.matches = list(row.get("matches") or ())
        self.seen = {_decode_key(key) for key in row.get("seen") or ()}
        self.get_matches = lambda: self.matches
        self.paused = False
        self.check_limited = False
        self.save = save
        self.next_save = None

    def seek(self, values, prefix=()):
        depth = len(prefix)
        start = self.resume[depth] if self.resume[:depth] == prefix and depth < len(self.resume) else 0
        if start:
            values = values[start:] if isinstance(values, (list, tuple, range)) else islice(values, start, None)
        return enumerate(values, start)

    def step(self, position, deadline, time_fn, checks=0):
        # A parent can be re-entered to reconstruct the inputs of an inner loop.
        # If we run out of time there, don't replace the more precise position.
        if not (len(position) < len(self.resume) and self.resume[:len(position)] == position):
            self.position = position
        self.checks = checks
        if deadline is None and self.save is None:
            return False
        now = time_fn()
        if deadline is not None and now >= deadline:
            self.paused = True
            return True
        if self.save is not None:
            if self.next_save is None:
                self.next_save = now + 2
            elif now >= self.next_save:
                self.save(self.snapshot())
                self.next_save = time_fn() + 2
        return False

    def snapshot(self):
        return {
            "complete": False,
            "position": list(self.position),
            "checks": self.checks,
            "work": self.work,
            "matches": list(self.get_matches()),
            "seen": sorted(map(_encode_key, self.seen), key=repr),
        }
