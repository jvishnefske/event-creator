"""Push local events to the enabled platforms (create, update, delete)."""

import logging

from main import db, loaded_plugins
from models import Event, ExternalEvent, Platform

logger = logging.getLogger(__name__)


class EventSyncError(Exception):
    pass


class MissingExternalEventError(EventSyncError):
    """An external event linked to a local event cannot be found.

    Attributes:
        platform -- the platform of the external event
        message -- explanation of the error
    """

    def __init__(self, platform, message):
        super().__init__(message)
        self.platform = platform
        self.message = message


def _plugin_priority(platform):
    return list(loaded_plugins).index(platform.name)


def _remove_dropped_platforms(event, synced_platform_ids):
    wanted = {p.id for p in event.platforms}
    for platform_id in synced_platform_ids:
        if platform_id in wanted:
            continue
        platform = db.session.get(Platform, platform_id)
        logger.info("Removing %s from %s", platform.name, event.title)
        ext_event = ExternalEvent.query.filter_by(
            platform_id=platform_id, event_id=event.id
        ).first()
        loaded_plugins[platform.name].delete_event(event)
        event.external_events.remove(ext_event)
        event.update()


def _update_existing(event, platform):
    result = loaded_plugins[platform.name].update_event(event)
    if result is False:
        raise MissingExternalEventError(
            platform.name, f"Linked event could not be found on {platform.name}"
        )
    ext_event = ExternalEvent.query.filter_by(platform_id=platform.id, event_id=event.id).first()
    ext_event.ext_event_id = result[0]
    ext_event.ext_event_url = result[1]
    ext_event.update_sync_date()


def _create_new(event, platform):
    result = loaded_plugins[platform.name].create_event(event)
    has_registration = result[2] if len(result) > 2 else False
    ext_event = event.add_external_event(platform.name, result[0], result[1], has_registration)
    ext_event.update_sync_date()
    # The first external event becomes the primary one.
    if len(event.external_events) == 1:
        primary = event.external_events[0]
        primary.primary_event = True
        db.session.add(primary)
        db.session.commit()


def sync_event(event):
    if event.fully_synced():
        return
    synced_platform_ids = [ext.platform_id for ext in event.external_events]
    _remove_dropped_platforms(event, synced_platform_ids)

    event.platforms.sort(key=_plugin_priority)
    for platform in event.platforms:
        if platform.id in synced_platform_ids:
            _update_existing(event, platform)
        else:
            _create_new(event, platform)
            synced_platform_ids.append(platform.id)


def sync_events(events):
    for event in events:
        sync_event(event)


def delete_event_everywhere(event):
    event = db.session.get(Event, event.id)
    event.platforms = []
    event.update()
    sync_event(event)
    db.session.delete(event)
    db.session.commit()
