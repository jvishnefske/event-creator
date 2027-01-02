"""Database models for events, templates and the things they link to."""

import enum
import itertools
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import declared_attr

from html_text import esc, link, text_to_html
from main import db


def utcnow():
    """Naive UTC timestamp, matching the existing DateTime columns."""
    return datetime.now(UTC).replace(tzinfo=None)


class BaseModel(db.Model):
    """
    A base for all database models to implement common requirements.
    """

    __abstract__ = True

    id = db.Column(db.Integer, primary_key=True)
    created_date = db.Column(db.DateTime, default=db.func.current_timestamp())
    modified_date = db.Column(
        db.DateTime, default=db.func.current_timestamp(), onupdate=db.func.current_timestamp()
    )

    def update(self):
        self.modified_date = utcnow()
        db.session.add(self)
        db.session.commit()


class SpecialBase(BaseModel):
    __abstract__ = True

    name = db.Column(db.String(40), nullable=False)

    @property
    def all_owners(self):
        return list(
            itertools.chain(
                *[getattr(self, attr) for attr in [a for a in dir(self) if a.endswith("_parents")]]
            )
        )


class Tag(SpecialBase):
    __tablename__ = "tag"

    parent_id = db.Column(db.Integer, db.ForeignKey("tag.id"), nullable=True, unique=False)
    children = db.relationship("Tag", lazy=True)

    def __repr__(self):
        return f"Tag('{self.name}')"


class Authorization(SpecialBase):
    __tablename__ = "authorization"

    wa_group_id = db.Column(db.Integer, nullable=False, unique=True)

    def __repr__(self):
        return f"Authorization('{self.name}': '{self.wa_group_id}')"


class Resource(SpecialBase):
    email = db.Column(db.String(200), unique=False, nullable=True)
    capacity = db.Column(db.Integer, unique=False, nullable=True)

    def __repr__(self):
        return f"Resource('{self.name}')"


class Price(SpecialBase):
    value = db.Column(db.Float(), nullable=False)
    description = db.Column(db.String(40), nullable=True)
    availability = db.Column(db.String(30), nullable=False)

    def __repr__(self):
        return f"Price('{self.name}': '{self.value}', '{self.availability}')"


class Platform(SpecialBase):
    def __repr__(self):
        return f"Platform('{self.name}')"


class ExternalEvent(BaseModel):
    primary_event = db.Column(db.Boolean, default=False)
    platform_id = db.Column(db.Integer, db.ForeignKey("platform.id"))
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"))
    ext_event_id = db.Column(db.String(100))
    ext_event_url = db.Column(db.String(300))
    has_registration = db.Column(db.Boolean, default=False)

    sync_date = db.Column(db.DateTime, nullable=True, default=None)

    def update_sync_date(self):
        self.sync_date = utcnow()
        db.session.add(self)
        db.session.commit()

    def platform_name(self):
        return db.session.get(Platform, self.platform_id).name


class EventStatus(enum.Enum):
    draft = 1
    submitted = 2
    approved = 3
    rejected = 4
    cancelled = 5
    deleted = 6


class EventType(enum.Enum):
    event = 0
    _class = 1
    reservation = 2


class BaseEventTemplate(BaseModel):
    __abstract__ = True

    event_type = db.Column(db.Enum(EventType), nullable=False, default=EventType._class)

    title = db.Column(db.String(100), unique=False, nullable=False)
    description = db.Column(db.String(4000), nullable=False)
    host_email = db.Column(db.String(120), unique=False, nullable=True)
    host_name = db.Column(db.String(60))
    location = db.Column(db.String(120))
    start_time = db.Column(db.Time(), nullable=True, default=None)
    duration = db.Column(db.Interval(), nullable=False, default=timedelta(hours=1))
    image_file = db.Column(db.String(40), nullable=True, default="default.jpg")

    @declared_attr
    @classmethod
    def tags(cls):
        resource_association = db.Table(
            f"{cls.__tablename__}_tags",
            cls.metadata,
            db.Column("tag_id", db.Integer, db.ForeignKey("tag.id")),
            db.Column(
                f"{cls.__tablename__}_id", db.Integer, db.ForeignKey(f"{cls.__tablename__}.id")
            ),
        )
        return db.relationship(
            Tag, secondary=resource_association, backref=f"{cls.__name__.lower()}_parents"
        )

    @declared_attr
    @classmethod
    def resources(cls):
        resource_association = db.Table(
            f"{cls.__tablename__}_resources",
            cls.metadata,
            db.Column("resource_id", db.Integer, db.ForeignKey("resource.id")),
            db.Column(
                f"{cls.__tablename__}_id", db.Integer, db.ForeignKey(f"{cls.__tablename__}.id")
            ),
        )
        return db.relationship(
            Resource, secondary=resource_association, backref=f"{cls.__name__.lower()}_parents"
        )

    @declared_attr
    @classmethod
    def platforms(cls):
        platform_association = db.Table(
            f"{cls.__tablename__}_platform",
            cls.metadata,
            db.Column("platform_id", db.Integer, db.ForeignKey("platform.id")),
            db.Column(
                f"{cls.__tablename__}_id", db.Integer, db.ForeignKey(f"{cls.__tablename__}.id")
            ),
        )
        return db.relationship(Platform, secondary=platform_association)

    # Restrictions
    min_age = db.Column(db.Integer(), nullable=True)
    max_age = db.Column(db.Integer(), nullable=True)
    registration_limit = db.Column(db.Integer(), nullable=True)

    @declared_attr
    @classmethod
    def prices(cls):
        price_association = db.Table(
            f"{cls.__tablename__}_price",
            cls.metadata,
            db.Column("price_id", db.Integer, db.ForeignKey("price.id")),
            db.Column(
                f"{cls.__tablename__}_id", db.Integer, db.ForeignKey(f"{cls.__tablename__}.id")
            ),
        )
        return db.relationship(Price, secondary=price_association)

    @declared_attr
    @classmethod
    def authorizations(cls):
        authorization_association = db.Table(
            f"{cls.__tablename__}_authorization",
            cls.metadata,
            db.Column("authorization_id", db.Integer, db.ForeignKey("authorization.id")),
            db.Column(
                f"{cls.__tablename__}_id", db.Integer, db.ForeignKey(f"{cls.__tablename__}.id")
            ),
        )
        return db.relationship(Authorization, secondary=authorization_association)

    def __repr__(self):
        return f"Event Template('{self.title}')"


class EventTemplate(BaseEventTemplate):
    __tablename__ = "event_template"

    events = db.relationship("Event", back_populates="template")

    def unique_name(self):
        return f"{self.title} [{self.host_name}] ({self.id})"


class Event(BaseEventTemplate):
    status = db.Column(db.Enum(EventStatus), nullable=False, default=EventStatus.approved)

    start_date = db.Column(db.Date(), nullable=True, default=None)
    submission_date = db.Column(db.DateTime(), nullable=True, default=None)
    decision_date = db.Column(db.DateTime(), nullable=True, default=None)
    cancelled_date = db.Column(db.DateTime(), nullable=True, default=None)

    template_id = db.Column(db.Integer, db.ForeignKey("event_template.id"))
    template = db.relationship("EventTemplate", back_populates="events")
    external_events = db.relationship("ExternalEvent")

    def __repr__(self):
        return f"Event('{self.title}', '{self.start_date}')"

    def start_datetime(self):
        dt = datetime.combine(self.start_date, self.start_time)
        return dt

    def end_datetime(self):
        dt = datetime.combine(self.start_date, self.start_time)
        dt = dt + self.duration
        return dt

    def end_time(self):
        return self.end_datetime().time()

    def registration_url(self):
        for ext_event in self.external_events:
            if ext_event.has_registration:
                return ext_event.ext_event_url
        return None

    def add_external_event(self, platform_name, external_id, external_url, has_registration=False):
        platform = Platform.query.filter_by(name=platform_name).first()
        ext_event = ExternalEvent(
            event_id=self.id,
            platform_id=platform.id,
            ext_event_id=external_id,
            ext_event_url=external_url,
            has_registration=has_registration,
        )
        self.external_events.append(ext_event)

        return ext_event

    def get_external_event_by_platform_name(self, platform_name):
        ext_event = next(
            event for event in self.external_events if event.platform_name() == platform_name
        )
        return ext_event

    def fully_synced(self):
        synced = True
        ext_event_platforms = [ext.platform_id for ext in self.external_events]

        # check for out of date external events
        for ext_event in self.external_events:
            if ext_event.sync_date is None or ext_event.sync_date < self.modified_date:
                synced = False

        # check for uninitialized external events
        for platform in self.platforms:
            if platform.id not in ext_event_platforms:
                synced = False

        # check for deleted external events
        for platform_id in ext_event_platforms:
            if platform_id not in [platform.id for platform in self.platforms]:
                synced = False

        return synced

    def html_summary(self, all_links=False, omit=()):
        """HTML description sent to event platforms.

        Every user-entered value is escaped; the free-text description is
        converted from plain text (MakeICT/event-creator#80).
        """
        parts = []
        if "time" not in omit:
            parts.append(self._time_html())
        if "instr" not in omit:
            parts.append(f"<b>Host:</b> {esc(self.host_name)}")
        parts.extend(self._link_html(all_links, "reg" in omit))
        if "price" not in omit:
            parts.extend(self._price_html())
        ages = "" if "age" in omit else age_range_text(self.min_age, self.max_age)
        if ages:
            parts.append(f"<b>Ages</b>: {ages}")
        if self.authorizations and "auth" not in omit:
            names = ", ".join(esc(auth.name) for auth in self.authorizations)
            parts.append(f"<b>Required Authorizations:</b> {names}")
        return "<br>".join(parts) + "<br><br>" + text_to_html(self.description)

    def _time_html(self):
        start = self.start_datetime().strftime("%b %d %I:%M %p")
        end = self.end_time().strftime("%I:%M %p")
        return f"<b>Time:</b> {esc(start)} - {esc(end)}"

    def _link_html(self, all_links, omit_registration):
        if all_links:
            return [
                f"<b>{esc(ext_event.platform_name())}:</b> {link(ext_event.ext_event_url, 'link')}"
                for ext_event in self.external_events
            ]
        if not self.external_events or omit_registration:
            return []
        reg_url = self.registration_url()
        return [f"<b>Register:</b> {link(reg_url)}"] if reg_url else []

    def _price_html(self):
        return [
            f"<b>Price:</b> {esc(price.name)} - ${price.value:.2f}"
            for price in self.prices
            if price.value >= 0
        ]


def age_range_text(min_age, max_age):
    """Human-readable age limits, or an empty string when there are none."""
    if min_age and max_age:
        return f"{int(min_age)} to {int(max_age)}"
    if min_age:
        return f"{int(min_age)} and up"
    if max_age:
        return f"{int(max_age)} and under"
    return ""
