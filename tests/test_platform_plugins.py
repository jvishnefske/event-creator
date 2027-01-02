"""What the Discourse, Meetup and Google plugins send to their APIs, through fake clients."""

import datetime
import importlib
import json
import os
import secrets
import time
import unittest
import unittest.mock
from pathlib import Path

from googleapiclient.errors import HttpError
from pydiscourse.exceptions import DiscourseClientError

from app_env import main, models

discourse = importlib.import_module("plugins.Discourse")
meetup = importlib.import_module("plugins.Meetup")
google_calendar = importlib.import_module("plugins.GoogleCalendar")
google_apps = importlib.import_module("plugins.GoogleApps")
REAL_CALENDAR_SERVICE = google_calendar.calendar_service

# Throw-away OAuth access tokens the fakes hand out.
STORED, FRESH, REFRESHED, OLD = (secrets.token_hex(8) for _ in range(4))

app = main.app
db = main.db


def make_event(platform_names=()):
    event = models.Event(
        title="CNC <router> intro",
        description="Bring a file & safety glasses.",
        host_name="Robin",
        location="CNC room",
        start_date=datetime.date(2031, 5, 6),
        start_time=datetime.time(19, 0),
        duration=datetime.timedelta(hours=1, minutes=30),
    )
    event.platforms = [models.Platform.query.filter_by(name=n).one() for n in platform_names]
    return event


def link_external(event, platform_name, ext_id, url="https://example.org/x", registration=False):
    event.add_external_event(platform_name, ext_id, url, registration)
    db.session.flush()


def settings_patch(plugin, values):
    """Patch plugin.get_setting to answer from ``values``."""
    return unittest.mock.patch.object(
        plugin, "get_setting", side_effect=lambda name, default="": values.get(name, default)
    )


class PluginTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = app.app_context()
        self.ctx.push()

    def tearDown(self) -> None:
        db.session.rollback()
        self.ctx.pop()


class FakeDiscourse:
    """Stands in for pydiscourse.DiscourseClient; records every call."""

    instances: list["FakeDiscourse"] = []
    default_monthly_topic = None

    def __init__(self, host, api_username, api_key):
        self.host = host
        self.api_username = api_username
        self.api_key = api_key
        self.calls = []
        self.monthly_topic = self.default_monthly_topic
        self.fail = set()
        self.topic_info = {}
        self.next_post_id = 100
        FakeDiscourse.instances.append(self)

    def _maybe_fail(self, name):
        if name in self.fail:
            raise DiscourseClientError(f"{name} failed")

    def _get(self, path, override_request_kwargs=None):
        self.calls.append(("get", path, override_request_kwargs))
        if self.monthly_topic is None:
            raise DiscourseClientError("not found")
        return {"id": self.monthly_topic}

    def create_post(self, content, **kwargs):
        self.calls.append(("create_post", content, kwargs))
        self.next_post_id += 1
        return {"id": self.next_post_id, "topic_id": kwargs.get("topic_id", 77)}

    def _delete(self, path):
        self.calls.append(("delete", path))
        self._maybe_fail("delete")

    def post_by_id(self, post_id):
        self.calls.append(("post_by_id", post_id))
        self._maybe_fail("post_by_id")
        return {"topic_slug": "event-updates", "topic_id": 55}

    def topic(self, slug, topic_id):
        self.calls.append(("topic", slug, topic_id))
        return self.topic_info

    def delete_topic(self, topic_id):
        self.calls.append(("delete_topic", topic_id))


class DiscoursePluginTest(PluginTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plugin = discourse.load()
        FakeDiscourse.instances.clear()
        patches = [
            unittest.mock.patch.object(discourse, "DiscourseClient", FakeDiscourse),
            settings_patch(
                self.plugin,
                {
                    discourse.WEBSITE: "https://talk.example.org/",
                    discourse.USERNAME: "events-bot",
                    discourse.API_KEY_SETTING: "test-key",
                    discourse.CATEGORY_ID: "12",
                },
            ),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_options_name_the_settings(self) -> None:
        names = [option["name"] for option in self.plugin.options]
        self.assertEqual(names[:4], ["Website", "Username", "API Key", "Category ID"])

    def test_create_posts_into_the_existing_monthly_topic(self) -> None:
        event = make_event()
        with unittest.mock.patch.object(FakeDiscourse, "default_monthly_topic", 9):
            result = self.plugin.create_event(event)

        client = FakeDiscourse.instances[-1]
        self.assertEqual(
            (client.host, client.api_username, client.api_key),
            ("https://talk.example.org/", "events-bot", "test-key"),
        )
        self.assertEqual(result, (101, "https://talk.example.org/p/101"))
        self.assertEqual(
            client.calls[0],
            ("get", "/t/external_id/12_event_updates_5-2031.json", {"allow_redirects": True}),
        )
        kind, content, kwargs = client.calls[1]
        self.assertEqual((kind, kwargs), ("create_post", {"topic_id": 9}))
        self.assertTrue(content.startswith("<h1>CNC &lt;router&gt; intro</h1> "))
        self.assertIn("Bring a file &amp; safety glasses.", content)
        self.assertEqual(len(client.calls), 2)

    def test_create_opens_the_monthly_topic_when_missing(self) -> None:
        result = self.plugin.create_event(make_event())

        client = FakeDiscourse.instances[-1]
        self.assertEqual(result, (102, "https://talk.example.org/p/102"))
        kind, content, kwargs = client.calls[1]
        self.assertEqual((kind, content), ("create_post", "Event updates for May 2031"))
        self.assertEqual(
            kwargs,
            {
                "category_id": 12,
                "external_id": "12_event_updates_5-2031",
                "title": "Event Updates for May 2031",
            },
        )
        self.assertEqual(client.calls[2][2], {"topic_id": 77})

    def test_delete_removes_the_post(self) -> None:
        event = make_event(["Discourse"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Discourse", "345")

        self.plugin.delete_event(event)

        client = FakeDiscourse.instances[-1]
        self.assertEqual(client.calls, [("delete", "/posts/345.json"), ("post_by_id", "345")])

    def test_delete_falls_back_to_deleting_an_unlinked_topic(self) -> None:
        event = make_event(["Discourse"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Discourse", "346")
        with unittest.mock.patch.object(
            FakeDiscourse, "_delete", side_effect=DiscourseClientError("no")
        ):
            self.plugin.delete_event(event)

        client = FakeDiscourse.instances[-1]
        self.assertEqual(
            client.calls,
            [("post_by_id", "346"), ("topic", "event-updates", 55), ("delete_topic", 55)],
        )

    def test_delete_keeps_a_monthly_topic(self) -> None:
        event = make_event(["Discourse"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Discourse", "347")
        with (
            unittest.mock.patch.object(
                FakeDiscourse, "_delete", side_effect=DiscourseClientError("no")
            ),
            unittest.mock.patch.object(
                FakeDiscourse, "topic", return_value={"external_id": "12_x"}
            ),
        ):
            self.plugin.delete_event(event)

        client = FakeDiscourse.instances[-1]
        self.assertNotIn("delete_topic", [call[0] for call in client.calls])

    def test_delete_logs_when_every_attempt_fails(self) -> None:
        event = make_event(["Discourse"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Discourse", "348")
        with (
            unittest.mock.patch.object(
                FakeDiscourse, "_delete", side_effect=DiscourseClientError("no")
            ),
            unittest.mock.patch.object(
                FakeDiscourse, "post_by_id", side_effect=DiscourseClientError("gone")
            ),
            self.assertLogs("plugins.Discourse", "ERROR") as logs,
        ):
            self.plugin.delete_event(event)
        self.assertIn("Could not delete", logs.output[0])
        self.assertIn(str(event.id), logs.output[0])

    def test_update_reposts(self) -> None:
        event = make_event(["Discourse"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Discourse", "349")

        result = self.plugin.update_event(event)

        self.assertEqual(result, (102, "https://talk.example.org/p/102"))
        kinds = [call[0] for client in FakeDiscourse.instances for call in client.calls]
        self.assertEqual(kinds, ["delete", "post_by_id", "get", "create_post", "create_post"])


class FakeGqlClient:
    executed: list[tuple[str, dict]] = []
    answers: list[dict] = []

    def __init__(self, transport, fetch_schema_from_transport):
        if fetch_schema_from_transport is not False:
            raise AssertionError("the plugin must not download Meetup's schema")
        self.transport = transport

    def execute(self, document, variable_values):
        FakeGqlClient.executed.append((document, variable_values))
        return FakeGqlClient.answers.pop(0)


class FakeOAuthSession:
    instances: list["FakeOAuthSession"] = []

    def __init__(self, client_id, **kwargs):
        self.client_id = client_id
        self.kwargs = kwargs
        self.refreshed = []
        FakeOAuthSession.instances.append(self)

    def authorization_url(self, url):
        return f"{url}?client_id={self.client_id}", "state"

    def fetch_token(self, url, **kwargs):
        return {"access_token": FRESH, "expires_at": time.time() + 3600}

    def refresh_token(self, url, **kwargs):
        self.refreshed.append((url, kwargs))
        return {"access_token": REFRESHED, "expires_at": time.time() + 3600}


class MeetupPluginTest(PluginTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plugin = meetup.load()
        self.values = {"group name": "makeict", "Venue ID": "v-1", "post as draft": "no"}
        self.saved = {}
        FakeGqlClient.executed = []
        FakeGqlClient.answers = []
        FakeOAuthSession.instances = []
        token = {"access_token": STORED, "expires_at": time.time() + 3600}
        patches = [
            settings_patch(self.plugin, self.values),
            unittest.mock.patch.object(meetup, "Client", FakeGqlClient),
            unittest.mock.patch.object(meetup, "gql", lambda text: text),
            unittest.mock.patch.object(
                meetup, "RequestsHTTPTransport", lambda url, headers: (url, headers)
            ),
            unittest.mock.patch.object(meetup, "OAuth2Session", FakeOAuthSession),
            unittest.mock.patch.object(
                meetup.config.settings,
                "get",
                side_effect=lambda section, option, fallback="": self.saved.get(
                    (section, option), fallback
                ),
            ),
            unittest.mock.patch.object(
                meetup.config,
                "save",
                side_effect=lambda section, option, value: self.saved.__setitem__(
                    (section, option), value
                ),
            ),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.saved[("plugin-Meetup", "token")] = json.dumps(token)

    def test_build_event_payload(self) -> None:
        event = make_event()
        with unittest.mock.patch.object(
            self.plugin, "get_general_setting", return_value="America/Chicago"
        ):
            details = self.plugin._build_event(event)
        self.assertEqual(details["groupUrlname"], "makeict")
        self.assertEqual(details["startDateTime"], "2031-05-06T19:00")
        self.assertEqual(details["duration"], "PT1H30M")
        self.assertEqual(details["venueId"], "v-1")
        self.assertEqual(details["publishStatus"], "PUBLISHED")
        self.assertNotIn("question", details)
        self.assertNotIn("<b>Time:</b>", details["description"])

    def test_draft_with_external_registration(self) -> None:
        self.values["post as draft"] = "yes"
        event = make_event(["WildApricot"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "WildApricot", "9", "https://wa.example.org/9", registration=True)
        details = self.plugin._build_event(event)
        self.assertEqual(details["publishStatus"], "DRAFT")
        self.assertIn("external registration", details["question"])

    def test_create_event_sends_the_mutation_with_the_stored_token(self) -> None:
        FakeGqlClient.answers = [{"createEvent": {"event": {"id": "301!chp", "eventUrl": "u"}}}]
        result = self.plugin.create_event(make_event())
        self.assertEqual(result, ("301", "u"))
        document, variables = FakeGqlClient.executed[0]
        self.assertIn("CreateEventInput", document)
        self.assertEqual(variables["input"]["groupUrlname"], "makeict")
        session = FakeOAuthSession.instances[0]
        self.assertEqual(session.kwargs["token"]["access_token"], STORED)
        self.assertEqual(self.plugin.token["access_token"], STORED)

    def test_update_and_delete_use_the_linked_meetup_id(self) -> None:
        event = make_event(["Meetup"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "Meetup", "302!chp")
        FakeGqlClient.answers = [
            {"editEvent": {"event": {"id": "302", "eventUrl": "u2"}}},
            {"deleteEvent": {"success": True}},
            {"deleteEvent": {"success": False}},
        ]

        self.assertEqual(self.plugin.update_event(event), ("302", "u2"))
        _, edit_vars = FakeGqlClient.executed[0]
        self.assertEqual(edit_vars["input"]["eventId"], "302")
        self.assertNotIn("groupUrlname", edit_vars["input"])

        self.plugin.delete_event(event)
        self.assertEqual(FakeGqlClient.executed[1][1], {"input": {"eventId": "302"}})
        with self.assertLogs("plugins.Meetup", "WARNING") as logs:
            self.plugin.delete_event(event)
        self.assertIn("302 was not deleted", logs.output[0])

    def test_expiring_token_is_refreshed_and_saved(self) -> None:
        self.saved[("plugin-Meetup", "token")] = json.dumps(
            {"access_token": OLD, "expires_at": time.time() + 10}
        )
        self.plugin.authenticate_oauth()
        session = FakeOAuthSession.instances[0]
        self.assertEqual(session.refreshed[0][0], meetup.MeetupPlugin.token_url)
        self.assertEqual(self.plugin.token["access_token"], REFRESHED)
        saved = json.loads(self.saved[("plugin-Meetup", "token")])
        self.assertEqual(saved["access_token"], REFRESHED)

    def test_first_run_asks_for_the_callback_url(self) -> None:
        del self.saved[("plugin-Meetup", "token")]
        with (
            unittest.mock.patch(
                "builtins.input", return_value="https://cb.example.org/?code=1"
            ) as asked,
            unittest.mock.patch("builtins.print") as printed,
        ):
            self.plugin.authenticate_oauth()
        asked.assert_called_once()
        self.assertIn(meetup.MeetupPlugin.auth_url, printed.call_args.args[0])
        self.assertEqual(self.plugin.token["access_token"], FRESH)
        self.assertEqual(json.loads(self.saved[("plugin-Meetup", "token")])["access_token"], FRESH)


class FakeRequest:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def execute(self):
        if self.error is not None:
            raise self.error
        return self.result


class FakeEvents:
    def __init__(self):
        self.calls = []
        self.update_error = None

    def insert(self, calendarId, body):
        self.calls.append(("insert", calendarId, body))
        return FakeRequest({"id": "g-1", "htmlLink": "https://calendar.example.org/g-1"})

    def update(self, calendarId, eventId, body):
        self.calls.append(("update", calendarId, eventId, body))
        return FakeRequest(
            {"id": eventId, "htmlLink": f"https://calendar.example.org/{eventId}"},
            self.update_error,
        )

    def delete(self, calendarId, eventId):
        self.calls.append(("delete", calendarId, eventId))
        return FakeRequest({})


class FakeCalendarService:
    def __init__(self):
        self.fake_events = FakeEvents()

    def events(self):
        return self.fake_events


def http_error(status):
    response = unittest.mock.Mock(status=status, reason="nope")
    return HttpError(response, b"{}")


class GoogleCalendarPluginTest(PluginTestCase):
    ROOMS = [
        {"resourceName": "Classroom 3", "resourceEmail": "c3@resource.example.org"},
        {"resourceName": "Laser room", "resourceEmail": "laser@resource.example.org"},
        {"resourceName": "Classroom 3", "resourceEmail": "dup@resource.example.org"},
    ]

    def setUp(self) -> None:
        super().setUp()
        self.service = FakeCalendarService()
        patcher = unittest.mock.patch.object(
            google_calendar, "calendar_service", return_value=self.service
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plugin = main.loaded_plugins["GoogleCalendar"]
        self.plugin._set_resource_objects(self.ROOMS)
        self.addCleanup(self.plugin._set_resource_objects, [])

    def test_resource_attendees_book_named_rooms_once(self) -> None:
        attendees = google_calendar.resource_attendees(
            ["Laser room", "Classroom 3", "Attic"], self.ROOMS
        )
        self.assertEqual(
            attendees,
            [{"email": "laser@resource.example.org"}, {"email": "c3@resource.example.org"}],
        )

    def test_create_inserts_into_the_primary_calendar(self) -> None:
        event = make_event()
        event.resources = [models.Resource(name="Laser room")]
        result = self.plugin.create_event(event)
        self.assertEqual(result, ("g-1", "https://calendar.example.org/g-1"))
        kind, calendar, body = self.service.fake_events.calls[0]
        self.assertEqual((kind, calendar), ("insert", "primary"))
        self.assertEqual(body["summary"], "CNC <router> intro")
        self.assertEqual(
            body["start"], {"dateTime": "2031-05-06T19:00:00", "timeZone": "America/Chicago"}
        )
        self.assertEqual(body["end"]["dateTime"], "2031-05-06T20:30:00")
        self.assertEqual(body["attendees"], [{"email": "laser@resource.example.org"}])

    def test_update_and_delete_use_the_linked_calendar_event(self) -> None:
        event = make_event(["GoogleCalendar"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "GoogleCalendar", "g-9")
        with settings_patch(self.plugin, {google_calendar.CALENDAR_ID: "rooms@example.org"}):
            self.assertEqual(
                self.plugin.update_event(event), ("g-9", "https://calendar.example.org/g-9")
            )
            self.plugin.delete_event(event)
        calls = self.service.fake_events.calls
        self.assertEqual(calls[0][:3], ("update", "rooms@example.org", "g-9"))
        self.assertEqual(calls[1], ("delete", "rooms@example.org", "g-9"))

    def test_update_reports_a_forbidden_event_as_missing(self) -> None:
        event = make_event(["GoogleCalendar"])
        db.session.add(event)
        db.session.flush()
        link_external(event, "GoogleCalendar", "g-10")
        self.service.fake_events.update_error = http_error(403)
        self.assertIs(self.plugin.update_event(event), False)
        self.service.fake_events.update_error = http_error(500)
        with self.assertRaises(HttpError):
            self.plugin.update_event(event)

    def test_refresh_resources_downloads_and_saves_rooms(self) -> None:
        listing = {"items": self.ROOMS[:2]}
        directory = unittest.mock.Mock()
        directory.resources.return_value.calendars.return_value.list.return_value = FakeRequest(
            listing
        )

        def get_credentials(callback=None):
            if callback is not None:
                callback("creds")
            return "creds"

        with (
            unittest.mock.patch.object(google_apps, "get_credentials", side_effect=get_credentials),
            unittest.mock.patch.object(
                google_calendar.discovery, "build", return_value=directory
            ) as build,
            unittest.mock.patch.object(self.plugin, "save_setting") as save,
        ):
            self.plugin.refresh_resources()
        build.assert_called_once_with("admin", "directory_v1", credentials="creds")
        directory.resources.return_value.calendars.return_value.list.assert_called_once_with(
            customer="my_customer"
        )
        save.assert_called_once_with(google_calendar.RESOURCES, json.dumps(self.ROOMS[:2]))
        self.assertEqual(self.plugin.resource_objects, self.ROOMS[:2])

    def test_calendar_service_builds_with_google_credentials(self) -> None:
        with (
            unittest.mock.patch.object(google_apps, "get_credentials", return_value="creds"),
            unittest.mock.patch.object(
                google_calendar.discovery, "build", return_value="svc"
            ) as build,
        ):
            self.assertEqual(REAL_CALENDAR_SERVICE(), "svc")
        build.assert_called_once_with("calendar", "v3", credentials="creds")


class FakeCredentials:
    def __init__(self, valid=True, expired=False):
        self.valid = valid
        self.expired = expired
        self.refresh_token = secrets.token_hex(4)
        self.refreshed = False

    def refresh(self, request):
        self.refreshed = True
        self.valid = True

    def to_json(self):
        return json.dumps({"refresh_token": self.refresh_token, "refreshed": self.refreshed})


class GoogleAppsPluginTest(PluginTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.dir = Path(os.environ[google_apps.CREDENTIALS_DIR_ENV]) / self.id()
        patcher = unittest.mock.patch.dict(
            os.environ, {google_apps.CREDENTIALS_DIR_ENV: str(self.dir)}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plugin = google_apps.load()

    def test_paths_follow_the_environment(self) -> None:
        self.assertEqual(google_apps.client_secrets_file(), self.dir / "credentials.json")
        self.assertEqual(google_apps.token_file(), self.dir / "token.json")
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(google_apps.credentials_dir().name, "credentials")

    def test_valid_stored_token_is_used_and_passed_to_the_callback(self) -> None:
        self.dir.mkdir(parents=True)
        google_apps.token_file().write_text("{}", encoding="utf-8")
        creds = FakeCredentials()
        seen = []
        with unittest.mock.patch.object(
            google_apps.Credentials, "from_authorized_user_file", return_value=creds
        ) as load:
            self.assertIs(google_apps.get_credentials(seen.append), creds)
        load.assert_called_once_with(str(google_apps.token_file()), google_apps.SCOPES)
        self.assertEqual(seen, [creds])

    def test_expired_token_is_refreshed_and_written_private(self) -> None:
        self.dir.mkdir(parents=True)
        google_apps.token_file().write_text("{}", encoding="utf-8")
        creds = FakeCredentials(valid=False, expired=True)
        with unittest.mock.patch.object(
            google_apps.Credentials, "from_authorized_user_file", return_value=creds
        ):
            self.assertIs(self.plugin._get_credentials(), creds)
        self.assertTrue(creds.refreshed)
        self.assertTrue(json.loads(google_apps.token_file().read_text())["refreshed"])

    def test_first_run_uses_the_consent_flow(self) -> None:
        creds = FakeCredentials()
        flow = unittest.mock.Mock()
        flow.run_local_server.return_value = creds
        with unittest.mock.patch.object(
            google_apps.InstalledAppFlow, "from_client_secrets_file", return_value=flow
        ) as make_flow:
            self.plugin.prepare()
        make_flow.assert_called_once_with(
            str(google_apps.client_secrets_file()), google_apps.SCOPES
        )
        flow.run_local_server.assert_called_once_with(port=0)
        # A new token file is readable by the app's user only.
        self.assertEqual(google_apps.token_file().stat().st_mode & 0o777, 0o600)

    def test_reauthorize_deletes_the_stored_token_first(self) -> None:
        self.dir.mkdir(parents=True)
        google_apps.token_file().write_text("{}", encoding="utf-8")
        flow = unittest.mock.Mock()
        flow.run_local_server.return_value = FakeCredentials()
        with (
            unittest.mock.patch.object(
                google_apps.Credentials, "from_authorized_user_file"
            ) as load,
            unittest.mock.patch.object(
                google_apps.InstalledAppFlow, "from_client_secrets_file", return_value=flow
            ),
        ):
            self.plugin.reauthorize()
        load.assert_not_called()
        flow.run_local_server.assert_called_once()


if __name__ == "__main__":
    unittest.main()
