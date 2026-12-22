"""Publish events to a Meetup group through Meetup's GraphQL API."""

import json
import logging
from datetime import timedelta
from time import time
from zoneinfo import ZoneInfo

from gql import Client, gql
from gql.transport.requests import RequestsHTTPTransport
from requests_oauthlib import OAuth2Session

import config
from plugins import EventPlugin

logger = logging.getLogger(__name__)


def iso_duration(delta: timedelta) -> str:
    """ISO 8601 duration such as ``PT1H30M`` for a non-negative timedelta."""
    total = int(delta.total_seconds())
    if total < 0:
        raise ValueError("duration must not be negative")
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    date_part = f"{days}D" if days else ""
    time_part = "".join(
        f"{value}{unit}" for value, unit in ((hours, "H"), (minutes, "M"), (seconds, "S")) if value
    )
    if not date_part and not time_part:
        return "PT0S"
    return f"P{date_part}" + (f"T{time_part}" if time_part else "")


class MeetupPlugin(EventPlugin):
    oauth = None
    token = None
    client_id = None
    client_secret = None

    redirect_uri = None
    base_url = "https://secure.meetup.com/oauth2"
    token_url = base_url + "/access"
    auth_url = base_url + "/authorize"
    gql_url = "https://api.meetup.com/gql"

    def __init__(self):
        super().__init__("Meetup")
        self.client_id = self.get_setting("client id")
        self.client_secret = self.get_setting("client secret")
        self.redirect_uri = self.get_setting("redirect uri")

        self.options = [
            {
                "name": "API Key",
                "type": "text",
            },
            {
                "name": "Group name",
                "type": "text",
            },
            {
                "name": "Venue ID",
                "type": "text",
            },
            {
                "name": "Use this as registration URL",
                "type": "yesno",
            },
            {
                "name": "Title prepend",
                "type": "text",
            },
            {
                "name": "Title append",
                "type": "text",
            },
            {
                "name": "Allow RSVP",
                "type": "yesno",
            },
            {
                "name": "Post as draft",
                "type": "yesno",
            },
        ]
        # @TODO: Download venue list and add them to the location dropdown in the UI

    def token_saver(self, token):
        logger.info("Saving refreshed Meetup token")
        config.save("plugin-Meetup", "token", json.dumps(token))
        self.token = token

    def authenticate_oauth(self):
        extra = {"client_id": self.client_id, "client_secret": self.client_secret}

        self.token = config.settings.get("plugin-Meetup", "token")
        if self.token:
            self.token = json.loads(self.token)
            self.oauth = OAuth2Session(
                self.client_id,
                auto_refresh_url=self.token_url,
                redirect_uri=self.redirect_uri,
                auto_refresh_kwargs=extra,
                token_updater=self.token_saver,
                token=self.token,
            )
        else:
            self.oauth = OAuth2Session(
                self.client_id,
                auto_refresh_url=self.token_url,
                redirect_uri=self.redirect_uri,
                auto_refresh_kwargs=extra,
                token_updater=self.token_saver,
            )
            authorization_url, _state = self.oauth.authorization_url(self.auth_url)
            print(f"Please go to {authorization_url} and authorize access.")
            authorization_response = input("Enter the full callback URL: ")

            self.token = self.oauth.fetch_token(
                self.token_url,
                authorization_response=authorization_response,
                include_client_id=True,
                client_secret=self.client_secret,
            )
            self.token_saver(self.token)

        if self.token["expires_at"] < time() + 60:
            new_token = self.oauth.refresh_token(self.token_url, **extra)
            self.token_saver(new_token)

    def _call(self, query, variables):
        self.authenticate_oauth()

        headers = {
            "Authorization": "Bearer " + self.token["access_token"],
            "Content-Type": "application/json",
        }

        # Select your transport with a defined url endpoint
        transport = RequestsHTTPTransport(url=self.gql_url, headers=headers)

        # Create a GraphQL client using the defined transport
        client = Client(transport=transport, fetch_schema_from_transport=False)

        result = client.execute(gql(query), variable_values=variables)

        return result

    def _build_event(self, event):
        timezone = ZoneInfo(self.get_general_setting("timezone") or "UTC")

        title = event.title
        description = event.html_summary(omit=["time"])

        if config.check_bool(self.get_setting("post as draft")):
            publish_status = "DRAFT"
        else:
            publish_status = "PUBLISHED"

        meetup_details = {
            "groupUrlname": self.get_setting("group name"),
            "title": title,
            "description": description,
            "startDateTime": event.start_datetime()
            .replace(tzinfo=timezone)
            .strftime("%Y-%m-%dT%H:%M"),
            "duration": iso_duration(event.end_datetime() - event.start_datetime()),
            "venueId": self.get_setting("Venue ID"),
            "publishStatus": publish_status,
        }
        if event.registration_url():
            meetup_details["question"] = (
                "This event requires external registration. Please follow "
                "the link in the event description to register for this class. "
                "Registering on Meetup does not reserve your spot for this event."
            )

        return meetup_details

    def create_event(self, event):
        event_data = self._build_event(event)
        query = """
        mutation($input: CreateEventInput!) {
          create_event(input: $input) {
            event {
              id
              eventUrl
            }
            errors {
              message
              code
              field
            }
          }
        }
        """

        variables = {"input": {**event_data}}

        result = self._call(query, variables)
        event_info = result["createEvent"]["event"]
        return (event_info["id"].split("!")[0], event_info["eventUrl"])

    def update_event(self, event):
        event_data = self._build_event(event)
        meetup_id = event.get_external_event_by_platform_name("Meetup").ext_event_id
        event_data["eventId"] = meetup_id.split("!")[0]
        event_data.pop("groupUrlname")

        query = """
        mutation($input: EditEventInput!) {
          editEvent(input: $input) {
            event {
              id
              eventUrl
            }
            errors {
              message
              code
              field
            }
          }
        }
        """

        variables = {"input": {**event_data}}

        result = self._call(query, variables)

        event_info = result["editEvent"]["event"]
        return (event_info["id"], event_info["eventUrl"])

    def delete_event(self, event):
        meetup_id = event.get_external_event_by_platform_name("Meetup").ext_event_id.split("!")[0]

        query = """
        mutation($input: DeleteEventInput!) {
          delete_event(input: $input) {
            success
            errors {
              message
              code
              field
            }
          }
        }
        """

        variables = {"input": {"eventId": meetup_id}}

        result = self._call(query, variables)
        if not result["deleteEvent"]["success"]:
            logger.warning("Meetup event %s was not deleted (already deleted?)", meetup_id)


def load():
    return MeetupPlugin()
