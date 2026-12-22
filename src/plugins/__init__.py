"""Plugin loading and the base classes plugins derive from.

Plugins live in sub-packages of this package. Which ones load, and in what
order, comes from the ``Plugin priority`` setting of the ``[General]``
section (a comma-separated list such as ``WildApricot,GoogleCalendar``).
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path

from config import save, settings

logger = logging.getLogger(__name__)

PLUGIN_DIR = Path(__file__).resolve().parent

loaded: dict[str, Plugin] = {}


def enabled_plugin_names(priority: str) -> list[str]:
    """Plugin package names from a ``Plugin priority`` value, in order.

    Blank entries are skipped and duplicates dropped. Raises ValueError for a
    name that is not an existing plugin package.
    """
    names: list[str] = []
    for raw in priority.split(","):
        name = raw.strip()
        if not name or name in names:
            continue
        if not name.isidentifier() or not (PLUGIN_DIR / name / "__init__.py").is_file():
            raise ValueError(f"unknown plugin {name!r} in Plugin priority")
        names.append(name)
    return names


def load_all_from_path() -> dict[str, Plugin]:
    """Import and initialise every enabled plugin, in priority order."""
    loaded.clear()
    for name in enabled_plugin_names(settings.get("General", "Plugin priority")):
        logger.debug("Loading plugin %s", name)
        module = importlib.import_module(f"{__name__}.{name}")
        plugin = module.load()
        loaded[plugin.name] = plugin
    return loaded


class Plugin:
    def __init__(self, name: str) -> None:
        self.name = name

    def get_setting(self, setting: str, default: str = "") -> str:
        return settings.get("plugin-" + self.name, setting) or default

    def get_general_setting(self, setting: str, default: str = "") -> str:
        return settings.get("General", setting) or default

    def save_setting(self, setting: str, value: str) -> None:
        save("plugin-" + self.name, setting, value)

    def prepare(self, callback=None) -> None:
        if callback:
            callback()


class EventPlugin(Plugin):
    """A plugin that publishes events (create_event/update_event/delete_event)."""


class DependencyMissingError(Exception):
    pass
