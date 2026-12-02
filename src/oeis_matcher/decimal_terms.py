"""Exact decimal term conversion without changing Python's process-wide limit."""

import re
from decimal import Decimal


def parse_decimal(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        if not re.fullmatch(r"[+-]?\d+", text):
            raise
        return int(Decimal(text))


def format_decimal(value: int) -> str:
    try:
        return str(value)
    except ValueError:
        return str(Decimal(value))
