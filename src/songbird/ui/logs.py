"""Embed builders for the non-interactive moderation log messages."""

import re
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any

import discord

from songbird.utils import emojis
from songbird.utils.constants import Text
from songbird.utils.diff import build_diff
from songbird.utils.text import escape_markdown, format_code_block, humanize_timedelta, truncate_text

INLINE_DIFF_LIMIT = 1200
_NEW_ACCOUNT_THRESHOLD = timedelta(days=7)
_MAX_ATTACHMENTS = 10
_MAX_ROLES = 15
_FIELD_LIMIT = 1024


def member_joined_embed(member: discord.Member) -> discord.Embed:
    now = datetime.now(UTC)
    account_age = now - member.created_at
    description = f"{member.mention} joined the server."
    if not member.bot and account_age <= _NEW_ACCOUNT_THRESHOLD:
        description += f"\n⚠️ **New account** — created {humanize_timedelta(account_age)} ago."

    embed = _base_embed("Member Joined", description, discord.Color.green(), author=member)
    embed.add_field(name="Account created", value=_timestamp(member.created_at), inline=True)
    embed.add_field(name="Account age", value=humanize_timedelta(account_age), inline=True)
    if member.joined_at is not None:
        embed.add_field(name="Joined", value=_timestamp(member.joined_at), inline=True)
    if member.bot:
        embed.add_field(name="Type", value="Bot", inline=True)
    return embed


def member_left_embed(member: discord.Member, *, banned: bool) -> discord.Embed:
    now = datetime.now(UTC)
    if banned:
        title = "Member Banned"
        color = discord.Color.dark_red()
        description = f"{member.mention} was banned from the server."
    else:
        title = "Member Left"
        color = discord.Color.red()
        description = f"{member.mention} left the server."

    embed = _base_embed(title, description, color, author=member)
    if member.joined_at is not None:
        embed.add_field(name="Joined", value=_timestamp(member.joined_at), inline=True)
        embed.add_field(name="Time on server", value=humanize_timedelta(now - member.joined_at), inline=True)
    else:
        embed.add_field(name="Joined", value="Unknown", inline=True)
    roles = _role_mentions(member)
    if roles:
        embed.add_field(name="Roles", value=roles, inline=False)
    if member.bot:
        embed.add_field(name="Type", value="Bot", inline=True)
    return embed


def message_deleted_embed(message: discord.Message) -> tuple[discord.Embed, discord.File | None]:
    author = getattr(message, "author", None)
    raw_content = getattr(message, "content", None)
    content = (raw_content or "").strip()

    parts = [f"Message Deleted in {_channel_mention(message)}"]
    file: discord.File | None = None
    if content:
        value, file = _content_block(content, f"deleted-{getattr(message, 'id', 'unknown')}.txt")
        parts.append(value)
    elif raw_content is None:
        parts.append("-# Content unavailable (message was not cached).")
    else:
        parts.append("-# No text content.")

    parts.append(f"**Sent:** {_timestamp(getattr(message, 'created_at', None))}")

    attachments = getattr(message, "attachments", None) or []
    if attachments:
        parts.append(f"**Attachments:**\n{_attachment_list(attachments)}")

    embeds = getattr(message, "embeds", None) or []
    if embeds:
        parts.append(f"**Embeds:** {len(embeds)}")

    stickers = getattr(message, "stickers", None) or []
    if stickers:
        names = ", ".join(getattr(sticker, "name", "unknown") for sticker in stickers)
        parts.append(f"**Stickers:** {truncate_text(names, _FIELD_LIMIT)}")

    return _base_embed(None, "\n\n".join(parts), discord.Color.red(), author=author), file


def message_edited_embed(before: discord.Message, after: discord.Message) -> tuple[discord.Embed, discord.File | None]:
    author = getattr(after, "author", None)
    link = _message_link(after)
    parts = [f"Message Edited in {link}" if link else "Message Edited"]

    file: discord.File | None = None
    before_content = getattr(before, "content", None) or ""
    after_content = getattr(after, "content", None) or ""
    if before_content != after_content:
        diff = build_diff(before_content, after_content)
        if diff.inline and len(diff.inline) <= INLINE_DIFF_LIMIT:
            parts.append(format_code_block(_neutralize_fences(diff.inline), "diff"))
        else:
            file = _text_file(diff.full or f"-{before_content}\n+{after_content}", f"edit-{getattr(after, 'id', 'unknown')}.diff")
            preview = format_code_block(_neutralize_fences(truncate_text(diff.inline or diff.full, 800)), "diff")
            parts.append(f"{preview}\n-# Full diff attached.")

    before_attachments = attachment_names(getattr(before, "attachments", None) or [])
    after_attachments = attachment_names(getattr(after, "attachments", None) or [])
    if before_attachments != after_attachments:
        parts.append(f"**Attachments before:**\n{_names(before_attachments)}")
        parts.append(f"**Attachments after:**\n{_names(after_attachments)}")

    return _base_embed(None, "\n\n".join(parts), discord.Color.yellow(), author=author), file


def bulk_deleted_embed(
    channel: discord.abc.GuildChannel | discord.Thread,
    messages: list[discord.Message],
) -> tuple[discord.Embed, discord.File | None]:
    noun = "message" if len(messages) == 1 else "messages"
    verb = "was" if len(messages) == 1 else "were"
    embed = _base_embed(
        "Bulk Message Delete",
        f"{len(messages)} {noun} {verb} purged in {channel.mention}.",
        discord.Color.red(),
    )
    embed.add_field(name="Channel", value=channel.mention, inline=True)

    lines: list[str] = []
    for message in messages:
        author = getattr(message, "author", None)
        name = getattr(author, "name", "unknown")
        content = (getattr(message, "content", None) or "").replace("\n", " ")
        lines.append(f"[{getattr(message, 'id', 'unknown')}] {name}: {content}")

    file: discord.File | None = None
    if lines:
        file = _text_file("\n".join(lines), f"purge-{getattr(channel, 'id', 'unknown')}.txt")
        embed.add_field(name="Messages", value=f"-# Full list attached ({len(lines)}).", inline=False)
    else:
        embed.add_field(name="Messages", value="-# No cached message content.", inline=False)

    return embed, file


def voice_state_embed(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> discord.Embed | None:
    if before.channel == after.channel:
        return None

    if before.channel is None and after.channel is not None:
        title = "Voice Joined"
        color = discord.Color.green()
        description = f"{member.mention} joined {after.channel.mention}."
    elif before.channel is not None and after.channel is None:
        title = "Voice Left"
        color = discord.Color.red()
        description = f"{member.mention} left {before.channel.mention}."
    elif before.channel is not None and after.channel is not None:
        title = "Voice Moved"
        color = discord.Color.blue()
        description = f"{member.mention} moved from {before.channel.mention} to {after.channel.mention}."
    else:
        return None

    return _base_embed(title, description, color, author=member)


def _base_embed(
    title: str | None,
    description: str,
    color: discord.Color,
    *,
    author: Any = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description or None,
        color=color,
    )
    if author is not None:
        name = _display_name(author)
        avatar_url = getattr(getattr(author, "display_avatar", None), "url", None)
        if avatar_url:
            embed.set_author(name=name, icon_url=avatar_url)
        else:
            embed.set_author(name=name)
    return embed


def _display_name(user: Any) -> str:
    name = getattr(user, "display_name", None) or getattr(user, "name", "Unknown user")
    if getattr(user, "bot", False):
        return f"{emojis.BOT} {name}"
    return str(name)


def _channel_mention(message: discord.Message) -> str:
    channel = getattr(message, "channel", None)
    return getattr(channel, "mention", "unknown channel")


def _message_link(message: discord.Message) -> str | None:
    guild = getattr(message, "guild", None)
    channel = getattr(message, "channel", None)
    if guild is None or channel is None:
        return None
    return f"https://discord.com/channels/{guild.id}/{channel.id}/{message.id}"


def _timestamp(value: datetime | None) -> str:
    if value is None:
        return "Unknown"
    return f"<t:{int(value.timestamp())}:F>"


def attachment_names(attachments: list[discord.Attachment]) -> list[str]:
    return [getattr(attachment, "filename", "unknown") for attachment in attachments]


def _attachment_list(attachments: list[discord.Attachment]) -> str:
    names = attachment_names(attachments)[:_MAX_ATTACHMENTS]
    lines = [f"• {escape_markdown(name)}" for name in names]
    if len(attachments) > _MAX_ATTACHMENTS:
        lines.append(f"… and {len(attachments) - _MAX_ATTACHMENTS} more")
    return truncate_text("\n".join(lines), _FIELD_LIMIT)


def _role_mentions(member: Any) -> str:
    roles = [role for role in getattr(member, "roles", []) if not role.is_default()]
    if not roles:
        return ""
    mentions = [role.mention for role in roles[:_MAX_ROLES]]
    if len(roles) > _MAX_ROLES:
        mentions.append(f"… and {len(roles) - _MAX_ROLES} more")
    return truncate_text(", ".join(mentions), _FIELD_LIMIT)


def _names(names: list[str]) -> str:
    if not names:
        return "-# None"
    lines = [f"• {escape_markdown(name)}" for name in names[:_MAX_ATTACHMENTS]]
    if len(names) > _MAX_ATTACHMENTS:
        lines.append(f"… and {len(names) - _MAX_ATTACHMENTS} more")
    return truncate_text("\n".join(lines), _FIELD_LIMIT)


def _content_block(content: str, filename: str) -> tuple[str, discord.File | None]:
    if len(content) <= 900:
        return format_code_block(_neutralize_fences(content)), None

    file = _text_file(content, filename)
    preview = format_code_block(_neutralize_fences(truncate_text(content, 800)))
    return f"{preview}\n-# Full content attached.", file


def _neutralize_fences(text: str) -> str:
    """Stop user code fences from closing the outer Discord code block."""
    return re.sub(r"`{3,}", lambda match: Text.ZERO_WIDTH_SPACE.join(match.group()), text)


def _text_file(text: str, filename: str) -> discord.File:
    return discord.File(fp=BytesIO(text.encode("utf-8")), filename=filename)
