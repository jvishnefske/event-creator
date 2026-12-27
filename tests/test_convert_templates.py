"""Import of v2 desktop-app JSON templates and Google Calendar resource booking."""

import contextlib
import datetime
import importlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from app_env import main

convert_templates = importlib.import_module("convert_templates")
google_calendar = importlib.import_module("plugins.GoogleCalendar")
models = importlib.import_module("models")

TEMPLATE = {
    "title": "Laser 101",
    "description": "Cut <things>",
    "instructorEmail": "host@example.org",
    "instructorName": "Host",
    "location": "Laser room",
    "registrationLimit": 6,
    "startTime": "2019-03-01 18:00",
    "stopTime": "2019-03-01 20:30",
    "minimumAge": 12,
    "prices": [
        {"name": "Members", "description": "", "price": 10, "availability": ["Members"]},
        {"name": "Everyone", "description": "", "price": 20, "availability": []},
    ],
    "tags": {
        "Required auth's": ["LaserCutter"],
        "Resources": ["Makerspace Classroom", "Laser"],
    },
}


class JsonTemplateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name) / "Lasers"
        folder.mkdir()
        self.path = folder / "laser.json"

    def load(self, data: dict) -> "convert_templates.JsonTemplate":
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with main.app.app_context():
            return convert_templates.JsonTemplate(str(self.path))

    def test_fields(self) -> None:
        template = self.load(TEMPLATE)
        self.assertEqual(template.title, "Laser 101")
        self.assertEqual(template.start_time, datetime.time(18, 0))
        self.assertEqual(template.duration, datetime.timedelta(hours=2, minutes=30))
        self.assertEqual(template.min_age, 12)
        self.assertEqual(template.max_age, 0)
        self.assertEqual(template.event_type, models.EventType._class)
        self.assertEqual(template.req_auths, ["LaserCutter"])
        self.assertEqual(template.calendar_resources, ["Classroom", "Laser"])
        self.assertEqual([p.name for p in template.prices], ["Members", "Everyone"])
        self.assertEqual([p.availability for p in template.prices], ["Members", ""])
        self.assertEqual([t.name for t in template.tags], ["Lasers"])

    def test_times_are_required(self) -> None:
        for missing in ("startTime", "stopTime"):
            data = {k: v for k, v in TEMPLATE.items() if k != missing}
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                self.load(data)


class ConvertMainTest(unittest.TestCase):
    """main() walks a v2 template folder and stores each valid template."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name) / "Lasers"
        folder.mkdir()
        good = folder / "laser.json"
        good.write_text(json.dumps({**TEMPLATE, "title": "Imported laser class"}), "utf-8")
        os.utime(good, (1_600_000_000, 1_600_000_000))
        broken = {k: v for k, v in TEMPLATE.items() if k != "startTime"}
        (folder / "broken.json").write_text(json.dumps(broken), "utf-8")
        with main.app.app_context():
            room = models.Resource(name="Classroom 3", email="c3@resource.example.org")
            main.db.session.add(room)
            main.db.session.commit()
            self.room_id = room.id
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        with main.app.app_context():
            for template in models.EventTemplate.query.filter_by(title="Imported laser class"):
                main.db.session.delete(template)
            main.db.session.delete(main.db.session.get(models.Resource, self.room_id))
            main.db.session.commit()

    def test_imports_valid_templates_and_skips_broken_ones(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            convert_templates.main(self.tmp.name)
        printed = out.getvalue()
        self.assertIn("skipping broken.json: ", printed)
        self.assertIn("title: Imported laser class", printed)
        with main.app.app_context():
            stored = models.EventTemplate.query.filter_by(title="Imported laser class").one()
            self.assertEqual(stored.host_email, "host@example.org")
            self.assertEqual(stored.duration, datetime.timedelta(hours=2, minutes=30))
            self.assertEqual([r.name for r in stored.resources], ["Classroom 3"])
            self.assertEqual([a.name for a in stored.authorizations], ["LaserCutter"])
            self.assertEqual(sorted(p.value for p in stored.prices), [10.0, 20.0])
            self.assertEqual(stored.modified_date, datetime.datetime.fromtimestamp(1_600_000_000))
            count = models.EventTemplate.query.count()
        self.assertTrue(printed.rstrip().endswith(f"{count} 2"))

    def test_untitled_template_is_not_stored(self) -> None:
        path = Path(self.tmp.name) / "Lasers" / "laser.json"
        path.write_text(json.dumps({**TEMPLATE, "title": ""}), "utf-8")
        with main.app.app_context():
            before = models.EventTemplate.query.count()
            convert_templates.JsonTemplate(str(path)).convert_template()
            main.db.session.rollback()
            self.assertEqual(models.EventTemplate.query.count(), before)


class ResourceAttendeesTest(unittest.TestCase):
    def test_books_known_resources_in_order(self) -> None:
        rooms = [
            {"resourceName": "Laser", "resourceEmail": "laser@resource"},
            {"resourceName": "Classroom 3", "resourceEmail": "class@resource"},
            {"resourceName": "Laser", "resourceEmail": "second-laser@resource"},
        ]
        self.assertEqual(
            google_calendar.resource_attendees(["Classroom 3", "Unknown", "Laser"], rooms),
            [{"email": "class@resource"}, {"email": "laser@resource"}],
        )
        self.assertEqual(google_calendar.resource_attendees([], rooms), [])


if __name__ == "__main__":
    unittest.main()
