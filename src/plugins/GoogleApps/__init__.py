"""Google API credentials shared by the Google plugins.

Credentials live in ``EVENT_CREATOR_GOOGLE_CREDENTIALS_DIR`` (default: the
``credentials`` folder next to this file): ``credentials.json`` is the OAuth
client downloaded from the Google Cloud console, ``token.json`` the user's
authorized token, written after the first consent and refreshed as needed.
"""

import logging
import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from plugins import Plugin

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/admin.directory.resource.calendar",
]
CREDENTIALS_DIR_ENV = "EVENT_CREATOR_GOOGLE_CREDENTIALS_DIR"

instance = None


def credentials_dir() -> Path:
    configured = os.environ.get(CREDENTIALS_DIR_ENV)
    return Path(configured) if configured else Path(__file__).resolve().parent / "credentials"


def client_secrets_file() -> Path:
    return credentials_dir() / "credentials.json"


def token_file() -> Path:
    return credentials_dir() / "token.json"


def _write_token(credentials) -> None:
    path = token_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(credentials.to_json())


class GoogleAppsPlugin(Plugin):
    def __init__(self, name="GoogleApps"):
        global instance

        super().__init__(name)
        self.options = [
            {"name": "Client ID", "type": "text"},
            {"name": "Client secret", "type": "password"},
        ]

        if name == "GoogleApps" and instance is None:
            instance = self

    def reauthorize(self):
        if token_file().exists():
            logger.debug("Deleting stored Google token")
            token_file().unlink()
        self._get_credentials()

    def _get_credentials(self, callback=None):
        credentials = None
        if token_file().exists():
            credentials = Credentials.from_authorized_user_file(str(token_file()), SCOPES)
        if credentials and credentials.valid:
            if callback is not None:
                callback(credentials)
            return credentials
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            # First run: interactive consent in a browser on this machine.
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets_file()), SCOPES)
            credentials = flow.run_local_server(port=0)
        _write_token(credentials)
        return credentials

    def prepare(self, callback=None):
        instance._get_credentials(callback)


def load():
    global instance
    if instance is None:
        instance = GoogleAppsPlugin()
    return instance


def get_credentials(callback=None):
    return instance._get_credentials(callback)
