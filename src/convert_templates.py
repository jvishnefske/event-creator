"""One-off import of v2 desktop-app JSON templates into the database.

Usage, from this directory: ``python convert_templates.py [EventTemplates/]``
"""

import contextlib
import json
import os
import sys
from datetime import datetime

from dateutil.parser import parse

from main import app, db
from models import Authorization, EventTemplate, EventType, Platform, Price, Resource, Tag

# v2 resource names that were renamed in the database.
RESOURCE_RENAMES = {"Classroom": "Classroom 3"}


class JsonTemplate:
    """An event template in the v2 desktop app's JSON format."""

    fields_names = [
        "title",
        "host_name",
        "host_email",
        "location",
        "description",
        "registration_limit",
        "start_time",
        "duration",
        "min_age",
        "max_age",
        "event_type",
        "image_file",
        "platforms",
        "authorizations",
        "resources",
        "prices",
        "tags",
    ]

    def __init__(self, path):
        self.path = path
        self.populate_template(path)

    @staticmethod
    def is_not_blank(value):
        return bool(value and value.strip())

    def populate_template(self, path):
        with open(path, encoding="utf-8") as json_file:
            data = json.load(json_file)

        self.title = data.get("title", "")
        self.description = data.get("description", "")
        self.host_email = data.get("instructorEmail", "")
        self.host_name = data.get("instructorName", "")
        self.location = data.get("location", "")
        self.registration_limit = data.get("registrationLimit", "")
        self._read_times(data, path)
        self.min_age = data.get("minimumAge", 0)
        self.max_age = data.get("maximumAge", 0)
        self.event_type = EventType._class
        self.image_file = "default.jpg"

        # linked tables
        self.price_list = data.get("prices", [])
        self._read_tags(data.get("tags", []))
        self.platforms = Platform.query.all()
        self.authorizations = [
            Authorization.query.filter_by(name=auth).first() for auth in self.req_auths
        ]
        self.resources = self._lookup_resources(self.calendar_resources)
        self.prices = [self._make_price(price) for price in self.price_list]
        folder = path.split("/")[-2]
        self.tags = [Tag.query.filter_by(name=folder).first() or Tag(name=folder)]

    def _read_times(self, data, path):
        start = data.get("startTime", "")
        stop = data.get("stopTime", "")
        if not (self.is_not_blank(start) and self.is_not_blank(stop)):
            raise ValueError(f"{path}: startTime and stopTime are required")
        start_time = parse(start, fuzzy=True)
        self.end_time = parse(stop, fuzzy=True)
        self.duration = self.end_time - start_time
        self.start_time = start_time.time()

    def _read_tags(self, taglist):
        self.req_auths = []
        self.calendar_resources = []
        for tag in taglist:
            if tag == "Required auth's":
                self.req_auths = taglist[tag]
            elif tag == "Resources":
                self.calendar_resources.extend(
                    name.removeprefix("Makerspace ") for name in taglist[tag]
                )

    @staticmethod
    def _lookup_resources(names):
        resources = []
        for name in names:
            db_res = Resource.query.filter_by(name=RESOURCE_RENAMES.get(name, name)).first()
            if db_res:
                resources.append(db_res)
        return resources

    @staticmethod
    def _make_price(price):
        return Price(
            name=price["name"],
            description=price["description"],
            value=price["price"],
            availability=price["availability"][0] if price["availability"] else "",
        )

    def print_template(self):
        for field in self.fields_names:
            if hasattr(self, field):
                print(f"{field}: {getattr(self, field)}")

    def convert_template(self):
        db_template = EventTemplate()
        for field in self.fields_names:
            with contextlib.suppress(AttributeError, TypeError):
                setattr(db_template, field, getattr(self, field))
        db_template.created_date = datetime.fromtimestamp(os.path.getctime(self.path))
        db_template.modified_date = datetime.fromtimestamp(os.path.getmtime(self.path))
        if db_template.title:
            db.session.add(db_template)
            db.session.commit()


def main(basepath="./EventTemplates/"):
    count = 0
    with app.app_context():
        for root, _dirs, files in os.walk(basepath):
            for file in files:
                count += 1
                try:
                    template = JsonTemplate(os.path.join(root, file))
                except (ValueError, KeyError, TypeError) as err:
                    print(f"skipping {file}: {err}")
                    continue
                template.convert_template()
                template.print_template()
                print("\n\n")
        print(len(EventTemplate.query.all()), count)


if __name__ == "__main__":
    main(*sys.argv[1:2])
