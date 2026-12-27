"""What actually gets sent to Wild Apricot for an event (#80 regression)."""

import datetime
import json
import unittest
import urllib.error

from app_env import FakeOpener, HttpStatus, main, models, token_response

app = main.app
db = main.db
API = "https://api.wildapricot.org/v2.1/Accounts/1/"


def make_event(description: str) -> models.Event:
    event = models.Event(
        title="Laser <cutting> 101",
        description=description,
        host_name="Sam <S>",
        host_email="sam@example.org",
        location="Laser room",
        start_date=datetime.date(2031, 7, 1),
        start_time=datetime.time(18, 0),
        duration=datetime.timedelta(hours=2),
        registration_limit=8,
        min_age=12,
        max_age=0,
    )
    event.prices = [
        models.Price(name="MakeICT Members", value=10.0, availability="Members", description=""),
        models.Price(
            name="Non-Members <guest>", value=20.0, availability="Everyone", description=""
        ),
        models.Price(name="Hidden", value=-1.0, availability="Everyone", description=""),
    ]
    event.authorizations = models.Authorization.query.filter_by(name="LaserCutter").all()
    event.platforms = models.Platform.query.filter_by(name="WildApricot").all()
    return event


class WildApricotPostingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = app.app_context()
        self.ctx.push()
        self.plugin = main.loaded_plugins["WildApricot"]

    def tearDown(self) -> None:
        db.session.rollback()
        self.ctx.pop()

    def _post(self, description: str):
        event = make_event(description)
        db.session.add(event)
        db.session.flush()
        opener = FakeOpener(
            [
                token_response(),
                [{"Id": 1}],
                555,  # created event id
                101,  # member registration type
                102,  # non-member registration type
                {"Id": 555, "AccessLevel": "Public", "Details": {"AccessControl": {}}},
                {"Id": 555, "ok": True},
            ]
        )
        self.plugin.api._opener = opener
        result = self.plugin.create_event(event)
        return result, opener

    def test_description_with_angle_brackets_is_posted_escaped(self) -> None:
        text = "Ages <12 need a parent & bring <safety glasses>.\nAsk: is 3 > 2?"
        result, opener = self._post(text)
        self.assertEqual(result, (555, "https://makeict.wildapricot.org/event-555", True))

        method, url, body = opener.requests[2]
        self.assertEqual((method, url), ("POST", API + "Events/"))
        html = body["Details"]["DescriptionHtml"]
        self.assertTrue(
            html.endswith(
                "Ages &lt;12 need a parent &amp; bring &lt;safety glasses&gt;.<br>Ask: is 3 &gt; 2?"
            ),
            html,
        )
        self.assertIn("<b>Host:</b> Sam &lt;S&gt;", html)
        self.assertIn("<b>Ages</b>: 12 and up", html)
        self.assertNotIn("<safety", html)
        # The JSON payload itself is valid and round-trips the escaped text.
        self.assertEqual(json.loads(json.dumps(body))["Details"]["DescriptionHtml"], html)
        self.assertEqual(body["Name"], "Laser <cutting> 101")
        self.assertEqual(body["StartDate"], "2031-07-01T23:00:00")
        self.assertEqual(body["EndDate"], "2031-07-02T01:00:00")
        self.assertEqual(body["RegistrationsLimit"], 8)
        self.assertEqual(body["Details"]["AccessControl"], {"AccessLevel": "Public"})

    def test_registration_types_and_access_control(self) -> None:
        _, opener = self._post("plain")
        member, guest = opener.requests[3][2], opener.requests[4][2]
        self.assertEqual(member["Availability"], "MembersOnly")
        self.assertEqual(member["AvailableForMembershipLevels"], [{"Id": "11"}, {"Id": "12"}])
        self.assertEqual(guest["Name"], "Non-Members <guest>")
        self.assertEqual(guest["Availability"], "Everyone")
        method, url, body = opener.requests[-1]
        self.assertEqual((method, url), ("PUT", API + "Events/555/"))
        self.assertEqual(body["Details"]["AccessControl"]["AvailableForGroups"], [{"Id": 416230}])
        self.assertEqual(len(opener.requests), 7)

    def test_group_labels(self) -> None:
        wa_plugin = __import__("plugins.WildApricot", fromlist=["group_labels"])
        contact = {"FieldValues": [{"FieldName": "Group participation", "Value": [{"Label": "A"}]}]}
        self.assertEqual(wa_plugin.group_labels(contact), ["A"])
        self.assertEqual(wa_plugin.group_labels({"FieldValues": []}), [])
        self.assertEqual(
            wa_plugin.group_labels(
                {"FieldValues": [{"FieldName": "Group participation", "Value": None}]}
            ),
            [],
        )


class WildApricotUpdateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = app.app_context()
        self.ctx.push()
        self.plugin = main.loaded_plugins["WildApricot"]
        self.event = make_event("Updated text")
        db.session.add(self.event)
        db.session.flush()
        self.event.add_external_event(
            "WildApricot", "555", "https://makeict.wildapricot.org/event-555"
        )
        db.session.flush()

    def tearDown(self) -> None:
        db.session.rollback()
        self.ctx.pop()

    def _use(self, responses):
        opener = FakeOpener([token_response(), [{"Id": 1}], *responses])
        self.plugin.api._opener = opener
        return opener

    def test_update_puts_the_event_and_syncs_registration_types(self) -> None:
        opener = self._use(
            [
                {"Id": 555},
                {
                    "Id": 555,
                    "Details": {
                        "RegistrationTypes": [
                            {"Id": 101, "Name": "MakeICT Members"},
                            {"Id": 109, "Name": "Retired type"},
                        ]
                    },
                },
                {"Id": 101},
                102,
                {},
                {"Id": 555, "AccessLevel": "Public", "Details": {"AccessControl": {}}},
                {"Id": 555},
            ]
        )

        result = self.plugin.update_event(self.event)

        self.assertEqual(result, ("555", "https://makeict.wildapricot.org/event-555"))
        calls = [(method, url.removeprefix(API)) for method, url, _ in opener.requests[2:]]
        self.assertEqual(
            calls,
            [
                ("PUT", "Events/555/"),
                ("GET", "Events/555/"),
                ("PUT", "EventRegistrationTypes/101/"),
                ("POST", "EventRegistrationTypes/"),
                ("DELETE", "EventRegistrationTypes/109/"),
                ("GET", "Events/555/"),
                ("PUT", "Events/555/"),
            ],
        )
        event_body = opener.requests[2][2]
        self.assertEqual(event_body["id"], "555")
        self.assertTrue(event_body["Details"]["DescriptionHtml"].endswith("Updated text"))
        member_type = opener.requests[4][2]
        self.assertEqual((member_type["Id"], member_type["Availability"]), (101, "MembersOnly"))
        self.assertEqual(opener.requests[5][2]["Name"], "Non-Members <guest>")

    def test_update_of_a_rejected_event_reports_it_missing(self) -> None:
        self._use([HttpStatus(400)])
        self.assertIs(self.plugin.update_event(self.event), False)
        self._use([HttpStatus(503)])
        with self.assertRaises(urllib.error.HTTPError):
            self.plugin.update_event(self.event)

    def test_delete_removes_the_linked_event(self) -> None:
        opener = self._use([{}])
        self.plugin.delete_event(self.event)
        self.assertEqual(opener.requests[-1][:2], ("DELETE", API + "Events/555/"))


class WildApricotUserTest(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = main.loaded_plugins["WildApricot"]
        self.original = self.plugin._client
        self.addCleanup(setattr, self.plugin, "_client", self.original)

    def _client_answers(self, responses):
        opener = FakeOpener(responses)

        def client_with_fake(with_credentials=False):
            api = self.original(with_credentials)
            api._opener = opener
            return api

        self.plugin._client = client_with_fake
        return opener

    def test_is_user_valid(self) -> None:
        self._client_answers([token_response()])
        self.assertTrue(self.plugin.is_user_valid("ada@example.org", "pw-from-form"))
        self._client_answers([HttpStatus(401)])
        self.assertFalse(self.plugin.is_user_valid("ada@example.org", "wrong"))
        self._client_answers([HttpStatus(500)])
        with self.assertLogs("plugins.WildApricot", "ERROR") as logs:
            self.assertFalse(self.plugin.is_user_valid("ada@example.org", "pw"))
        self.assertIn("HTTP 500", logs.output[0])

    def test_load_user_reports_http_errors(self) -> None:
        self._client_answers([HttpStatus(502)])
        with self.assertLogs("plugins.WildApricot", "WARNING") as logs:
            self.assertFalse(self.plugin.load_user("ada@example.org"))
        self.assertIn("HTTP 502", logs.output[0])


class OtherPlatformSummariesTest(unittest.TestCase):
    def test_discourse_and_google_payloads_escape_text(self) -> None:
        with app.app_context():
            event = make_event("a <b> c")
            google = main.loaded_plugins["GoogleCalendar"]._build_event(event)
            self.assertTrue(google["description"].endswith("a &lt;b&gt; c"))
            meetup = main.loaded_plugins["Meetup"]._build_event(event)
            self.assertTrue(meetup["description"].endswith("a &lt;b&gt; c"))
            self.assertEqual(meetup["duration"], "PT2H")
            db.session.rollback()


if __name__ == "__main__":
    unittest.main()
