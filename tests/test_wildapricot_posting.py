"""What actually gets sent to Wild Apricot for an event (#80 regression)."""

import datetime
import json
import unittest

from app_env import FakeOpener, main, models, token_response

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
