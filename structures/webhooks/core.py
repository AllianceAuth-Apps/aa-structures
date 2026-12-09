"""Core logic for webhooks."""

import json
from time import sleep
from urllib.parse import urlparse

import dhooks_lite
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import HTTPError, Timeout, TooManyRedirects
from simple_mq import SimpleMQ
from typing_extensions import override

from django.contrib.auth.models import User

from allianceauth.services.hooks import get_extension_logger
from app_utils.allianceauth import get_redis_client
from app_utils.json import JSONDateTimeDecoder, JSONDateTimeEncoder

from structures import __title__

logger = get_extension_logger(__name__)


class DiscordWebhookMixin:
    """Mixing adding a queued Discord webhook to a model

    excepts the model to have the following two properties:
    - name: name of the webhook (string)
    - url: url of the webhook (string)
    """

    # delay in seconds between every message sent to Discord
    # this needs to be >= 1 to prevent 429 Too Many Request errors
    SEND_DELAY = 2

    @override
    def __init__(self, *args, **kwargs) -> None:
        """Each webhook has its own message queues in Redis."""
        super().__init__(*args, **kwargs)
        redis_client = get_redis_client()
        self._main_queue = SimpleMQ(redis_client, f"{__title__}_webhook_{self.pk}_main")
        self._error_queue = SimpleMQ(
            redis_client, f"{__title__}_webhook_{self.pk}_errors"
        )

    def __str__(self) -> str:
        return self.name

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(pk={self.pk}, name='{self.name}')"

    def queue_size(self) -> int:
        """returns current size of the queue, including messages pending retry"""
        return self._main_queue.size() + self._error_queue.size()

    def clear_queue(self) -> int:
        """deletes all messages from the queue. Returns number of cleared messages."""
        counter = 0
        for queue in (self._main_queue, self._error_queue):
            while True:
                message = queue.dequeue()
                if message is None:
                    break
                counter += 1

        return counter

    def send_message(
        self,
        content: str | None = None,
        embeds: list[dhooks_lite.Embed] | None = None,
        tts: bool | None = None,
        username: str | None = None,
        avatar_url: str | None = None,
    ) -> int:
        """Adds Discord message to queue for later sending

        Returns updated size of queue
        Raises ValueError if message is incomplete
        """
        if not content and not embeds:
            raise ValueError("Message must have content or embeds to be valid")

        if embeds:
            embeds_list = [obj.asdict() for obj in embeds]
        else:
            embeds_list = None

        message = {}
        if content:
            message["content"] = content
        if embeds_list:
            message["embeds"] = embeds_list
        if tts:
            message["tts"] = tts
        if username:
            message["username"] = username
        if avatar_url and self._url_has_scheme(avatar_url):
            message["avatar_url"] = avatar_url

        return self._main_queue.enqueue(json.dumps(message, cls=JSONDateTimeEncoder))

    @staticmethod
    def _url_has_scheme(avatar_url) -> bool:
        """Return True if URL is valid and has a scheme else return False."""
        try:
            parts = urlparse(avatar_url)
        except ValueError:
            return False
        return bool(parts.scheme)

    def send_queued_messages(self) -> int:
        """sends all messages in the queue to this webhook

        returns number of successfully sent messages

        Messages that could not be sent are put back into the queue for later retry
        """
        message_count = 0
        while True:
            message_json = self._main_queue.dequeue()
            if message_json:
                message = json.loads(message_json, cls=JSONDateTimeDecoder)
                logger.debug("Sending message to webhook %s", self)
                if self._send_message_to_webhook(message):
                    message_count += 1
                else:
                    self._error_queue.enqueue(message_json)

                sleep(self.SEND_DELAY)

            else:
                break

        while True:
            message_json = self._error_queue.dequeue()
            if message_json:
                self._main_queue.enqueue(message_json)
            else:
                break

        return message_count

    def _send_message_to_webhook(self, message: dict) -> bool:
        """sends message directly to webhook

        returns True if successful, else False
        """
        hook = dhooks_lite.Webhook(url=self.url)
        if message.get("embeds"):
            embeds = [
                dhooks_lite.Embed.from_dict(embed_dict)
                for embed_dict in message.get("embeds", [])
            ]
        else:
            embeds = None

        try:
            response = hook.execute(
                content=message.get("content"),
                embeds=embeds,
                username=message.get("username"),
                avatar_url=message.get("avatar_url"),
                wait_for_response=True,
            )
        except (RequestsConnectionError, Timeout, TooManyRedirects) as ex:
            logger.warning(
                "Webhook %s: Network error while sending message to Discord: %s",
                self,
                ex,
            )
            return False

        logger.debug("headers: %s", response.headers)
        logger.debug("status_code: %s", response.status_code)
        logger.debug("content: %s", response.content)
        if response.status_ok:
            return True

        msg = (
            f"Webhook {self} failed to send message to Discord. "
            f"HTTP status code: {response.status_code}. "
            f"API response: {response.content}"
        )
        logger.warning(msg)
        return False

    @classmethod
    def create_link(cls, name: str, url: str) -> str:
        """creates a link for messages of this webhook"""
        return f"[{name!s}]({url!s})"

    def send_test_message(self, user: User | None = None) -> tuple[str, bool]:
        """Sends a test notification to this webhook and returns send report"""
        user_text = f" sent by **{user}**" if user else ""
        message = {
            "content": f"Test message for webhook **{self.name}**{user_text}",
            "username": __title__,
        }
        try:
            success = self._send_message_to_webhook(message)

        except HTTPError as ex:
            logger.warning(
                "Failed to send test notification to webhook %s: %s",
                self,
                ex,
                exc_info=True,
            )
            return type(ex).__name__, False

        return "(no info)", success

    @staticmethod
    def default_username() -> str:
        """sets the apps title as username for all messages"""
        return __title__
