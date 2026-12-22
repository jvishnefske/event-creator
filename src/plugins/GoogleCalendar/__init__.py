"""Add events to a Google Calendar, booking room resources."""

import json
import logging

from googleapiclient import discovery
from googleapiclient.errors import HttpError


def load():
    from plugins import EventPlugin, GoogleApps

    class GoogleCalendarPlugin(GoogleApps.GoogleAppsPlugin, EventPlugin):
        def __init__(self):
            super().__init__("GoogleCalendar")

            self.options = [
                {
                    # @TODO: Allow user to specify multiple google calendar ID's
                    "name": "Calendar ID",
                    "type": "text",
                },
                {
                    "name": "Resources",
                    "type": "text",
                },
            ]
            self.resource_objects = []
            resource_json = self.get_setting("Resources", "")
            if resource_json:
                logging.debug("Loading resources from settings")
                self._set_resource_objects(json.loads(resource_json))

        def _set_resource_objects(self, objs):
            self.resource_objects = objs

        def refresh_resources(self):
            def credentials_received(credentials):
                logging.debug("Downloading resources")
                creds = GoogleApps.get_credentials()
                service = discovery.build("admin", "directory_v1", credentials=creds)

                response = service.resources().calendars().list(customer="my_customer").execute()
                self.save_setting("Resources", json.dumps(response["items"]))
                self._set_resource_objects(response["items"])

            GoogleApps.get_credentials(credentials_received)

        def _build_event(self, event):
            timezone = self.get_general_setting("timezone")
            description = event.html_summary(omit=["time"])

            selectedResources = []
            for resourceTag in [res.name for res in event.resources]:
                for resource in self.resource_objects:
                    if resourceTag == resource["resourceName"]:
                        selectedResources.append({"email": resource["resourceEmail"]})
                        break

            event_data = {
                "summary": event.title,
                "location": event.location,
                "description": description,
                "start": {"dateTime": event.start_datetime().isoformat(), "timeZone": timezone},
                "end": {"dateTime": event.end_datetime().isoformat(), "timeZone": timezone},
                "attendees": selectedResources,
            }

            return event_data

        def create_event(self, event):
            eventData = self._build_event(event)

            creds = GoogleApps.get_credentials()
            service = discovery.build("calendar", "v3", credentials=creds)

            cal_event = (
                service.events()
                .insert(calendarId=self.get_setting("Calendar ID", "primary"), body=eventData)
                .execute()
            )

            return (cal_event["id"], cal_event["htmlLink"])

        def update_event(self, event):
            eventData = self._build_event(event)

            creds = GoogleApps.get_credentials()
            service = discovery.build("calendar", "v3", credentials=creds)

            event_id = next(
                item.ext_event_id
                for item in event.external_events
                if item.platform_name() == self.name
            )

            cal_event = service.events().update(
                calendarId=self.get_setting("Calendar ID", "primary"),
                eventId=event_id,
                body=eventData,
            )

            try:
                result = cal_event.execute()
            except HttpError as err:
                if err.resp.status == 403:
                    return False
                else:
                    raise
            return (result["id"], result["htmlLink"])

        def delete_event(self, event):
            creds = GoogleApps.get_credentials()
            service = discovery.build("calendar", "v3", credentials=creds)
            event_id = event.get_external_event_by_platform_name(self.name).ext_event_id

            call = service.events().delete(
                calendarId=self.get_setting("Calendar ID", "primary"),
                eventId=event_id,
            )
            call.execute()

    return GoogleCalendarPlugin()
