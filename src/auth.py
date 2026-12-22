"""Login through Wild Apricot single sign-on, limited to authorised groups."""

from __future__ import annotations

import hmac
import logging
import secrets
import urllib.error

from flask import abort, flash, redirect, request, session, url_for
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)

from main import app, loaded_plugins, settings

logger = logging.getLogger(__name__)

login_manager = LoginManager()
login_manager.init_app(app)

OAUTH_STATE_KEY = "wa_oauth_state"


def _wa_plugin():
    return loaded_plugins["WildApricot"]


class User(UserMixin):
    def __init__(self, email: str) -> None:
        self.email = email
        self.first_name = ""
        self.last_name = ""
        self.groups: list[str] = []
        self.id = 0


@login_manager.user_loader
def load_user(user_id: str) -> User:
    return User(user_id)


@login_manager.unauthorized_handler
def unauthorized_callback():
    return redirect(url_for("login"))


def _redirect_uri() -> str:
    return settings.get("plugin-WildApricot", "redirect_uri")


@app.route("/login", methods=["GET"])
def login():
    """Send the user to Wild Apricot to sign in."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    state = secrets.token_urlsafe(32)
    session[OAUTH_STATE_KEY] = state
    return redirect(_wa_plugin().get_oauth_url(_redirect_uri(), state))


@app.route("/oauth_redirect", methods=["GET"])
def oauth():
    """Wild Apricot redirects here with an authorization code."""
    expected = session.pop(OAUTH_STATE_KEY, None)
    state = request.args.get("state", "")
    if not expected or not hmac.compare_digest(expected, state):
        abort(400)
    code = request.args.get("code")
    if not code:
        abort(400)
    try:
        email = _wa_plugin().authenticate_with_code(code, _redirect_uri())
        user = validate_wa_user(email)
    except (urllib.error.URLError, ValueError, LookupError):
        logger.exception("Wild Apricot sign-in failed")
        user = None
    if user:
        login_user(user)
        flash("Login successful!", "success")
    else:
        flash("Login failed!", "danger")
    return redirect(url_for("home"))


@app.route("/logout", methods=["GET"])
@login_required
def logout():
    """Log out the current user."""
    logout_user()
    return redirect(url_for("home"))


def user_in_groups(user_groups: list[str], authorized: str) -> bool:
    """True if any of ``user_groups`` is in the comma-separated ``authorized`` list."""
    allowed = {group.strip() for group in authorized.split(",") if group.strip()}
    return any(group in allowed for group in user_groups)


def validate_wa_user(username: str) -> User | None:
    """Load the Wild Apricot contact and check its group membership."""
    plugin = _wa_plugin()
    user = plugin.load_user(username)
    if user and user_in_groups(user.groups, plugin.get_setting("Authorized Groups")):
        return user
    return None
