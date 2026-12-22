"""Publish events to Wild Apricot and authenticate users against it."""

import logging
import urllib.error
from zoneinfo import ZoneInfo

import config
from .wildapricot_api import WaApiClient
from plugins import EventPlugin

logger = logging.getLogger(__name__)

DEFAULT_SITE_HOST = "makeict.wildapricot.org"
API_KEY_SETTING = "API Key"


def group_labels(contact):
    """Labels of the contact's 'Group participation' field."""
    for field in contact.get("FieldValues", []):
        if field.get("FieldName") == "Group participation":
            return [group["Label"] for group in field.get("Value") or []]
    return []


class WildApricotPlugin(EventPlugin):
    def __init__(self):
        super().__init__("WildApricot")

        self.options = [
            {"name": API_KEY_SETTING, "type": "text"},
            {"name": "Level IDs for members", "type": "text"},
            {"name": "Registration URL format", "type": "text"},
            {"name": "Use this as registration URL", "type": "yesno"},
            {"name": "Enable group-based authorizations", "type": "yesno"},
        ]
        self.api = self._client()

    def _api_key(self):
        return self.get_setting(API_KEY_SETTING)

    def _authenticate(self):
        self.api.authenticate_with_apikey(self._api_key())

    def _site_host(self):
        return self.get_setting("Site host", DEFAULT_SITE_HOST)

    def _client(self, with_credentials=False):
        if with_credentials:
            return WaApiClient(
                self.get_setting("Client ID"),
                self.get_setting("Client secret"),
                site_host=self._site_host(),
            )
        return WaApiClient(site_host=self._site_host())

    def _registration_url(self, wa_event_id):
        return f"https://{self._site_host()}/event-{wa_event_id}"

    def is_user_valid(self, username, password):
        try:
            return self._client(with_credentials=True).authenticate_contact(username, password)
        except urllib.error.HTTPError as err:
            logger.exception("Error validating user: HTTP %s", err.code)
            return False

    def get_oauth_url(self, redirect_uri, state=""):
        return self._client(with_credentials=True).oauth_url(redirect_uri, state)

    def authenticate_with_code(self, code, redirect_uri):
        api = self._client(with_credentials=True)
        api.authenticate_with_oauth_code(code, redirect_uri)
        return api.get_me()["Email"]

    def load_user(self, username):
        from auth import User

        api = self._client(with_credentials=True)
        try:
            api.authenticate_with_apikey(self._api_key())
            contact = api.get_contact_by_email(username)
        except urllib.error.HTTPError as err:
            logger.warning("HTTP %s while loading Wild Apricot user", err.code)
            return False

        user = User(username)
        user.id = contact["Id"]
        user.first_name = contact.get("FirstName", "")
        user.last_name = contact.get("LastName", "")
        user.groups = group_labels(contact)
        logger.debug("Authenticating %s with groups %s", username, user.groups)
        return user

    def _timezone(self):
        return ZoneInfo(self.get_general_setting("timezone") or "UTC")

    def _build_event(self, event, wa_id=None):
        timezone = self._timezone()
        event_data = {
            "Name": event.title,
            "StartDate": self.api.datetime_to_wa_date(
                event.start_datetime().replace(tzinfo=timezone)
            ),
            "EndDate": self.api.datetime_to_wa_date(event.end_datetime().replace(tzinfo=timezone)),
            "Location": event.location,
            "RegistrationsLimit": event.registration_limit
            if (event.registration_limit or 0) > 0
            else None,
            "RegistrationEnabled": True,
            "StartTimeSpecified": True,
            "EndTimeSpecified": True,
            "Details": {
                "DescriptionHtml": event.html_summary(omit=["reg", "price"]),
                "GuestRegistrationSettings": {"CreateContactMode": "CreateContactForAllGuests"},
                "PaymentMethod": "OnlineAndOffline",
                "SendEmailCopy": False,
                "WaitListBehaviour": "Disabled",
            },
            "Tags": [f"host_name:{event.host_name}", f"host_email:{event.host_email}"],
        }
        if not config.check_bool(self.get_setting("post as draft")):
            event_data["Details"]["AccessControl"] = {"AccessLevel": "Public"}
        if wa_id:
            event_data["id"] = wa_id
        return event_data

    def _build_rsvps(self, event, wa_id):
        member_levels = [
            {"Id": level.strip()}
            for level in self.get_setting("Level IDs for members").split(",")
            if level.strip()
        ]
        rsvp_types = []
        for rsvp_type in event.prices:
            if rsvp_type.value < 0:
                continue
            data = {
                "EventId": wa_id,
                "Name": rsvp_type.name,
                "BasePrice": str(rsvp_type.value),
                "Description": rsvp_type.description,
                "IsEnabled": True,
                "GuestRegistrationPolicy": "Disabled",
                "MultipleRegistrationAllowed": False,
                "WaitlistBehaviour": "Disabled",
                "UnavailabilityPolicy": "Show",
            }
            if rsvp_type.availability == "Members":
                data["Availability"] = "MembersOnly"
                data["AvailableForMembershipLevels"] = list(member_levels)
            else:
                data["Availability"] = "Everyone"
            rsvp_types.append(data)
        return rsvp_types

    def _restrict_to_authorizations(self, event, wa_event_id):
        auth_ids = [auth.wa_group_id for auth in event.authorizations]
        if auth_ids:
            logger.debug("Adding auth group requirements")
            self.api.set_event_access_control(
                int(wa_event_id),
                restricted=True,
                any_level=False,
                any_group=False,
                group_ids=auth_ids,
                level_ids=[],
            )

    def create_event(self, event):
        self._authenticate()
        event_id = self.api.execute_request("Events", self._build_event(event))
        for rsvp in self._build_rsvps(event, event_id):
            logger.debug("Adding registration type: %s", rsvp["Name"])
            self.api.execute_request("EventRegistrationTypes", rsvp)
        self._restrict_to_authorizations(event, event_id)
        return (event_id, self._registration_url(event_id), True)

    def _sync_registration_types(self, event, wa_event_id):
        wa_event = self.api.get_event_by_id(wa_event_id)
        current = list(wa_event["Details"]["RegistrationTypes"])
        current_by_name = {t["Name"]: t for t in current}
        wanted = self._build_rsvps(event, wa_event_id)
        wanted_names = {t["Name"] for t in wanted}

        for rtype in wanted:
            existing = current_by_name.get(rtype["Name"])
            if existing is None:
                logger.debug("Adding registration type: %s", rtype["Name"])
                self.api.execute_request("EventRegistrationTypes", rtype)
            else:
                logger.debug("Updating registration type: %s", rtype["Name"])
                rtype["Id"] = existing["Id"]
                self.api.execute_request(
                    f"EventRegistrationTypes/{rtype['Id']}", rtype, method="PUT"
                )

        for rtype in current:
            if rtype["Name"] not in wanted_names:
                self.api.execute_request(f"EventRegistrationTypes/{rtype['Id']}", method="DELETE")

    def update_event(self, event):
        self._authenticate()
        wa_event_id = None
        for ext in event.external_events:
            if ext.platform_name() == self.name:
                wa_event_id = ext.ext_event_id
        logger.debug("Updating Wild Apricot event %s", wa_event_id)
        try:
            self.api.execute_request(
                f"Events/{wa_event_id}", self._build_event(event, wa_event_id), method="PUT"
            )
        except urllib.error.HTTPError as err:
            if err.code == 400:
                return False
            raise
        self._sync_registration_types(event, wa_event_id)
        self._restrict_to_authorizations(event, wa_event_id)
        return (wa_event_id, self._registration_url(wa_event_id))

    def delete_event(self, event):
        self._authenticate()
        wa_event_id = event.get_external_event_by_platform_name(self.name).ext_event_id
        self.api.delete_event(wa_event_id)


def load():
    return WildApricotPlugin()
