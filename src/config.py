"""Application settings.

Settings are layered, later layers winning:

1. the INI file named by ``EVENT_CREATOR_SETTINGS`` (default: ``settings.ini``
   next to this module) - mount it read-only in production;
2. the state file named by ``EVENT_CREATOR_STATE`` (default: ``state.ini``
   next to the settings file) - values the app saves at runtime, such as
   OAuth tokens, so the settings file itself can stay read-only;
3. environment variables ``EVENT_CREATOR__<SECTION>__<OPTION>``, for example
   ``EVENT_CREATOR__GENERAL__SECRET_KEY`` or
   ``EVENT_CREATOR__PLUGIN_WILDAPRICOT__API_KEY``.

Section and option names are matched case-insensitively with every run of
non-alphanumeric characters treated as ``_``, so ``[plugin-WildApricot]`` /
``Client secret`` and ``PLUGIN_WILDAPRICOT`` / ``CLIENT_SECRET`` are the same.
"""

from __future__ import annotations

import configparser
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

ENV_PREFIX = "EVENT_CREATOR__"
SETTINGS_ENV = "EVENT_CREATOR_SETTINGS"
STATE_ENV = "EVENT_CREATOR_STATE"
DEFAULT_SETTINGS = Path(__file__).resolve().parent / "settings.ini"

_SEPARATORS = re.compile(r"[^a-z0-9]+")
_FALSE_VALUES = frozenset({"false", "f", "0", "", "no", "n", "off", "none"})


def normalize(name: str) -> str:
    """Canonical form of a section or option name."""
    return _SEPARATORS.sub("_", name.lower()).strip("_")


def check_bool(value: object) -> bool:
    """Interpret a settings value as a boolean (unset/empty means False)."""
    if value is None or value is False:
        return False
    if value is True:
        return True
    return str(value).strip().lower() not in _FALSE_VALUES


def parse_env(environ: Mapping[str, str]) -> dict[tuple[str, str], str]:
    """Settings overrides from ``EVENT_CREATOR__<SECTION>__<OPTION>`` variables."""
    overrides: dict[tuple[str, str], str] = {}
    for key, value in environ.items():
        if not key.startswith(ENV_PREFIX):
            continue
        section, sep, option = key[len(ENV_PREFIX) :].partition("__")
        section, option = normalize(section), normalize(option)
        if sep and section and option:
            overrides[(section, option)] = value
    return overrides


def parse_ini(text: str, source: str = "<string>") -> dict[tuple[str, str], str]:
    """Parse INI text into normalized (section, option) -> value pairs.

    Raises :class:`configparser.Error` for malformed input.
    """
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.read_string(text, source=source)
    values: dict[tuple[str, str], str] = {}
    for section in parser.sections():
        for option, value in parser.items(section, raw=True):
            values[(normalize(section), normalize(option))] = value
    return values


class Settings:
    """Read access to layered settings plus a writable runtime state file."""

    def __init__(
        self,
        settings_path: Path | None = None,
        state_path: Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        environ = os.environ if environ is None else environ
        self.settings_path = Path(settings_path or environ.get(SETTINGS_ENV) or DEFAULT_SETTINGS)
        default_state = self.settings_path.with_name("state.ini")
        self.state_path = Path(state_path or environ.get(STATE_ENV) or default_state)
        self._values: dict[tuple[str, str], str] = {}
        self._state: dict[tuple[str, str], str] = {}
        self._env = parse_env(environ)
        self.reload()

    @staticmethod
    def _read(path: Path) -> dict[tuple[str, str], str]:
        if not path.is_file():
            return {}
        return parse_ini(path.read_text(encoding="utf-8"), source=str(path))

    def reload(self) -> None:
        self._state = self._read(self.state_path)
        self._values = {**self._read(self.settings_path), **self._state, **self._env}

    def get(self, section: str, option: str, fallback: str = "") -> str:
        return self._values.get((normalize(section), normalize(option)), fallback)

    def has(self, section: str, option: str) -> bool:
        return (normalize(section), normalize(option)) in self._values

    def items(self) -> Iterable[tuple[tuple[str, str], str]]:
        return self._values.items()

    def set(self, section: str, option: str, value: str) -> None:
        """Set a value for this process and persist it to the state file."""
        key = (normalize(section), normalize(option))
        self._state[key] = value
        if key not in self._env:
            self._values[key] = value
        self._write_state()

    def _write_state(self) -> None:
        parser = configparser.ConfigParser(interpolation=None)
        for (section, option), value in sorted(self._state.items()):
            if not parser.has_section(section):
                parser.add_section(section)
            parser.set(section, option, value)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            parser.write(handle)
        tmp.replace(self.state_path)


settings = Settings()


def save(section: str, setting: str, value: str) -> None:
    """Persist a runtime value (for example a refreshed OAuth token)."""
    settings.set(section, setting, value)
