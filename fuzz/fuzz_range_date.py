"""Fuzz request_parsing.parse_range_date: ?start= / ?end= from the calendar page."""

import datetime
import sys
from pathlib import Path

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

with atheris.instrument_imports():
    import request_parsing


def test_one_input(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")
    try:
        parsed = request_parsing.parse_range_date(text)
    except ValueError:
        return
    # Oracle: a date comes back, and its ISO form parses to the same date.
    if not isinstance(parsed, datetime.date):
        raise AssertionError(f"not a date: {parsed!r}")
    if request_parsing.parse_range_date(parsed.isoformat()) != parsed:
        raise AssertionError(f"round trip failed for {text!r}")


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
