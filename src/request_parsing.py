"""Parsing of query-string values sent by the calendar page."""

from __future__ import annotations

import datetime

MAX_DATE_LENGTH = 64


def parse_range_date(text: str) -> datetime.date:
    """Parse a FullCalendar ``start``/``end`` value (ISO 8601 date or datetime).

    Raises :class:`ValueError` for anything else, including empty input.
    """
    value = (text or "").strip()
    if not value or len(value) > MAX_DATE_LENGTH:
        raise ValueError("expected an ISO 8601 date")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return datetime.datetime.fromisoformat(value).date()
