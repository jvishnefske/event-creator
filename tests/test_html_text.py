"""Plain-text to HTML conversion used for every platform's description."""

import unittest
import urllib.parse
from html.parser import HTMLParser

import html_text


class TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, list[tuple[str, str | None]]]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))
        if tag == "br":
            self.text.append("\n")

    def handle_data(self, data):
        self.text.append(data)


def parse(markup: str) -> TagCollector:
    collector = TagCollector()
    collector.feed(markup)
    collector.close()
    return collector


class AngleBracketRegressionTest(unittest.TestCase):
    """MakeICT/event-creator#80: angle brackets broke posting to Wild Apricot."""

    CASES = (
        "Ages <12 welcome & >8 too",
        "Bring <your own> safety glasses",
        "x<y and y>z",
        "<3 robots",
        "<script>alert('x')</script>",
        '<a href="javascript:alert(1)">click</a>',
        "Price: <$5> & up",
    )

    def test_brackets_are_escaped_and_text_survives(self) -> None:
        for text in self.CASES:
            with self.subTest(text=text):
                markup = html_text.text_to_html(text)
                self.assertNotIn("<", markup.replace("<br>", ""))
                self.assertNotIn(">", markup.replace("<br>", ""))
                self.assertEqual("".join(parse(markup).text), text)

    def test_multiline_description(self) -> None:
        markup = html_text.text_to_html("line <1>\r\nline 2\rline 3\nend")
        self.assertEqual(markup, "line &lt;1&gt;<br>line 2<br>line 3<br>end")

    def test_none_and_empty(self) -> None:
        self.assertEqual(html_text.text_to_html(None), "")
        self.assertEqual(html_text.text_to_html(""), "")


class LinkifyTest(unittest.TestCase):
    def test_bare_urls_become_links(self) -> None:
        markup = html_text.text_to_html("Sign up at https://makeict.org/x?a=1&b=2.")
        self.assertEqual(
            markup,
            'Sign up at <a href="https://makeict.org/x?a=1&amp;b=2">'
            "https://makeict.org/x?a=1&amp;b=2</a>.",
        )

    def test_balanced_parentheses_stay_in_url(self) -> None:
        markup = html_text.text_to_html("(see https://en.wikipedia.org/wiki/Foo_(bar))")
        tags = parse(markup).tags
        self.assertEqual(tags, [("a", [("href", "https://en.wikipedia.org/wiki/Foo_(bar)")])])

    def test_url_cannot_break_out_of_attribute(self) -> None:
        markup = html_text.text_to_html('https://a.example"onmouseover="x <b>')
        tags = parse(markup).tags
        self.assertEqual(tags, [("a", [("href", "https://a.example")])])

    def test_only_http_links(self) -> None:
        other_scheme = urllib.parse.urlunsplit(("ftp", "x.example", "/a", "", ""))
        for text in ("javascript:alert(1)", other_scheme, "https://", "https://[::1"):
            with self.subTest(text=text):
                self.assertEqual(parse(html_text.text_to_html(text)).tags, [])


class HelpersTest(unittest.TestCase):
    def test_esc(self) -> None:
        self.assertEqual(html_text.esc("<a href='x'>&"), "&lt;a href=&#x27;x&#x27;&gt;&amp;")
        self.assertEqual(html_text.esc(None), "")
        self.assertEqual(html_text.esc(5), "5")

    def test_safe_url(self) -> None:
        self.assertEqual(html_text.safe_url(" https://x.example/a "), "https://x.example/a")
        for bad in (None, "", "x.example", "javascript:x", "https://x.example/a b", "https://"):
            with self.subTest(bad=bad):
                self.assertIsNone(html_text.safe_url(bad))

    def test_link(self) -> None:
        self.assertEqual(
            html_text.link("https://x.example/?a=1&b=2", "go"),
            '<a href="https://x.example/?a=1&amp;b=2">go</a>',
        )
        self.assertEqual(html_text.link("https://x.example/<b>", "go"), "go")
        self.assertEqual(html_text.link("not a url <b>"), "not a url &lt;b&gt;")


if __name__ == "__main__":
    unittest.main()
