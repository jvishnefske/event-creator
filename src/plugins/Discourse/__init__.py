"""Post event announcements to a Discourse forum."""

import logging

from pydiscourse import DiscourseClient
from pydiscourse.exceptions import DiscourseClientError

from html_text import esc
from plugins import EventPlugin

logger = logging.getLogger(__name__)

WEBSITE = "Website"
USERNAME = "Username"
API_KEY_SETTING = "API Key"
CATEGORY_ID = "Category ID"


class DiscoursePlugin(EventPlugin):
    def __init__(self):
        super().__init__("Discourse")

        self.options = [
            {
                "name": WEBSITE,
                "type": "text",
            },
            {
                "name": USERNAME,
                "type": "text",
            },
            {
                "name": API_KEY_SETTING,
                "type": "text",
            },
            {
                "name": CATEGORY_ID,
                "type": "text",
            },
            {
                "name": "Date/Time format",
                "type": "text",
            },
        ]

    def _client(self):
        return DiscourseClient(
            self.get_setting(WEBSITE),
            api_username=self.get_setting(USERNAME),
            api_key=self.get_setting(API_KEY_SETTING),
        )

    def create_event(self, event):
        logger.debug("Discourse")

        description = f"<h1>{esc(event.title)}</h1> {event.html_summary()}"

        logger.debug("Connecting to API")

        discourse_api = self._client()

        logger.debug("Creating post")
        title = f"Event Updates for {event.start_date.strftime('%B %Y')}"
        category = self.get_setting(CATEGORY_ID)
        month = f"{event.start_date.month}-{event.start_date.year}"
        topic_ext_id = f"{category}_event_updates_{month}"
        topic_id = None
        try:
            topic = discourse_api._get(
                f"/t/external_id/{topic_ext_id}.json",
                override_request_kwargs={"allow_redirects": True},
            )
            topic_id = topic["id"]
        except DiscourseClientError:
            # create the monthly topic if it doesn't exist
            monthly_topic_description = f"Event updates for {event.start_date.strftime('%B %Y')}"
            post = discourse_api.create_post(
                content=monthly_topic_description,
                category_id=int(self.get_setting(CATEGORY_ID)),
                external_id=topic_ext_id,
                title=title,
            )
            topic_id = post["topic_id"]
        post = discourse_api.create_post(content=description, topic_id=topic_id)

        post_url = f"{self.get_setting(WEBSITE).rstrip('/')}/p/{post['id']}"

        return (post["id"], post_url)

    def update_event(self, event):
        logger.debug("Discourse")
        self.delete_event(event)
        post = self.create_event(event)

        return post

    def delete_event(self, event):
        logger.debug("Discourse")

        logger.debug("Connecting to API")

        discourse_api = self._client()

        logger.debug("Deleting post")

        post_id = next(
            item.ext_event_id for item in event.external_events if item.platform_name() == self.name
        )
        try:
            discourse_api._delete(f"/posts/{post_id}.json")
            logger.info("Deleted %s from Discourse", event.id)
            # Look the post up again: if Discourse no longer serves it, fall back to the
            # deprecated scheme below, which removes the topic too.
            discourse_api.post_by_id(post_id=post_id)
        except DiscourseClientError:
            logger.warning("Could not delete %s from Discourse", event.id)
            logger.warning("Trying to delete using deprecated scheme")
            try:
                post = discourse_api.post_by_id(post_id=post_id)
                topic = discourse_api.topic(slug=post["topic_slug"], topic_id=post["topic_id"])
                if not topic.get("external_id"):
                    topic_id = post["topic_id"]
                    discourse_api.delete_topic(topic_id=topic_id)
                    logger.info("Deleted %s from Discourse", event.id)
            except DiscourseClientError:
                logger.exception("Could not delete %s from Discourse", event.id)


def load():
    return DiscoursePlugin()
