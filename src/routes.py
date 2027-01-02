"""Web pages: calendar, event list, create/edit events and templates."""

from __future__ import annotations

import datetime

from flask import (
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import login_required
from werkzeug.exceptions import BadRequest

from event_sync import MissingExternalEventError, delete_event_everywhere, sync_event, sync_events
from forms import EventForm
from main import app, db
from models import (
    Authorization,
    Event,
    EventStatus,
    EventTemplate,
    EventType,
    Platform,
    Price,
    Resource,
    Tag,
)
from populate_db import DEFAULT_TEMPLATE_ID, create_default_template
from request_parsing import parse_range_date
from utils import save_picture, stored_name, upload_dir

CREATE_EVENT_TEMPLATE = "create_event.html"
SAVE_TEMPLATE_ACTIONS = ("save_template", "save_copy_template")


def utc_today() -> datetime.date:
    return datetime.datetime.now(datetime.UTC).date()


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.route("/")
@app.route("/home")
def home():
    return render_template("calendar.html", title="Home")


@app.route("/event_images/<path:filename>")
def event_image(filename: str):
    return send_from_directory(upload_dir(), filename)


def populate_select_boxes(event_form: EventForm) -> None:
    event_form.eventType.choices = [(t.name, t.name) for t in EventType]
    event_form.eventStatus.choices = [(s.name, s.name) for s in EventStatus]
    event_form.eventTag.choices = [(t.name, t.name) for t in Tag.query.all()]
    event_form.authorizations.choices = sorted((a.name, a.name) for a in Authorization.query.all())
    event_form.platforms.choices = sorted((p.name, p.name) for p in Platform.query.all())
    event_form.resources.choices = sorted(
        (r.name, f"{r.name} - ({r.capacity})") for r in Resource.query.all()
    )


def set_select_box_defaults(event, form: EventForm) -> None:
    if event.authorizations:
        form.authorizations.default = [auth.name for auth in event.authorizations]
    if event.resources:
        form.resources.default = [res.name for res in event.resources]
    form.platforms.default = [plat.name for plat in event.platforms]


def _by_name(model, names):
    """Rows of ``model`` with those names; unknown or blank names are skipped."""
    rows = (model.query.filter_by(name=name).first() for name in names if name)
    return [row for row in rows if row is not None]


def update_event_details(event, event_form: EventForm) -> None:
    details = event_form.collect_event_details()
    details["authorizations"] = _by_name(Authorization, details["authorizations"])
    details["platforms"] = _by_name(Platform, details["platforms"])
    details["resources"] = _by_name(Resource, details["resources"])
    details["tags"] = _by_name(Tag, details["tags"])
    details["prices"] = [
        Price(
            name=price["name"],
            description=price["description"],
            value=price["price"],
            availability=price["availability"][0],
        )
        for price in details["prices"]
    ]
    upload = event_form.image_file.data
    if upload and not isinstance(upload, str):
        details["image_file"] = stored_name(upload.filename)
    else:
        details.pop("image_file", None)
    for attribute, value in details.items():
        setattr(event, attribute, value)


def _get_or_404(model, object_id):
    try:
        key = int(object_id)
    except (TypeError, ValueError):
        abort(404)
    obj = db.session.get(model, key)
    if obj is None:
        abort(404)
    return obj


def _template_or_default(template_id) -> EventTemplate:
    if (
        str(template_id) == str(DEFAULT_TEMPLATE_ID)
        and db.session.get(EventTemplate, DEFAULT_TEMPLATE_ID) is None
    ):
        # Someone deleted the default template; bring it back.
        create_default_template()
    return _get_or_404(EventTemplate, template_id)


def _render_create(form: EventForm, template: EventTemplate):
    return render_template(CREATE_EVENT_TEMPLATE, title="Create Event", form=form, event=template)


def _save_template(form: EventForm, event_template: EventTemplate, action: str):
    if action == "save_copy_template":
        event_template = EventTemplate()
    update_event_details(event_template, form)
    save_picture(form.image_file.data)
    event_template.update()
    flash(f"{event_template.title} [{event_template.host_name}]  saved!", "success")
    return redirect(url_for("create_event", template_id=event_template.id))


def _create_from_form(form: EventForm):
    event = Event()
    update_event_details(event, form)
    save_picture(form.image_file.data)
    db.session.add(event)
    db.session.commit()
    flash(f"Class created for {form.eventTitle.data}!", "success")
    return redirect(url_for("upcoming_events"))


@app.route("/create_event", methods=["GET"], strict_slashes=False)
@login_required
def create_event_default():
    return redirect(url_for("create_event", template_id=DEFAULT_TEMPLATE_ID))


@app.route("/create_event/<template_id>", methods=["GET", "POST"])
@login_required
def create_event(template_id):
    form = EventForm()
    populate_select_boxes(form)
    event_template = _template_or_default(template_id)

    if request.method == "GET":
        form.load_templates()
        set_select_box_defaults(event_template, form)
        form.process()
        form.populate(event_template)
        return _render_create(form, event_template)

    action = request.form.get("ts_indicator", "")
    if action == "delete_template":
        name = f"{event_template.title} [{event_template.host_name}]"
        db.session.delete(event_template)
        db.session.commit()
        flash(f"{name} has been deleted!", "success")
        return redirect(url_for("create_event", template_id=DEFAULT_TEMPLATE_ID))

    if form.validate_on_submit():
        try:
            if action in SAVE_TEMPLATE_ACTIONS:
                return _save_template(form, event_template, action)
            return _create_from_form(form)
        except ValueError as err:
            form.image_file.errors.append(str(err))

    if action in SAVE_TEMPLATE_ACTIONS:
        flash("Template failed to save! Check form for errors.", "danger")
    else:
        flash("Event failed to post! Check form for errors.", "danger")
    form.load_templates()
    form.selectedTemplateName = event_template.unique_name()
    return _render_create(form, event_template)


@app.route("/event/<event_id>", methods=["GET", "POST"])
@login_required
def edit_event(event_id):
    event = _get_or_404(Event, event_id)
    form = EventForm()
    populate_select_boxes(form)

    if request.method == "GET":
        set_select_box_defaults(event, form)
        form.process()
        form.populate(event)
    elif form.validate_on_submit():
        try:
            update_event_details(event, form)
            save_picture(form.image_file.data)
        except ValueError as err:
            form.image_file.errors.append(str(err))
        else:
            event.update()
            flash(f"{form.eventTitle.data} has been updated!", "success")
            return redirect(url_for("upcoming_events"))
    else:
        flash("Event failed to update! Check form for errors.", "danger")

    return render_template("edit_event.html", title="Edit Event", form=form, event=event)


@app.route("/events", methods=["GET"])
def upcoming_events():
    events = Event.query.filter(Event.start_date >= utc_today()).order_by(Event.start_date).all()
    event_list = []
    needs_sync = 0
    for event in events:
        synced = event.fully_synced()
        if not synced:
            needs_sync = 1
        event_list.append(
            {
                "Id": event.id,
                "Name": event.title,
                "Date": event.start_date.strftime("%b %d %Y"),
                "Time": event.start_time.strftime("%I:%M %p"),
                "Description": event.html_summary(all_links=True),
                "Register": event.registration_url(),
                "Synced": 1 if synced else 0,
            }
        )
    return render_template("events.html", events=event_list, sync_all=needs_sync)


@app.route("/sync_all")
@login_required
def sync_all():
    sync_events(Event.query.filter(Event.start_date >= utc_today()).all())
    return redirect(url_for("upcoming_events"))


@app.route("/sync/<event_id>")
@login_required
def sync(event_id):
    event = _get_or_404(Event, event_id)
    try:
        sync_event(event)
    except MissingExternalEventError as e:
        flash(f"Event failed to sync to {e.platform}! Has it been remotely deleted?", "danger")
    return redirect(url_for("upcoming_events"))


@app.route("/delete/<event_id>", methods=["POST"])
@login_required
def delete(event_id):
    event = _get_or_404(Event, event_id)
    title = event.title
    try:
        delete_event_everywhere(event)
    except MissingExternalEventError as e:
        flash(f"Could not remove {title} from {e.platform}!", "danger")
    return redirect(url_for("upcoming_events"))


@app.route("/calendar")
def calendar():
    return render_template("calendar.html")


@app.route("/calendardata")
def return_data():
    try:
        start = parse_range_date(request.args.get("start", ""))
        end = parse_range_date(request.args.get("end", ""))
    except ValueError as err:
        raise BadRequest() from err
    events = (
        Event.query.filter(Event.start_date >= start, Event.start_date <= end)
        .order_by(Event.start_date)
        .all()
    )
    return jsonify(
        [
            {
                "Id": event.id,
                "title": event.title,
                "Name": event.title,
                "start": event.start_datetime().isoformat(),
                "end": event.end_datetime().isoformat(),
                "Description": event.description,
                "Register": event.registration_url(),
                "url": url_for("edit_event", event_id=event.id),
            }
            for event in events
        ]
    )
