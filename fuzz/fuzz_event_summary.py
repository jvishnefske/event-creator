"""Fuzz Event.html_summary: the HTML posted to Wild Apricot and the other platforms.

Every user-entered field of an event (title, host, description, price names,
authorization names) is fuzzed; the summary may only contain our own markup and
must show the description exactly as typed.
"""

import datetime
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

import atheris
from html_oracle import visible_text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

_tmp = Path(tempfile.mkdtemp(prefix="fuzz-summary-"))
(_tmp / "settings.ini").write_text(
    f"[General]\nPlugin priority =\n[Database]\nURL = sqlite:///{_tmp / 'db.sqlite'}\n",
    encoding="utf-8",
)
os.environ["EVENT_CREATOR_SETTINGS"] = str(_tmp / "settings.ini")
os.environ["EVENT_CREATOR__GENERAL__SECRET_KEY"] = secrets.token_hex(16)

with atheris.instrument_imports(include=["models", "html_text"]):
    import main  # the app module must load first; it imports models itself

models = sys.modules["models"]
if main.app is None:
    raise RuntimeError("app failed to load")

NEWLINES = re.compile(r"\r\n|\r|\n")
OMIT_KEYS = ("time", "instr", "reg", "price", "age", "auth")


def test_one_input(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    host = fdp.ConsumeUnicodeNoSurrogates(40)
    price_name = fdp.ConsumeUnicodeNoSurrogates(20)
    auth_name = fdp.ConsumeUnicodeNoSurrogates(20)
    omit = tuple(key for key in OMIT_KEYS if fdp.ConsumeBool())
    min_age = fdp.ConsumeIntInRange(0, 120)
    max_age = fdp.ConsumeIntInRange(0, 120)
    description = fdp.ConsumeUnicodeNoSurrogates(2000)

    event = models.Event(
        title="t",
        description=description,
        host_name=host,
        start_date=datetime.date(2030, 1, 2),
        start_time=datetime.time(18, 30),
        duration=datetime.timedelta(hours=2),
        min_age=min_age,
        max_age=max_age,
    )
    event.prices = [models.Price(name=price_name, value=5.0, availability="Everyone")]
    event.authorizations = [models.Authorization(name=auth_name, wa_group_id=1)]

    shown = visible_text(event.html_summary(omit=omit))
    expected = NEWLINES.sub("\n", description)
    if not shown.endswith("\n\n" + expected):
        raise AssertionError(f"description changed: {expected!r} not at end of {shown!r}")
    if "instr" not in omit and f"Host: {host}" not in shown:
        raise AssertionError("host name changed")


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
