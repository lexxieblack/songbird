from datetime import datetime
from importlib.resources import files
from pathlib import Path

_PROMPT_PACKAGE = "songbird.prompts"
_prompt_cache: dict[str, tuple[str, float | None]] = {}


class PromptNotFoundError(FileNotFoundError):
    """A configured prompt could not be resolved."""


def _resolve(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    return Path(str(files(_PROMPT_PACKAGE).joinpath(str(path))))


def load_prompt(path: str | Path, *, reload: bool = False) -> str:
    """Read a prompt from the package, or from an absolute path when one is given.

    With ``reload`` the file's mtime is checked on every call, which makes dev
    prompt edits visible without a restart. Production keeps the cache.
    """
    prompt_path = _resolve(path)
    key = str(prompt_path)

    cached = _prompt_cache.get(key)
    if cached is not None and not reload:
        return cached[0]

    mtime: float | None = None
    if reload:
        try:
            mtime = prompt_path.stat().st_mtime
        except FileNotFoundError as error:
            raise PromptNotFoundError(f"Prompt file not found: {path}") from error
        if cached is not None and cached[1] == mtime:
            return cached[0]

    try:
        prompt_text = prompt_path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise PromptNotFoundError(f"Prompt file not found: {path}") from error

    _prompt_cache[key] = (prompt_text, mtime)
    return prompt_text


def validate_prompts(paths: list[str]) -> None:
    """Resolve every prompt at startup so a bad path fails loudly."""
    for path in paths:
        load_prompt(path)


def get_system_prompt(path: str, *, reload: bool = False) -> str:
    return load_prompt(path, reload=reload).strip()


def build_context_block(
    *,
    user_id: int,
    username: str,
    guild_name: str | None = None,
    channel_name: str | None = None,
    now: datetime | None = None,
) -> str:
    current = now or datetime.now().astimezone()
    lines = [
        f"Current time: {current.strftime('%Y-%m-%d %H:%M:%S %Z')} (UK local time)",
        "Scope: guild channel" if guild_name else "Scope: direct message",
        f"User: {username} (ID: {user_id})",
    ]
    if guild_name:
        lines.append(f"Server: {guild_name}")
    if channel_name:
        lines.append(f"Channel: {channel_name}")

    return "<context>\n" + "\n".join(lines) + "\n</context>"
