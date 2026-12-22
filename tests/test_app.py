"""Flask app smoke tests through the test client."""

import datetime
import io
import re
import unittest
import urllib.parse

from app_env import FakeOpener, main, models, token_response

app = main.app
db = main.db


def csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', html)
    if match is None:
        match = re.search(r"token.value = '([^']+)'", html)
    if match is None:
        raise AssertionError("no CSRF token in page")
    return match.group(1)


class AnonymousPagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()

    def test_public_pages(self) -> None:
        for path in ("/", "/home", "/calendar", "/events"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_calendar_data(self) -> None:
        resp = self.client.get("/calendardata?start=2020-01-01&end=2030-01-01T00:00:00-06:00")
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.get_json(), list)
        for query in ("", "?start=yesterday&end=2030-01-01", "?start=2020-01-01&end=" + "9" * 80):
            with self.subTest(query=query):
                self.assertEqual(self.client.get("/calendardata" + query).status_code, 400)

    def test_protected_pages_redirect_to_login(self) -> None:
        for path in ("/create_event", "/create_event/1", "/event/1", "/sync_all", "/sync/1"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(resp.headers["Location"].endswith("/login"))

    def test_delete_requires_post_and_csrf(self) -> None:
        self.assertEqual(self.client.get("/delete/1").status_code, 405)
        self.assertEqual(self.client.post("/delete/1").status_code, 400)

    def test_login_redirects_to_wild_apricot_with_state(self) -> None:
        resp = self.client.get("/login")
        self.assertEqual(resp.status_code, 302)
        target = urllib.parse.urlsplit(resp.headers["Location"])
        self.assertEqual(target.netloc, "makeict.wildapricot.org")
        query = urllib.parse.parse_qs(target.query)
        self.assertEqual(query["redirect_uri"], ["https://events.example.org/oauth_redirect"])
        self.assertGreaterEqual(len(query["state"][0]), 32)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess["wa_oauth_state"], query["state"][0])

    def test_oauth_redirect_rejects_bad_state(self) -> None:
        self.assertEqual(self.client.get("/oauth_redirect?code=x").status_code, 400)
        self.client.get("/login")
        self.assertEqual(self.client.get("/oauth_redirect?code=x&state=wrong").status_code, 400)

    def test_oauth_redirect_requires_code(self) -> None:
        login = self.client.get("/login")
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(login.headers["Location"]).query)
        resp = self.client.get(f"/oauth_redirect?state={state['state'][0]}")
        self.assertEqual(resp.status_code, 400)

    def test_unknown_event_is_404(self) -> None:
        app.config["LOGIN_DISABLED"] = True
        try:
            self.assertEqual(self.client.get("/event/99999").status_code, 404)
            self.assertEqual(self.client.get("/event/abc").status_code, 404)
            self.assertEqual(self.client.get("/create_event/4242").status_code, 404)
        finally:
            app.config["LOGIN_DISABLED"] = False

    def test_event_image_is_confined_to_upload_dir(self) -> None:
        self.assertEqual(self.client.get("/event_images/../settings.ini").status_code, 404)
        self.assertEqual(self.client.get("/event_images/missing.png").status_code, 404)


class OAuthLoginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = app.test_client()
        self.plugin = main.loaded_plugins["WildApricot"]

    def _login_with(self, contact_groups):
        login = self.client.get("/login")
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(login.headers["Location"]).query)
        contact = {
            "Id": 7,
            "FirstName": "Ada",
            "LastName": "L",
            "FieldValues": [
                {
                    "FieldName": "Group participation",
                    "Value": [{"Label": g} for g in contact_groups],
                }
            ],
        }
        responses = [
            token_response(),
            [{"Id": 1}],
            {"Email": "ada@example.org", "Id": 7},
            token_response(),
            [{"Id": 1}],
            {"Contacts": [contact]},
        ]
        opener = FakeOpener(responses)
        original = self.plugin._client

        def client_with_fake(with_credentials=False):
            api = original(with_credentials)
            api._opener = opener
            return api

        self.plugin._client = client_with_fake
        try:
            resp = self.client.get(f"/oauth_redirect?code=abc&state={state['state'][0]}")
        finally:
            self.plugin._client = original
        return resp, opener

    def test_member_of_authorized_group_logs_in(self) -> None:
        resp, opener = self._login_with(["Board"])
        self.assertEqual(resp.status_code, 302)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess.get("_user_id"), "7")
        email_filter = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.requests[-1][1]).query)
        self.assertEqual(email_filter["$filter"], ["email eq ada@example.org"])

    def test_other_groups_are_refused(self) -> None:
        resp, _ = self._login_with(["Volunteers"])
        self.assertEqual(resp.status_code, 302)
        with self.client.session_transaction() as sess:
            self.assertNotIn("_user_id", sess)


class CreateEventFlowTest(unittest.TestCase):
    """Create an event whose description contains angle brackets (#80).

    The test database has no Tag rows, which used to crash event creation with
    "Can't flush None value found in collection Event.tags".
    """

    DESCRIPTION = "Kids <12 need a parent.\nBring <your own> glasses & https://makeict.org/faq"

    def setUp(self) -> None:
        app.config["LOGIN_DISABLED"] = True
        self.client = app.test_client()

    def tearDown(self) -> None:
        app.config["LOGIN_DISABLED"] = False

    def _form(self, page_html: str, **overrides) -> dict:
        start = datetime.date.today() + datetime.timedelta(days=30)
        form = {
            "csrf_token": csrf_token(page_html),
            "ts_indicator": "",
            "save_template": "false",
            "eventType": "_class",
            "eventStatus": "approved",
            "eventTitle": "Intro <to> welding",
            "hostName": "Pat <Host>",
            "hostEmail": "pat@example.org",
            "eventLocation": "Shop",
            "eventDescription": self.DESCRIPTION,
            "registrationLimit": "5",
            "eventDate": start.isoformat(),
            "starttime": "18:30",
            "duration": "2",
            "memberPrice": "10",
            "nonMemberPrice": "",
            "platforms": ["WildApricot"],
        }
        form.update(overrides)
        return form

    def test_create_event_and_show_escaped_summary(self) -> None:
        page = self.client.get("/create_event/1")
        self.assertEqual(page.status_code, 200)
        resp = self.client.post("/create_event/1", data=self._form(page.get_data(as_text=True)))
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:2000])
        with app.app_context():
            event = models.Event.query.filter_by(title="Intro <to> welding").one()
            self.assertEqual(event.description, self.DESCRIPTION)
            summary = event.html_summary()
            self.assertIn(
                "Kids &lt;12 need a parent.<br>Bring &lt;your own&gt; glasses &amp; ", summary
            )
            self.assertIn('<a href="https://makeict.org/faq">', summary)
            self.assertIn("<b>Host:</b> Pat &lt;Host&gt;", summary)
            self.assertIn("<b>Price:</b> MakeICT Members - $10.00", summary)
            event_id = event.id

        events_page = self.client.get("/events").get_data(as_text=True)
        self.assertNotIn("<your own>", events_page)
        self.assertNotIn("Pat <Host>", events_page)

        edit = self.client.get(f"/event/{event_id}")
        self.assertEqual(edit.status_code, 200)
        self.assertIn("Bring &lt;your own&gt; glasses", edit.get_data(as_text=True))

        token = csrf_token(events_page)
        resp = self.client.post(f"/delete/{event_id}", data={"csrf_token": token})
        self.assertEqual(resp.status_code, 302)

    def test_picture_upload(self) -> None:
        page = self.client.get("/create_event/1").get_data(as_text=True)
        good = self._form(page, eventTitle="With picture")
        good["image_file"] = (io.BytesIO(b"\x89PNG\r\n\x1a\n...."), "flyer.png")
        resp = self.client.post("/create_event/1", data=good, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/event_images/flyer.png").status_code, 200)
        self.assertEqual(
            self.client.get("/event_images/flyer.png").headers["X-Content-Type-Options"], "nosniff"
        )

        page = self.client.get("/create_event/1").get_data(as_text=True)
        bad = self._form(page, eventTitle="Fake picture")
        bad["image_file"] = (io.BytesIO(b"<script>alert(1)</script>"), "fake.png")
        resp = self.client.post("/create_event/1", data=bad, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("does not match its picture type", resp.get_data(as_text=True))
        with app.app_context():
            self.assertIsNone(models.Event.query.filter_by(title="Fake picture").first())

    def test_past_events_are_rejected(self) -> None:
        page = self.client.get("/create_event/1").get_data(as_text=True)
        past = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        resp = self.client.post("/create_event/1", data=self._form(page, eventDate=past))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("start of event must be in the future", resp.get_data(as_text=True))

    def test_overlong_description_is_rejected(self) -> None:
        page = self.client.get("/create_event/1").get_data(as_text=True)
        resp = self.client.post(
            "/create_event/1", data=self._form(page, eventDescription="x" * 4001)
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Event failed to post", resp.get_data(as_text=True))

    def test_save_template_copy_and_delete(self) -> None:
        page = self.client.get("/create_event/1").get_data(as_text=True)
        resp = self.client.post(
            "/create_event/1",
            data=self._form(
                page, ts_indicator="save_copy_template", save_template="true", eventTitle="Tmpl <x>"
            ),
        )
        self.assertEqual(resp.status_code, 302)
        new_id = int(resp.headers["Location"].rsplit("/", 1)[1])
        self.assertNotEqual(new_id, 1)
        page = self.client.get(f"/create_event/{new_id}").get_data(as_text=True)
        resp = self.client.post(
            f"/create_event/{new_id}",
            data={"csrf_token": csrf_token(page), "ts_indicator": "delete_template"},
        )
        self.assertEqual(resp.status_code, 302)
        with app.app_context():
            self.assertIsNone(db.session.get(models.EventTemplate, new_id))

    def test_default_template_is_recreated(self) -> None:
        with app.app_context():
            db.session.delete(db.session.get(models.EventTemplate, 1))
            db.session.commit()
        self.assertEqual(self.client.get("/create_event/1").status_code, 200)
        self.assertEqual(self.client.get("/create_event").status_code, 302)


if __name__ == "__main__":
    unittest.main()
