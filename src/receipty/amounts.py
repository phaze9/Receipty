from __future__ import annotations

import math
import re
from typing import Iterable

#: Default value of the ``show_amount`` workspace setting: the overview shows
#: receipt amounts and totals them unless configured otherwise.
DEFAULT_SHOW_AMOUNT = True

#: Grouped numbers with thousands separators, e.g. ``1,000`` or ``-1,234,567.89``.
_GROUPED_NUMBER_RE = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def normalize_amount(value: object) -> int | float:
    """Validate an amount and return it as a number: int when whole, else float.

    Accepts numbers and numeric strings (thousands separators like ``1,000``
    are allowed); everything else raises ``ValueError``.
    """
    if isinstance(value, bool):
        raise ValueError("amount must be a number")
    if isinstance(value, str):
        text = value.strip()
        if _GROUPED_NUMBER_RE.fullmatch(text):
            text = text.replace(",", "")
        try:
            value = float(text)
        except ValueError:
            raise ValueError("amount must be a number") from None
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("amount must be a finite number")
        if value.is_integer():
            return int(value)
        return value
    if isinstance(value, int):
        return value
    raise ValueError("amount must be a number")


def normalize_currency(value: object) -> str:
    """Validate a currency and return it trimmed and uppercased.

    Any string is accepted (codes like ``THB`` as well as symbols); empty or
    whitespace-only strings return an empty string so callers can drop the
    field, and non-strings raise ``ValueError``.
    """
    if not isinstance(value, str):
        raise ValueError("currency must be a string")
    return value.strip().upper()


def parse_amount(value: object) -> int | float | None:
    """Leniently read an amount from stored fields; None when it is not a number."""
    try:
        return normalize_amount(value)
    except ValueError:
        return None


def format_amount(value: object, currency: object = None) -> str:
    """Format an amount for display, appending *currency* when given.

    Returns an empty string for values that are not numbers, so junk stored
    by legacy writers never crashes or clutters the UI.
    """
    number = parse_amount(value)
    if number is None:
        return ""
    if isinstance(number, int):
        text = f"{number:,}"
    else:
        text = f"{number:,.2f}".rstrip("0").rstrip(".")
    if isinstance(currency, str) and currency.strip():
        text = f"{text} {currency.strip()}"
    return text


def format_money(amount: object, currency: object = None) -> str:
    """Format a receipt's money fields for display: amount, currency, or both.

    Falls back to the bare currency when the amount is missing or junk, so
    currency-only receipts are not blank in the UI. Returns an empty string
    when neither field carries a usable value.
    """
    text = format_amount(amount, currency)
    if text:
        return text
    if isinstance(currency, str) and currency.strip():
        return currency.strip()
    return ""


def resolve_show_amount(value: object) -> bool:
    """Return *value* when it is a bool, otherwise the default."""
    return value if isinstance(value, bool) else DEFAULT_SHOW_AMOUNT


def amount_summary(receipts: Iterable) -> str | None:
    """Sum the amounts of *receipts*, grouped by currency.

    Returns a display string like ``532 THB · 10 EUR (4 receipts)`` counting
    only receipts with a usable amount, or None when there is nothing to sum.
    """
    totals: dict[str, float] = {}
    count = 0
    for receipt in receipts:
        amount = parse_amount(receipt.fields.get("amount"))
        if amount is None:
            continue
        currency = receipt.fields.get("currency")
        key = currency.strip() if isinstance(currency, str) and currency.strip() else ""
        totals[key] = totals.get(key, 0) + amount
        count += 1
    if not count:
        return None
    parts = [format_amount(total, currency or None) for currency, total in totals.items()]
    return " · ".join(parts) + f" ({count} receipt{'' if count == 1 else 's'})"