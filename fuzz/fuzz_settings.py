"""Fuzz settings parsing: the mounted settings.ini and EVENT_CREATOR__* names."""

import configparser
import sys
from pathlib import Path

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

with atheris.instrument_imports(include=["config", "configparser"]):
    import config


def test_one_input(data: bytes) -> None:
    # First line: an environment variable name; the rest: an INI file.
    env_name, _, text = data.decode("utf-8", errors="replace").partition("\n")
    env_value = "v"

    for (section, option), value in config.parse_env({env_name: env_value}).items():
        # Oracle: env keys are already canonical and non-empty; the value is kept.
        if not section or not option or config.normalize(section) != section:
            raise AssertionError(f"bad env key {(section, option)!r} from {env_name!r}")
        if value != env_value:
            raise AssertionError(f"value changed for {env_name!r}: {value!r}")

    try:
        values = config.parse_ini(text)
    except configparser.Error:
        return
    for (section, option), value in values.items():
        if config.normalize(section) != section or config.normalize(option) != option:
            raise AssertionError(f"key not normalized: {(section, option)!r}")
        if not isinstance(value, str):
            raise AssertionError(f"value for {(section, option)!r} is not text: {value!r}")


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
