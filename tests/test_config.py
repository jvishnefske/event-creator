"""Layered settings: INI file, runtime state file, environment."""

import os
import secrets
import stat
import tempfile
import unittest
from pathlib import Path

import config


class NormalizeTest(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(config.normalize("plugin-WildApricot"), "plugin_wildapricot")
        self.assertEqual(config.normalize("  Client secret "), "client_secret")
        self.assertEqual(config.normalize("SECRET_KEY"), "secret_key")

    def test_check_bool(self) -> None:
        for value in (True, "true", "True", "1", "yes", "on", " t "):
            with self.subTest(value=value):
                self.assertTrue(config.check_bool(value))
        for value in (False, None, "", "false", "F", "0", "no", "off", "None"):
            with self.subTest(value=value):
                self.assertFalse(config.check_bool(value))


class ParseTest(unittest.TestCase):
    def test_parse_env(self) -> None:
        key, client = secrets.token_hex(4), secrets.token_hex(4)
        env = {
            "EVENT_CREATOR__GENERAL__SECRET_KEY": key,
            "EVENT_CREATOR__PLUGIN_WILDAPRICOT__CLIENT_SECRET": client,
            "EVENT_CREATOR__NOSEP": "ignored",
            "EVENT_CREATOR____X": "ignored",
            "OTHER": "ignored",
        }
        self.assertEqual(
            config.parse_env(env),
            {("general", "secret_key"): key, ("plugin_wildapricot", "client_secret"): client},
        )

    def test_parse_ini_normalizes_and_keeps_percent(self) -> None:
        values = config.parse_ini("[plugin-WildApricot]\nClient Secret = a%b\n[General]\nX=1\n")
        self.assertEqual(
            values, {("plugin_wildapricot", "client_secret"): "a%b", ("general", "x"): "1"}
        )

    def test_parse_ini_rejects_garbage(self) -> None:
        with self.assertRaises(config.configparser.Error):
            config.parse_ini("no section header\n")


class SettingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.ini = self.dir / "settings.ini"
        self.ini.write_text("[General]\nA = from-file\nB = from-file\n[Database]\nURL = x\n")
        self.state = self.dir / "var" / "state.ini"

    def make(self, env=None) -> config.Settings:
        return config.Settings(self.ini, self.state, env or {})

    def test_layering(self) -> None:
        self.state.parent.mkdir()
        self.state.write_text("[general]\nb = from-state\n")
        s = self.make({"EVENT_CREATOR__GENERAL__C": "from-env", "EVENT_CREATOR__GENERAL__A": "e"})
        self.assertEqual(s.get("General", "A"), "e")
        self.assertEqual(s.get("General", "B"), "from-state")
        self.assertEqual(s.get("General", "C"), "from-env")
        self.assertEqual(s.get("Database", "url"), "x")
        self.assertEqual(s.get("General", "missing"), "")
        self.assertEqual(s.get("General", "missing", "dflt"), "dflt")
        self.assertTrue(s.has("general", "a"))
        self.assertFalse(s.has("general", "zzz"))
        self.assertIn((("general", "c"), "from-env"), list(s.items()))

    def test_set_persists_to_private_state_file(self) -> None:
        s = self.make()
        s.set("plugin-Meetup", "token", '{"a": 1}')
        self.assertEqual(s.get("plugin-meetup", "TOKEN"), '{"a": 1}')
        mode = stat.S_IMODE(os.stat(self.state).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertEqual(self.make().get("plugin-Meetup", "token"), '{"a": 1}')
        self.assertEqual(self.ini.read_text().count("token"), 0)

    def test_env_wins_over_saved_state(self) -> None:
        s = self.make({"EVENT_CREATOR__X__Y": "env"})
        s.set("x", "y", "saved")
        self.assertEqual(s.get("x", "y"), "env")

    def test_paths_from_environment(self) -> None:
        s = config.Settings(environ={config.SETTINGS_ENV: str(self.ini)})
        self.assertEqual(s.settings_path, self.ini)
        self.assertEqual(s.state_path, self.dir / "state.ini")
        self.assertEqual(s.get("general", "a"), "from-file")

    def test_missing_files_are_empty(self) -> None:
        s = config.Settings(self.dir / "nope.ini", self.dir / "nope-state.ini", {})
        self.assertEqual(list(s.items()), [])


if __name__ == "__main__":
    unittest.main()
