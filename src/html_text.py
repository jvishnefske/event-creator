"""Turn user-entered plain text into the HTML sent to event platforms.

Event descriptions are typed into a plain textarea, so characters such as
``<`` and ``>`` are text, not markup. Before this module existed the text was
pasted into ``DescriptionHtml`` as-is, which broke posting to Wild Apricot
whenever a description contained angle brackets (MakeICT/event-creator#80)
and let any markup through to every platform and to the events page.

Everything here escapes its input; the only markup produced is ``<br>`` for
line breaks and ``<a href="...">`` for http(s) links.
"""

from __future__ import annotations

import html
import re
import urllib.parse

# A URL runs until whitespace, a quote or an angle bracket.
_URL = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
# Punctuation that usually ends a sentence rather than a URL.
_TRAILING = ".,;:!?)]}"
_NEWLINES = re.compile(r"\r\n|\r|\n")


def esc(value: object) -> str:
    """HTML-escape any value (quotes included) for text or attribute use."""
    return html.escape("" if value is None else str(value), quote=True)


def safe_url(url: object) -> str | None:
    """Return ``url`` if it is an absolute http(s) URL with a host, else None."""
    if url is None:
        return None
    text = str(url).strip()
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    if any(ch.isspace() or ch in "<>\"'" for ch in text):
        return None
    return text


def link(url: object, label: object = None) -> str:
    """An escaped ``<a>`` for an http(s) URL; other values become plain text."""
    target = safe_url(url)
    text = esc(url if label is None else label)
    if target is None:
        return text
    return f'<a href="{esc(target)}">{text}</a>'


def _split_trailing(url: str) -> tuple[str, str]:
    end = len(url)
    while end > 0 and url[end - 1] in _TRAILING:
        # Keep a closing bracket that matches one inside the URL.
        closer = url[end - 1]
        opener = {")": "(", "]": "[", "}": "{"}.get(closer)
        if opener and url[:end].count(opener) >= url[:end].count(closer):
            break
        end -= 1
    return url[:end], url[end:]


def linkify(text: str) -> str:
    """Escape ``text`` and turn bare http(s) URLs into links."""
    out: list[str] = []
    pos = 0
    for match in _URL.finditer(text):
        url, trailing = _split_trailing(match.group(0))
        out.extend(
            (
                esc(text[pos : match.start()]),
                link(url) if safe_url(url) else esc(url),
                esc(trailing),
            )
        )
        pos = match.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def text_to_html(text: object) -> str:
    """Convert plain text to safe HTML: escaped, linkified, newlines as <br>."""
    if text is None:
        return ""
    lines = _NEWLINES.split(str(text))
    return "<br>".join(linkify(line) for line in lines)
