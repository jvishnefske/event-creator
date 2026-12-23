"""Add events to a Google Calendar, booking room resources."""

import json
import logging

from googleapiclient import discovery
from googleapiclient.errors import HttpError

CALENDAR_ID = "Calendar ID"
RESOURCES = "Resources"
DEFAULT_CALENDAR = "primary"


def resource_attendees(resource_names, resource_objects):
    """Attendee entries booking the named Google calendar resources (rooms)."""
    emails = {}
    for resource in resource_objects:
        emails.setdefault(resource["resourceName"], resource["resourceEmail"])
    return [{"email": emails[name]} for name in resource_names if name in emails]


def calendar_service():
    from plugins import GoogleApps

    return discovery.build("calendar", "v3", credentials=GoogleApps.get_credentials())


def load():
    from plugins import EventPlugin, GoogleApps

    class GoogleCalendarPlugin(GoogleApps.GoogleAppsPlugin, EventPlugin):
        def __init__(self):
            super().__init__("GoogleCalendar")

            self.options = [
                {
                    # @TODO: Allow user to specify multiple google calendar ID's
                    "name": CALENDAR_ID,
                    "type": "text",
                },
                {
                    "name": RESOURCES,
                    "type": "text",
                },
            ]
            self.resource_objects = []
            resource_json = self.get_setting(RESOURCES, "")
            if resource_json:
                logging.debug("Loading resources from settings")
                self._set_resource_objects(json.loads(resource_json))

        def _calendar_id(self):
            return self.get_setting(CALENDAR_ID, DEFAULT_CALENDAR)

        def _set_resource_objects(self, objs):
            self.resource_objects = objs

        def refresh_resources(self):
            def credentials_received(credentials):
                logging.debug("Downloading resources")
                creds = GoogleApps.get_credentials()
                service = discovery.build("admin", "directory_v1", credentials=creds)

                response = service.resources().calendars().list(customer="my_customer").execute()
                self.save_setting(RESOURCES, json.dumps(response["items"]))
                self._set_resource_objects(response["items"])

            GoogleApps.get_credentials(credentials_received)

        def _build_event(self, event):
            timezone = self.get_general_setting("timezone")
            description = event.html_summary(omit=["time"])

            attendees = resource_attendees(
                [res.name for res in event.resources], self.resource_objects
            )

            event_data = {
                "summary": event.title,
                "location": event.location,
                "description": description,
                "start": {"dateTime": event.start_datetime().isoformat(), "timeZone": timezone},
                "end": {"dateTime": event.end_datetime().isoformat(), "timeZone": timezone},
                "attendees": attendees,
            }

            return event_data

        def create_event(self, event):
            event_data = self._build_event(event)
            service = calendar_service()

            cal_event = (
                service.events().insert(calendarId=self._calendar_id(), body=event_data).execute()
            )

            return (cal_event["id"], cal_event["htmlLink"])

        def update_event(self, event):
            event_data = self._build_event(event)
            service = calendar_service()

            event_id = next(
                item.ext_event_id
                for item in event.external_events
                if item.platform_name() == self.name
            )

            cal_event = service.events().update(
                calendarId=self._calendar_id(),
                eventId=event_id,
                body=event_data,
            )

            try:
                result = cal_event.execute()
            except HttpError as err:
                if err.resp.status == 403:
                    return False
                raise
            return (result["id"], result["htmlLink"])

        def delete_event(self, event):
            service = calendar_service()
            event_id = event.get_external_event_by_platform_name(self.name).ext_event_id

            call = service.events().delete(
                calendarId=self._calendar_id(),
                eventId=event_id,
            )
            call.execute()

    return GoogleCalendarPlugin()
