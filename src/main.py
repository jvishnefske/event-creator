"""Flask application for MakeICT's event creator.

Run with gunicorn (``gunicorn main:app``) from this directory. Settings come
from ``config`` (settings file, state file and ``EVENT_CREATOR__*``
environment variables); nothing here enables debug mode.
"""

from __future__ import annotations

import importlib
import logging
import os

from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

import plugins
from config import check_bool, settings

logging.basicConfig(
    level=os.environ.get("EVENT_CREATOR_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

loaded_plugins = plugins.load_all_from_path()

app = Flask(__name__)
app.config["SECRET_KEY"] = settings.get("General", "SECRET_KEY")
if not app.config["SECRET_KEY"]:
    raise RuntimeError(
        "No secret key configured: set [General] SECRET_KEY in the settings file "
        "or EVENT_CREATOR__GENERAL__SECRET_KEY"
    )
app.config["SQLALCHEMY_DATABASE_URI"] = settings.get("Database", "URL") or "sqlite:///site.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = check_bool(settings.get("General", "Secure cookies", "true"))
app.config["REMEMBER_COOKIE_SECURE"] = app.config["SESSION_COOKIE_SECURE"]

db = SQLAlchemy(app)
migrate = Migrate(app, db, compare_type=True)
csrf = CSRFProtect(app)

# The view modules register their routes on ``app`` when imported.
for _view_module in ("routes", "auth"):
    importlib.import_module(_view_module)
