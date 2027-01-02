"""Pushing local events to the enabled platforms: create, update, drop and delete."""

import datetime
import importlib
import unittest
import unittest.mock

from app_env import main, models

event_sync = importlib.import_module("event_sync")

app = main.app
db = main.db


class FakePlatformPlugin:
    """Records what the sync asks a platform to do and answers like a plugin."""

    def __init__(self, name):
        self.name = name
        self.calls = []
        self.update_result = None
        self.counter = 0

    def _next_ext_id(self, event):
        self.calls.append(("create", event.id))
        self.counter += 1
        return f"{self.name}-{self.counter}"

    def create_event(self, event):
        ext_id = self._next_ext_id(event)
        return (ext_id, f"https://{self.name}.example.org/{ext_id}")

    def update_event(self, event):
        self.calls.append(("update", event.id))
        if self.update_result is not None:
            return self.update_result
        return (f"{self.name}-updated", f"https://{self.name}.example.org/updated")

    def delete_event(self, event):
        self.calls.append(("delete", event.id))


class FakeRegistrationPlugin(FakePlatformPlugin):
    """A platform that also takes registrations, so create_event reports that too."""

    def create_event(self, event):
        ext_id = self._next_ext_id(event)
        return (ext_id, f"https://{self.name}.example.org/{ext_id}", True)


def platforms(*names):
    return [models.Platform.query.filter_by(name=name).one() for name in names]


class EventSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = app.app_context()
        self.ctx.push()
        # Same priority order as the real plugins: WildApricot first, then Discourse ...
        self.fakes = {
            "WildApricot": FakeRegistrationPlugin("WildApricot"),
            "Discourse": FakePlatformPlugin("Discourse"),
            "GoogleApps": FakePlatformPlugin("GoogleApps"),
            "GoogleCalendar": FakePlatformPlugin("GoogleCalendar"),
            "Meetup": FakePlatformPlugin("Meetup"),
        }
        patcher = unittest.mock.patch.dict(event_sync.loaded_plugins, self.fakes)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.event = models.Event(
            title="Lathe basics",
            description="Turn a pen.",
            host_name="Pat",
            location="Wood shop",
            start_date=datetime.date(2031, 3, 4),
            start_time=datetime.time(18, 30),
            duration=datetime.timedelta(hours=2),
        )
        # Listed out of priority order on purpose: the sync sorts them.
        self.event.platforms = platforms("Discourse", "WildApricot")
        db.session.add(self.event)
        db.session.commit()

    def tearDown(self) -> None:
        db.session.rollback()
        event = db.session.get(models.Event, self.event.id)
        if event is not None:
            for ext in list(event.external_events):
                db.session.delete(ext)
            db.session.delete(event)
            db.session.commit()
        self.ctx.pop()

    def test_new_event_is_created_on_each_platform_in_priority_order(self) -> None:
        event_sync.sync_event(self.event)

        self.assertEqual(self.fakes["WildApricot"].calls, [("create", self.event.id)])
        self.assertEqual(self.fakes["Discourse"].calls, [("create", self.event.id)])
        by_platform = {ext.platform_name(): ext for ext in self.event.external_events}
        self.assertEqual(set(by_platform), {"WildApricot", "Discourse"})
        wild_apricot = by_platform["WildApricot"]
        self.assertTrue(wild_apricot.primary_event)
        self.assertTrue(wild_apricot.has_registration)
        self.assertEqual(wild_apricot.ext_event_id, "WildApricot-1")
        self.assertFalse(by_platform["Discourse"].primary_event)
        self.assertFalse(by_platform["Discourse"].has_registration)
        self.assertIsNotNone(by_platform["Discourse"].sync_date)
        self.assertEqual(
            self.event.registration_url(), "https://WildApricot.example.org/WildApricot-1"
        )
        self.assertTrue(self.event.fully_synced())

    def test_fully_synced_event_is_left_alone(self) -> None:
        event_sync.sync_event(self.event)
        for fake in self.fakes.values():
            fake.calls.clear()

        event_sync.sync_events([self.event])

        self.assertEqual([fake.calls for fake in self.fakes.values()], [[]] * 5)

    def test_changed_event_is_updated_where_it_already_exists(self) -> None:
        event_sync.sync_event(self.event)
        self.event.title = "Lathe basics (moved)"
        self.event.update()
        self.assertFalse(self.event.fully_synced())

        event_sync.sync_events([self.event])

        self.assertEqual(self.fakes["Discourse"].calls[-1], ("update", self.event.id))
        self.assertEqual(self.fakes["WildApricot"].calls[-1], ("update", self.event.id))
        urls = sorted(ext.ext_event_url for ext in self.event.external_events)
        self.assertEqual(
            urls,
            ["https://Discourse.example.org/updated", "https://WildApricot.example.org/updated"],
        )
        self.assertTrue(self.event.fully_synced())

    def test_update_of_a_vanished_external_event_raises(self) -> None:
        event_sync.sync_event(self.event)
        self.event.update()
        self.fakes["WildApricot"].update_result = False

        with self.assertRaises(event_sync.MissingExternalEventError) as raised:
            event_sync.sync_event(self.event)

        self.assertEqual(raised.exception.platform, "WildApricot")
        self.assertEqual(raised.exception.message, "Linked event could not be found on WildApricot")
        self.assertIsInstance(raised.exception, event_sync.EventSyncError)

    def test_dropped_platform_is_deleted_there(self) -> None:
        event_sync.sync_event(self.event)
        self.event.platforms = platforms("WildApricot")
        self.event.update()

        event_sync.sync_event(self.event)

        self.assertEqual(self.fakes["Discourse"].calls[-1], ("delete", self.event.id))
        self.assertEqual(
            [ext.platform_name() for ext in self.event.external_events], ["WildApricot"]
        )
        self.assertTrue(self.event.fully_synced())

    def test_delete_everywhere_removes_external_events_and_the_event(self) -> None:
        event_sync.sync_event(self.event)
        event_id = self.event.id

        event_sync.delete_event_everywhere(self.event)

        self.assertEqual(self.fakes["WildApricot"].calls[-1], ("delete", event_id))
        self.assertEqual(self.fakes["Discourse"].calls[-1], ("delete", event_id))
        self.assertIsNone(db.session.get(models.Event, event_id))


if __name__ == "__main__":
    unittest.main()
