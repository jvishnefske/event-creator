"""Small pure helpers."""

import datetime
import importlib
import io
import unittest
from pathlib import Path

from werkzeug.datastructures import FileStorage

import plugins
import request_parsing
import utils
from app_env import main

meetup = importlib.import_module("plugins.Meetup")
auth = importlib.import_module("auth")
models = importlib.import_module("models")


class RangeDateTest(unittest.TestCase):
    def test_valid(self) -> None:
        parse = request_parsing.parse_range_date
        self.assertEqual(parse("2020-01-31"), datetime.date(2020, 1, 31))
        self.assertEqual(parse(" 2020-01-31T23:00:00-06:00 "), datetime.date(2020, 1, 31))
        self.assertEqual(parse("2020-01-31T10:00:00Z"), datetime.date(2020, 1, 31))

    def test_invalid(self) -> None:
        for text in ("", "  ", None, "tomorrow", "2020-13-01", "2020-01-01" + "x" * 60):
            with self.subTest(text=text), self.assertRaises(ValueError):
                request_parsing.parse_range_date(text)


class IsoDurationTest(unittest.TestCase):
    def test_values(self) -> None:
        td = datetime.timedelta
        cases = {
            td(hours=2): "PT2H",
            td(hours=1, minutes=30): "PT1H30M",
            td(days=1, seconds=5): "P1DT5S",
            td(days=2): "P2D",
            td(0): "PT0S",
        }
        for delta, expected in cases.items():
            with self.subTest(delta=delta):
                self.assertEqual(meetup.iso_duration(delta), expected)
        negative = td(minutes=-1)
        with self.assertRaises(ValueError):
            meetup.iso_duration(negative)


class PluginNamesTest(unittest.TestCase):
    def test_enabled_plugin_names(self) -> None:
        self.assertEqual(
            plugins.enabled_plugin_names(" WildApricot, ,Discourse,WildApricot "),
            ["WildApricot", "Discourse"],
        )
        self.assertEqual(plugins.enabled_plugin_names(""), [])
        for bad in ("../etc", "NoSuchPlugin", "os.path", "__pycache__"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plugins.enabled_plugin_names(bad)

    def test_loaded_in_priority_order(self) -> None:
        self.assertEqual(
            list(main.loaded_plugins),
            ["WildApricot", "Discourse", "GoogleApps", "GoogleCalendar", "Meetup"],
        )


class GroupsTest(unittest.TestCase):
    def test_user_in_groups(self) -> None:
        self.assertTrue(auth.user_in_groups(["Board"], "Event Hosts, Board"))
        self.assertFalse(auth.user_in_groups(["Boar"], "Event Hosts, Board"))
        self.assertFalse(auth.user_in_groups([""], " , "))
        self.assertFalse(auth.user_in_groups([], "Board"))


class AgeRangeTest(unittest.TestCase):
    def test_age_range_text(self) -> None:
        self.assertEqual(models.age_range_text(12, 0), "12 and up")
        self.assertEqual(models.age_range_text(None, 17), "17 and under")
        self.assertEqual(models.age_range_text(8, 12), "8 to 12")
        self.assertEqual(models.age_range_text(0, None), "")


class UploadNameTest(unittest.TestCase):
    def test_stored_name(self) -> None:
        self.assertEqual(utils.stored_name("My Photo (1).PNG"), "My_Photo__1_.png")
        self.assertEqual(utils.stored_name("../../etc/x.jpg"), "etc_x.jpg")
        for bad in ("evil.svg", "noext", "", "x.png.exe", "..jpg", "_.png"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                utils.stored_name(bad)

    def test_save_picture_checks_content(self) -> None:
        png = FileStorage(io.BytesIO(utils.PNG_MAGIC + b"rest"), filename="Flyer 1.png")
        self.assertEqual(utils.save_picture(png), "Flyer_1.png")
        self.assertEqual(
            (Path(utils.upload_dir()) / "Flyer_1.png").read_bytes()[:8], utils.PNG_MAGIC
        )
        jpeg = FileStorage(io.BytesIO(utils.JPEG_MAGIC + b"x"), filename="a.JPEG")
        self.assertEqual(utils.save_picture(jpeg), "a.jpeg")
        for name, data in (("fake.png", b"<html>"), ("fake.jpg", utils.PNG_MAGIC), ("e.png", b"")):
            upload = FileStorage(io.BytesIO(data), filename=name)
            with self.subTest(name=name), self.assertRaises(ValueError):
                utils.save_picture(upload)
        self.assertFalse(utils.save_picture(None))
        self.assertFalse(utils.save_picture(FileStorage(io.BytesIO(b""), filename="")))

    def test_fix_filename(self) -> None:
        self.assertEqual(utils.fix_filename("a b?c#d"), "a_b_c_d")


if __name__ == "__main__":
    unittest.main()
