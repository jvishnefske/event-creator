"""Fuzz html_text.text_to_html: event descriptions typed by users (#80)."""

import re
import sys
from pathlib import Path

import atheris
from html_oracle import visible_text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

with atheris.instrument_imports():
    import html_text

NEWLINES = re.compile(r"\r\n|\r|\n")


def test_one_input(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")
    markup = html_text.text_to_html(text)
    # Oracle 1: only <br> and <a href="http(s)://..."> markup is produced.
    # Oracle 2: the visible text is exactly what the user typed.
    shown = visible_text(markup)
    expected = NEWLINES.sub("\n", text)
    if shown != expected:
        raise AssertionError(f"text changed: {expected!r} -> {shown!r}")


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
