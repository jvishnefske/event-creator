"""Seeding reference data: resources from the Google Calendar setting, and main()."""

import importlib
import json
import unittest
import unittest.mock

from app_env import main, models

populate_db = importlib.import_module("populate_db")

app = main.app
db = main.db

ROOMS = [
    {"resourceName": "Wood shop", "resourceEmail": "wood@resource.example.org", "capacity": 6},
    {"resourceName": "Metal shop", "resourceEmail": "metal@resource.example.org"},
]


def resources_setting(rooms):
    def get(section, option, fallback=""):
        if (section, option) == ("plugin-GoogleCalendar", "Resources"):
            return json.dumps(rooms)
        return fallback

    return unittest.mock.patch.object(populate_db.settings, "get", side_effect=get)


class PopulateResourcesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = app.app_context()
        self.ctx.push()

    def tearDown(self) -> None:
        db.session.rollback()
        for room in ROOMS:
            for resource in models.Resource.query.filter_by(email=room["resourceEmail"]):
                db.session.delete(resource)
        db.session.commit()
        self.ctx.pop()

    def test_adds_new_resources_then_updates_them(self) -> None:
        with resources_setting(ROOMS):
            populate_db.populate_resources()
        wood = models.Resource.query.filter_by(email="wood@resource.example.org").one()
        self.assertEqual((wood.name, wood.capacity), ("Wood shop", 6))
        metal = models.Resource.query.filter_by(email="metal@resource.example.org").one()
        self.assertIsNone(metal.capacity)

        renamed = [{**ROOMS[0], "resourceName": "Wood shop 2", "capacity": 8}]
        with resources_setting(renamed), self.assertLogs("populate_db", "INFO") as logs:
            populate_db.populate_resources()
        self.assertEqual(models.Resource.query.filter_by(email=wood.email).count(), 1)
        db.session.refresh(wood)
        self.assertEqual((wood.name, wood.capacity), ("Wood shop 2", 8))
        self.assertIn("Updating resource: Wood shop 2", logs.output[0])

    def test_no_resources_setting_adds_nothing(self) -> None:
        before = models.Resource.query.count()
        with unittest.mock.patch.object(populate_db.settings, "get", return_value=""):
            populate_db.populate_resources()
        self.assertEqual(models.Resource.query.count(), before)


class PopulateMainTest(unittest.TestCase):
    def test_main_upgrades_then_seeds_everything(self) -> None:
        order = []
        names = ["populate_auths", "populate_platforms", "populate_resources"]
        names.append("create_default_template")
        with unittest.mock.patch.object(
            populate_db, "upgrade", side_effect=lambda: order.append("upgrade")
        ):
            patches = [
                unittest.mock.patch.object(populate_db, n, side_effect=lambda n=n: order.append(n))
                for n in names
            ]
            for patch in patches:
                patch.start()
            try:
                populate_db.main()
            finally:
                for patch in patches:
                    patch.stop()
        self.assertEqual(order, ["upgrade", *names])

    def test_seeding_is_idempotent(self) -> None:
        with app.app_context():
            before = (models.Authorization.query.count(), models.Platform.query.count())
            populate_db.populate_auths()
            populate_db.populate_platforms()
            populate_db.create_default_template()
            after = (models.Authorization.query.count(), models.Platform.query.count())
            self.assertEqual(after, before)
            self.assertIsNotNone(db.session.get(models.EventTemplate, 1))


if __name__ == "__main__":
    unittest.main()
