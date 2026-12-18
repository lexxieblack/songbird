"""Django forms for personal and server settings."""

from collections.abc import Iterable, Sequence
from typing import Any

from django import forms


class UserSettingsForm(forms.Form):
    chat_ephemeral = forms.BooleanField(required=False, label="Keep chat replies ephemeral")
    chat_search_enabled = forms.BooleanField(required=False, label="Let Songbird search the web in chat")
    memory_enabled = forms.BooleanField(required=False, label="Let Songbird remember facts about me")


class MemoryForm(forms.Form):
    content = forms.CharField(
        label="Memory",
        max_length=300,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 300, "autocomplete": "off"}),
    )

    def clean_content(self) -> str:
        content: str = str(self.cleaned_data["content"]).strip()
        if not content:
            raise forms.ValidationError("Enter something to remember.")
        return content


class AIForm(forms.Form):
    mention_enabled = forms.BooleanField(required=False, label="Reply when mentioned")
    reply_enabled = forms.BooleanField(required=False, label="Reply to messages in the server chat")


def _channels_choices(channels: Iterable[dict[str, Any]]) -> list[tuple[int, str]]:
    return [(int(channel["id"]), f"#{channel.get('name', channel['id'])}") for channel in channels]


class NetWatchForm(forms.Form):
    member_log_channel_id = forms.TypedChoiceField(required=False, coerce=int, empty_value=None)  # pyright: ignore[reportArgumentType]
    message_log_channel_id = forms.TypedChoiceField(required=False, coerce=int, empty_value=None)  # pyright: ignore[reportArgumentType]
    voice_log_channel_id = forms.TypedChoiceField(required=False, coerce=int, empty_value=None)  # pyright: ignore[reportArgumentType]
    message_log_ignored_channel_ids = forms.TypedMultipleChoiceField(required=False, coerce=int)
    voice_log_ignored_channel_ids = forms.TypedMultipleChoiceField(required=False, coerce=int)

    def __init__(self, *args: Any, channels: Sequence[dict[str, Any]] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        choices = _channels_choices(channels)
        for field in ("member_log_channel_id", "message_log_channel_id", "voice_log_channel_id"):
            self.fields[field].choices = [("", "Not logged"), *choices]
            self.fields[field].label = {
                "member_log_channel_id": "Member events channel",
                "message_log_channel_id": "Message events channel",
                "voice_log_channel_id": "Voice events channel",
            }[field]
        self.fields["message_log_ignored_channel_ids"].choices = choices
        self.fields["message_log_ignored_channel_ids"].label = "Channels to ignore for message logs"
        self.fields["voice_log_ignored_channel_ids"].choices = choices
        self.fields["voice_log_ignored_channel_ids"].label = "Channels to ignore for voice logs"


class RolesForm(forms.Form):
    auto_role_ids = forms.TypedMultipleChoiceField(required=False, coerce=int)
    keep_roles_enabled = forms.BooleanField(required=False, label="Keep roles for members who leave and rejoin")

    def __init__(self, *args: Any, roles: Sequence[dict[str, Any]] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["auto_role_ids"].choices = [
            (int(role["id"]), f"@{role.get('name', role['id'])}") for role in roles if not role.get("managed", False)
        ]
        self.fields["auto_role_ids"].label = "Auto-roles"
