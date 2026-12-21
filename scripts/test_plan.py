#!/usr/bin/env python3
"""Print a manual test plan for the changes on this branch.

    uv run python scripts/test_plan.py                # vs the merge-base with origin/dev
    uv run python scripts/test_plan.py --since HEAD~3
    uv run python scripts/test_plan.py --files src/songbird/games/blackjack.py

Maps the changed paths onto the areas of the bot they touch, then prints what to
exercise on Devbird, which test folders cover them, and the py-cord traps that
apply. It reads git only; it never runs the bot.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent

CHECKLIST: dict[str, tuple[tuple[str, ...], str]] = {
    "games": (
        ("src/songbird/games/", "src/songbird/services/games/", "src/songbird/ui/games/", "cogs/games.py"),
        "Open /games, start a hand or board, finish it, and check the wallet delta and the settled message.",
    ),
    "ui": (
        ("src/songbird/ui/",),
        "Click every button and select on the changed view, then let one view time out.",
    ),
    "cogs": (
        ("src/songbird/cogs/",),
        "Run the changed command in a guild and in a DM, as an admin and as a normal member.",
    ),
    "listeners": (
        ("src/songbird/listeners/",),
        "Send a plain message, a reply, and one from the bot; check for double replies and ignored bots.",
    ),
    "llm": (
        ("src/songbird/services/llm.py", "src/songbird/prompts/", "src/songbird/services/memory"),
        "One plain reply, one with search grounding, and one that writes a memory; check mentions render as names.",
    ),
    "database": (
        ("database/public/", "src/songbird/repositories/", "src/songbird/models"),
        "Apply the ALTER to the dev DB, restart, then read and write the changed columns through the bot.",
    ),
    "config": (
        ("config.toml", "src/songbird/config.py"),
        "Start with the current config, then with the new key missing, and check the default applies.",
    ),
    "deps": (
        ("pyproject.toml", "uv.lock"),
        "Run uv sync, then restart both bots; anything native must install on Linux arm64.",
    ),
    "docs": (
        ("README.md", "TERMS.md", "PRIVACY.md", "docs/"),
        "Read the copy and check it matches the commands and data flows that shipped.",
    ),
    "tests": (
        ("tests/",),
        "No manual step: the suite is the test. Confirm the new tests fail when the code is reverted.",
    ),
}

TRAPS: dict[str, str] = {
    "games": "Every engine is pure; a settlement bug shows up as a wrong wallet, so check the balance.",
    "ui": "followup.delete() deletes the interaction webhook; use ctx.delete() for the deferred reply.",
    "cogs": "Raise MissingPermissions and friends; on_application_command_error formats them.",
    "listeners": "User-content sends need allowed_mentions=discord.AllowedMentions.none().",
    "llm": "The fallback model is not tool-capable, so memory, search, and URL context are primary-only.",
    "database": "Migrations are forward-only and not idempotent; tests replay them onto a fresh database.",
}

TEST_DIRS: dict[str, str] = {
    "games": "tests/services",
    "ui": "tests/ui",
    "cogs": "tests/cogs",
    "listeners": "tests/listeners",
    "llm": "tests/services",
    "database": "tests/db",
    "config": "tests/unit",
    "deps": "",
    "docs": "",
    "tests": "tests",
}


class Plan(BaseModel):
    base: str
    files: list[str]
    areas: list[str]


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def default_base() -> str:
    for ref in ("origin/dev", "origin/main", "HEAD~1"):
        if subprocess.run(["git", "rev-parse", "--verify", ref], cwd=ROOT, capture_output=True, check=False).returncode == 0:
            merge_base = subprocess.run(
                ["git", "merge-base", ref, "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
            )
            if merge_base.returncode == 0 and merge_base.stdout.strip():
                return merge_base.stdout.strip()
            return ref
    return "HEAD"


def changed_files(base: str, explicit: list[str]) -> list[str]:
    if explicit:
        return explicit
    out = git("diff", "--name-only", base, "HEAD")
    if not out.strip():
        out = git("status", "--porcelain")
        return sorted(line[3:] for line in out.splitlines() if len(line) > 3)
    return sorted(out.split())


def classify(files: list[str]) -> list[str]:
    areas = []
    for name, (prefixes, _) in CHECKLIST.items():
        if any(f.startswith(p) or f.endswith(p) for f in files for p in prefixes):
            areas.append(name)
    return areas


def build_plan(base: str, explicit: list[str]) -> Plan:
    files = changed_files(base, explicit)
    return Plan(base=base, files=files, areas=classify(files))


def render(plan: Plan) -> str:
    lines = [f"Songbird manual test plan  ({len(plan.files)} file(s) changed vs {plan.base[:12]})", ""]
    lines += [f"  {f}" for f in plan.files]
    lines += ["", f"Areas: {', '.join(plan.areas) or 'none recognised'}", "", "Checklist"]

    for area in plan.areas:
        lines.append(f"  [ ] {CHECKLIST[area][1]}")

    if not plan.areas:
        lines.append("  [ ] Start both bots and run /about, then exercise the one command the change reaches.")
    dirs = sorted({TEST_DIRS[a] for a in plan.areas if TEST_DIRS[a] and (ROOT / TEST_DIRS[a]).is_dir()})
    if len(dirs) > 1:
        dirs = [d for d in dirs if d != "tests"]
    if dirs:
        lines += ["", "Tests to run first", f"  uv run pytest {' '.join(dirs)} -q"]

    traps = [TRAPS[a] for a in plan.areas if a in TRAPS]
    if traps:
        lines += ["", "What bites here"]
        lines += [f"  - {t}" for t in traps]

    lines += ["", "Then the gate", "  scripts/check.sh"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a manual test plan for the current branch.")
    parser.add_argument("--since", help="git ref to compare against; defaults to the merge-base with origin/dev")
    parser.add_argument("--files", nargs="+", help="paths to plan for, instead of reading git")
    args = parser.parse_args(argv)

    plan = build_plan(args.since or default_base(), args.files or [])
    if not plan.files:
        print("No changed files; nothing to plan.")
        return 0
    print(render(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
