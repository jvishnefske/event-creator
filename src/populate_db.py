"""Create/upgrade the database schema and seed reference data.

Run from this directory: ``python populate_db.py`` (the container image runs
it before starting gunicorn). Safe to run repeatedly.
"""

from __future__ import annotations

import json
import logging

from flask_migrate import upgrade

import plugins
from config import settings
from main import app, db, loaded_plugins
from models import Authorization, EventTemplate, Platform, Resource
from plugins.WildApricot.wildapricot_api import WaApiClient

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE_ID = 1


def populate_auths() -> None:
    for name, group_id in WaApiClient.AUTHORIZATION_GROUPS.items():
        if not Authorization.query.filter_by(name=name).first():
            logger.info("Adding new authorization: %s", name)
            db.session.add(Authorization(name=name, wa_group_id=group_id))
    db.session.commit()


def populate_platforms() -> None:
    for name, plugin in loaded_plugins.items():
        if (
            isinstance(plugin, plugins.EventPlugin)
            and not Platform.query.filter_by(name=name).first()
        ):
            logger.info("Adding new platform: %s", name)
            db.session.add(Platform(name=name))
    db.session.commit()


def populate_resources() -> None:
    resources = json.loads(settings.get("plugin-GoogleCalendar", "Resources") or "[]")
    for res in resources:
        existing = Resource.query.filter_by(email=res["resourceEmail"]).first()
        if existing is None:
            logger.info("Adding new resource: %s", res["resourceName"])
            existing = Resource(email=res["resourceEmail"])
        else:
            logger.info("Updating resource: %s", res["resourceName"])
        existing.name = res["resourceName"]
        existing.capacity = res.get("capacity")
        db.session.add(existing)
    db.session.commit()


def create_default_template() -> None:
    if db.session.get(EventTemplate, DEFAULT_TEMPLATE_ID) is None:
        default = EventTemplate(
            id=DEFAULT_TEMPLATE_ID,
            title="Default Template",
            description=(
                "This automatically generated default template can be edited and saved "
                "to fit your needs."
            ),
        )
        db.session.add(default)
        db.session.commit()


def main() -> None:
    with app.app_context():
        upgrade()
        populate_auths()
        populate_platforms()
        populate_resources()
        create_default_template()


if __name__ == "__main__":
    main()
