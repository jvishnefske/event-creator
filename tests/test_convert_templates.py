"""Import of v2 desktop-app JSON templates and Google Calendar resource booking."""

import datetime
import importlib
import json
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
