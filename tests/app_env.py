"""Configure a throw-away environment, then import the Flask app.

Import this module before anything from ``src``: settings are read when the
``config`` module is first imported.
"""

from __future__ import annotations

import importlib
import io
import json
import os
import secrets
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from flask_migrate import upgrade

TMP = Path(tempfile.mkdtemp(prefix="event-creator-tests-"))
SETTINGS = TMP / "settings.ini"
STATE = TMP / "state" / "state.ini"
UPLOADS = TMP / "uploads"

SETTINGS.write_text(
    "\n".join(
        [
            "[General]",
            "Plugin priority = WildApricot,Discourse,GoogleApps,GoogleCalendar,Meetup",
            "timezone = America/Chicago",
            "Secure cookies = false",
            "[Database]",
            f"URL = sqlite:///{TMP / 'site.db'}",
            "[plugin-WildApricot]",
            "redirect_uri = https://events.example.org/oauth_redirect",
            "Authorized Groups = Event Hosts, Board",
            "Level IDs for members = 11, 12",
            "[plugin-Discourse]",
            "Website = https://talk.example.org/",
            "",
        ]
    ),
    encoding="utf-8",
)
os.environ["EVENT_CREATOR_SETTINGS"] = str(SETTINGS)
os.environ["EVENT_CREATOR_STATE"] = str(STATE)
os.environ["EVENT_CREATOR_UPLOAD_DIR"] = str(UPLOADS)
os.environ["EVENT_CREATOR_GOOGLE_CREDENTIALS_DIR"] = str(TMP / "google")
os.environ["EVENT_CREATOR__GENERAL__SECRET_KEY"] = secrets.token_hex(16)
os.environ["EVENT_CREATOR__PLUGIN_WILDAPRICOT__API_KEY"] = secrets.token_hex(8)
os.environ["EVENT_CREATOR__PLUGIN_WILDAPRICOT__CLIENT_ID"] = "client-id"
os.environ["EVENT_CREATOR__PLUGIN_WILDAPRICOT__CLIENT_SECRET"] = secrets.token_hex(8)

main = importlib.import_module("main")
populate_db = importlib.import_module("populate_db")
models = importlib.import_module("models")

with main.app.app_context():
    upgrade(directory=str(Path(main.app.root_path) / "migrations"))
    populate_db.populate_auths()
    populate_db.populate_platforms()
    populate_db.create_default_template()


class FakeResponse(io.BytesIO):
    """Context-manager response with read()."""


class HttpStatus:
    """Queue one of these in a FakeOpener to make the request fail with that status."""

    def __init__(self, code: int) -> None:
        self.code = code


class FakeOpener:
    """Stands in for the Wild Apricot client's HTTPS opener; records requests."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.requests: list[tuple[str, str, Any]] = []

    def open(self, request: urllib.request.Request, timeout: float | None = None) -> FakeResponse:
        body: Any = request.data
        if body and request.get_header("Content-type") == "application/json":
            body = json.loads(body)
        self.requests.append((request.get_method(), request.full_url, body))
        item = self.responses.pop(0)
        if isinstance(item, HttpStatus):
            raise urllib.error.HTTPError(request.full_url, item.code, "error", None, None)
        return FakeResponse(json.dumps(item).encode())


def token_response() -> dict[str, Any]:
    return {"access_token": secrets.token_hex(8), "expires_in": 1800}
