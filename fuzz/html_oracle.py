"""Shared oracle: HTML we produce may only contain the markup we intend."""

import re
from html.parser import HTMLParser

ALLOWED_TAGS = {"a", "b", "br", "h1"}
WEB_LINK = re.compile(r"https?://", re.IGNORECASE)


class Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS:
            raise AssertionError(f"unexpected tag <{tag}>")
        if tag == "a":
            names = [name for name, _ in attrs]
            if names != ["href"]:
                raise AssertionError(f"unexpected <a> attributes {names}")
            href = attrs[0][1] or ""
            if not WEB_LINK.match(href):
                raise AssertionError(f"unsafe href {href!r}")
        elif attrs:
            raise AssertionError(f"unexpected attributes on <{tag}>")
        if tag == "br":
            self.text.append("\n")

    def handle_startendtag(self, tag, attrs):
        raise AssertionError(f"unexpected self-closing <{tag}/>")

    def handle_data(self, data):
        self.text.append(data)

    def handle_comment(self, data):
        raise AssertionError("comment in output")

    def handle_decl(self, decl):
        raise AssertionError("declaration in output")

    def handle_pi(self, data):
        raise AssertionError("processing instruction in output")

    def unknown_decl(self, data):
        raise AssertionError("unknown declaration in output")


def visible_text(markup: str) -> str:
    """Check ``markup`` against the allow-list and return its text."""
    checker = Checker()
    checker.feed(markup)
    checker.close()
    return "".join(checker.text)
