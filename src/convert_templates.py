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

            self.event_type = EventType._class
            self.title = data.get("title", "")
            self.description = data.get("description", "")
            self.host_email = data.get("instructorEmail", "")
            self.host_name = data.get("instructorName", "")
            self.location = data.get("location", "")
            self.registration_limit = data.get("registrationLimit", "")

            start = data.get("startTime", "")
            stop = data.get("stopTime", "")
            if not (self.is_not_blank(start) and self.is_not_blank(stop)):
                raise ValueError(f"{path}: startTime and stopTime are required")
            self.start_time = parse(start, fuzzy=True)
            self.end_time = parse(stop, fuzzy=True)

            self.duration = self.end_time - self.start_time
            self.start_time = self.start_time.time()

            self.min_age = data.get("minimumAge", 0)
            self.max_age = data.get("maximumAge", 0)
            self.event_type = EventType._class
            self.image_file = "default.jpg"

            # linked tables
            self.price_list = data.get("prices", [])

            taglist = data.get("tags", [])

            self.req_auths = []
            self.calendar_resources = []

            for tags in taglist:
                if tags == "Required auth's":
                    self.req_auths = taglist[tags]
                elif tags == "Resources":
                    for r in taglist[tags]:
                        if r[0:11] == "Makerspace ":
                            r = r[11:]
                        self.calendar_resources.append(r)

            self.platforms = Platform.query.all()
            self.authorizations = [
                Authorization.query.filter_by(name=auth).first() for auth in self.req_auths
            ]
            self.resources = []
            for res in self.calendar_resources:
                if res == "Classroom":
                    res = "Classroom 3"
                db_res = Resource.query.filter_by(name=res).first()
                if db_res:
                    self.resources.append(db_res)
            self.prices = [
                Price(
                    name=price["name"],
                    description=price["description"],
                    value=price["price"],
                    availability=price["availability"][0] if price["availability"] else "",
                )
                for price in self.price_list
            ]
            self.tags = [Tag.query.filter_by(name=path.split("/")[-2]).first()]
            if not self.tags[0]:
                self.tags = [Tag(name=path.split("/")[-2])]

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
