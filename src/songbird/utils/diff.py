"""Small, dependency-free text diffs for edited-message logs."""

import difflib

from pydantic import BaseModel, ConfigDict

INLINE_LIMIT = 1200
_CONTEXT_CHARS = 200
_MAX_REGIONS = 3


class DiffResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    inline: str
    full: str


def build_diff(before: str, after: str) -> DiffResult:
    """Build a unified diff and a compact inline version for Discord."""
    if before == after:
        return DiffResult(inline="", full="")

    before_lines = before.splitlines() or [""]
    after_lines = after.splitlines() or [""]
    full_lines = list(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile="before",
            tofile="after",
            lineterm="",
            n=2,
        )
    )

    if not full_lines:
        # splitlines() hides trailing-newline-only edits; still show them.
        return DiffResult(inline=_character_snippet(before, after), full=f"-{before}\n+{after}")

    full = "\n".join(full_lines)
    inline = _inline_diff(full_lines)
    if len(inline) <= INLINE_LIMIT:
        return DiffResult(inline=inline, full=full)
    return DiffResult(inline=_character_snippet(before, after), full=full)


def _inline_diff(full_lines: list[str]) -> str:
    """Drop file headers and hunk markers; separate later hunks with a dash line."""
    lines = full_lines
    if len(lines) >= 2 and lines[0].startswith("---") and lines[1].startswith("+++"):
        lines = lines[2:]

    output: list[str] = []
    seen_hunk = False
    for line in lines:
        if line.startswith("@@"):
            if seen_hunk:
                output.append("---")
            seen_hunk = True
            continue
        output.append(line)
    return "\n".join(output)


def _character_snippet(before: str, after: str) -> str:
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    regions: list[tuple[int, int, int, int]] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue

        before_start = max(0, i1 - _CONTEXT_CHARS)
        before_end = min(len(before), i2 + _CONTEXT_CHARS)
        after_start = max(0, j1 - _CONTEXT_CHARS)
        after_end = min(len(after), j2 + _CONTEXT_CHARS)

        if regions and before_start <= regions[-1][1] + _CONTEXT_CHARS:
            previous = regions[-1]
            regions[-1] = (previous[0], before_end, previous[2], after_end)
        else:
            regions.append((before_start, before_end, after_start, after_end))

    lines: list[str] = []
    for index, (before_start, before_end, after_start, after_end) in enumerate(regions[:_MAX_REGIONS]):
        if index or before_start > 0:
            lines.append(" …")

        before_text = before[before_start:before_end]
        after_text = after[after_start:after_end]
        if before_text:
            lines.extend(f"-{line}" for line in before_text.splitlines() or [before_text])
        if after_text:
            lines.extend(f"+{line}" for line in after_text.splitlines() or [after_text])

        if before_end < len(before):
            lines.append(" …")

    if len(regions) > _MAX_REGIONS:
        lines.append(f" … {len(regions) - _MAX_REGIONS} more change(s)")

    return "\n".join(lines)
