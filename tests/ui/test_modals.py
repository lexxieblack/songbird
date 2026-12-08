"""Modal callbacks: feedback, file upload, user info and translation."""

from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord.ui import Label

from songbird.db.models.feedback.exceptions import NotForumChannel
from songbird.models.image_translation import ImageTranslationError, ImageTranslationResult
from songbird.models.translation import TranslationError
from songbird.services.container import ServiceContainer
from songbird.ui.modals.feedback import FeedbackModal
from songbird.ui.modals.file import FileModal
from songbird.ui.modals.translate import TranslateMessageModal, TranslateModal
from songbird.ui.views.translate import TranslateView, image_translation_reply
from tests.ui.fakes import FakeInteraction, as_interaction

pytestmark = pytest.mark.discord


class _FeedbackService:
    def __init__(self, error: Exception | None = None, delivered: bool = True) -> None:
        self.calls: list[tuple[int, str, str]] = []
        self.error = error
        self.delivered = delivered

    async def send(self, _bot: object, *, user_id: int, user_name: str, message: str) -> bool:
        self.calls.append((user_id, user_name, message))
        if self.error is not None:
            raise self.error
        return self.delivered


def _feedback_modal(fake: _FeedbackService) -> FeedbackModal:
    services = cast(ServiceContainer, SimpleNamespace(feedback=fake))
    return FeedbackModal(services, cast(discord.Bot, object()))


def _message(content: str) -> discord.Message:
    return cast(discord.Message, type("_Message", (), {"content": content})())


async def test_feedback_modal_sends_feedback() -> None:
    service = _FeedbackService()
    modal = _feedback_modal(service)
    modal.text.value = "great bot"
    interaction = FakeInteraction(user_id=11)

    await modal.callback(as_interaction(interaction))

    assert service.calls == [(11, "tester", "great bot")]
    assert interaction.response.defer_calls == [{"ephemeral": True}]
    assert interaction.followup.messages == [{"args": ("Feedback sent successfully!",), "ephemeral": True}]


async def test_feedback_modal_reports_missing_forum() -> None:
    service = _FeedbackService(NotForumChannel())
    modal = _feedback_modal(service)
    modal.text.value = "hello"
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert interaction.followup.messages == [{"args": ("Error: feedback channel not set up properly",), "ephemeral": True}]


async def test_feedback_modal_reports_undelivered_feedback() -> None:
    service = _FeedbackService(delivered=False)
    modal = _feedback_modal(service)
    modal.text.value = "hello"
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert interaction.followup.messages == [
        {"args": ("Could not deliver your feedback. Please try again later.",), "ephemeral": True}
    ]


async def test_feedback_modal_ignores_empty_text() -> None:
    service = _FeedbackService()
    modal = _feedback_modal(service)
    modal.text.value = ""
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert service.calls == []
    assert interaction.response.defer_calls == []
    assert interaction.followup.messages == []


async def test_feedback_modal_ignores_missing_user() -> None:
    service = _FeedbackService()
    modal = _feedback_modal(service)
    modal.text.value = "hello"
    interaction = FakeInteraction()
    interaction.user = None  # type: ignore[assignment]

    await modal.callback(as_interaction(interaction))

    assert service.calls == []
    assert interaction.response.defer_calls == []
    assert interaction.followup.messages == []


async def test_file_modal_uses_requested_extension() -> None:
    modal = FileModal()
    modal.text.value = "print('hi')"
    modal.extension.value = " py "
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    file = interaction.response.messages[0]["file"]
    assert isinstance(file, discord.File)
    assert file.filename == "file.py"
    assert interaction.response.messages[0]["allowed_mentions"].everyone is False


async def test_file_modal_defaults_to_txt() -> None:
    modal = FileModal()
    modal.text.value = "hello"
    modal.extension.value = ""
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    file = interaction.response.messages[0]["file"]
    assert isinstance(file, discord.File)
    assert file.filename == "file.txt"


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        (" English ", " Spanish ", ("Hello", "Spanish", "English")),
        # Regression: InputText.value is None for an untouched optional field; `.strip()` raised AttributeError.
        (None, None, ("Hello", "english", "auto")),
    ],
)
async def test_translate_modal_normalises_languages(source: str | None, target: str | None, expected: tuple[str, str, str]) -> None:
    calls: list[tuple[str, str, str | None]] = []

    async def translate(text: str, target: str, source: str | None) -> tuple[str, str, str]:
        calls.append((text, target, source))
        return ("English", "Spanish", "Hola")

    modal = TranslateModal(translate)
    modal.source_language.value = source
    modal.target_language.value = target
    modal.text.value = " Hello "
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert calls == [expected]
    assert interaction.response.defer_calls == [{}]
    assert isinstance(interaction.followup.messages[0]["view"], TranslateView)


@pytest.mark.parametrize(("target", "expected"), [(" German ", "German"), (None, "english")])
async def test_translate_message_modal_normalises_target(target: str | None, expected: str) -> None:
    calls: list[tuple[str, str]] = []

    async def translate(text: str, target: str) -> tuple[str, str, str]:
        calls.append((text, target))
        return ("English", "German", "Hallo")

    modal = TranslateMessageModal(_message("Hello"), translate)
    modal.target_language.value = target
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert calls == [("Hello", expected)]
    assert interaction.response.defer_calls == [{}]
    assert isinstance(interaction.followup.messages[0]["view"], TranslateView)


async def test_translate_modal_reports_a_translation_error() -> None:
    async def translate(_text: str, _target: str, _source: str | None) -> tuple[str, str, str]:
        raise TranslationError("That language is not supported.")

    modal = TranslateModal(translate)
    modal.text.value = "Hello"
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    sent = interaction.followup.messages[0]
    assert sent["args"] == ("That language is not supported.",)
    assert sent["ephemeral"] is True
    assert "view" not in sent


async def test_translate_message_modal_reports_a_translation_error() -> None:
    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        raise TranslationError("That language is not supported.")

    modal = TranslateMessageModal(_message("Hello"), translate)
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    sent = interaction.followup.messages[0]
    assert sent["args"] == ("That language is not supported.",)
    assert sent["ephemeral"] is True
    assert "view" not in sent


async def test_translate_message_modal_rejects_empty_text() -> None:
    calls: list[tuple[str, str]] = []

    async def translate(text: str, target: str) -> tuple[str, str, str]:
        calls.append((text, target))
        return ("English", "German", "Hallo")

    modal = TranslateMessageModal(cast(discord.Message, SimpleNamespace(content="")), translate)
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert calls == []
    assert interaction.response.defer_calls == []
    assert interaction.respond_calls[0]["args"] == ("Nothing to translate.",)


async def test_modals_expose_expected_inputs() -> None:
    modal = FileModal()

    assert modal.title == "Upload Text as a File"
    assert [item.label for item in modal.children if isinstance(item, Label)] == [
        "Text to send",
        "File extension (e.g., txt, md, py)",
    ]


async def test_translate_message_modal_translates_an_image() -> None:
    calls: list[tuple[bytes, str, str]] = []

    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        return ("English", "German", "Hallo")

    async def translate_image(data: bytes, target: str, source: str) -> ImageTranslationResult:
        calls.append((data, target, source))
        return ImageTranslationResult(image=b"png", source_name="English", target_name="German")

    attachment = SimpleNamespace(read=AsyncMock(return_value=b"png"))
    modal = TranslateMessageModal(
        _message(""),
        translate,
        image_callback=translate_image,
        attachment=cast(discord.Attachment, attachment),
    )
    modal.target_language.value = "German"
    modal.source_language.value = "Swedish"
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert calls == [(b"png", "German", "Swedish")]
    assert interaction.response.defer_calls == [{}]
    sent = interaction.followup.messages[0]
    assert sent["file"].filename == "translated.png"
    assert sent["content"].startswith("**English > German**")


async def test_translate_message_modal_translates_a_linked_image() -> None:
    calls: list[tuple[str, str, str]] = []

    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        return ("English", "German", "Hallo")

    async def translate_url(url: str, target: str, source: str) -> ImageTranslationResult:
        calls.append((url, target, source))
        return ImageTranslationResult(image=b"png", source_name="English", target_name="German")

    modal = TranslateMessageModal(
        _message(""),
        translate,
        image_url_callback=translate_url,
        image_url="https://media.discordapp.net/attachments/1/2/x.png",
    )
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    assert calls == [("https://media.discordapp.net/attachments/1/2/x.png", "english", "auto")]
    assert interaction.followup.messages[0]["file"].filename == "translated.png"


async def test_image_modal_shows_the_feedback_hint() -> None:
    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        return ("English", "German", "Hallo")

    modal = TranslateMessageModal(
        _message(""),
        translate,
        attachment=cast(discord.Attachment, SimpleNamespace(read=AsyncMock(return_value=b"png"))),
    )

    labels = [item for item in modal.children if isinstance(item, Label)]
    assert labels[-1].description == "Missing a language? Ask for it with /feedback."
    assert modal.title == "Translate Image"


async def test_translate_message_modal_reports_an_image_failure() -> None:
    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        return ("English", "German", "Hallo")

    async def translate_image(_data: bytes, _target: str, _source: str) -> ImageTranslationResult:
        raise ImageTranslationError("I could not find any text in that image.")

    modal = TranslateMessageModal(
        _message(""),
        translate,
        image_callback=translate_image,
        attachment=cast(discord.Attachment, SimpleNamespace(read=AsyncMock(return_value=b"png"))),
    )
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    sent = interaction.followup.messages[0]
    assert sent["content"] == "I could not find any text in that image."
    assert sent["ephemeral"] is True


async def test_translate_message_modal_reports_a_download_failure() -> None:
    async def translate(_text: str, _target: str) -> tuple[str, str, str]:
        return ("English", "German", "Hallo")

    attachment = SimpleNamespace(read=AsyncMock(side_effect=discord.HTTPException(MagicMock(), "boom")))
    modal = TranslateMessageModal(
        _message(""),
        translate,
        image_callback=AsyncMock(),
        attachment=cast(discord.Attachment, attachment),
    )
    interaction = FakeInteraction()

    await modal.callback(as_interaction(interaction))

    sent = interaction.followup.messages[0]
    assert sent["content"] == "I could not download that image."
    assert sent["ephemeral"] is True
    assert "file" not in sent


def test_translated_jpeg_keeps_the_jpg_suffix() -> None:
    caption, file = image_translation_reply(
        ImageTranslationResult(image=b"\xff\xd8\xff\xe0", source_name="English", target_name="German")
    )

    assert caption == "**English > German**"
    assert file.filename == "translated.jpg"
