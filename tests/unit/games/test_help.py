"""Every shipped game has a how-to page, and every page belongs to a shipped game."""

from tests.support.games import make_games_settings

from songbird.games.daily import DAILY_KIND
from songbird.games.help import FOOTER, PAGES
from songbird.games.registry import build_registry

MAX_PAGE_LENGTH = 1200


def _shipped() -> set[str]:
    return set(build_registry(make_games_settings())) | {DAILY_KIND}


def test_every_shipped_game_has_a_page() -> None:
    assert _shipped() - set(PAGES) == set()


def test_no_pages_for_unknown_games() -> None:
    assert set(PAGES) - _shipped() == set()


def test_pages_are_short_and_lead_with_the_goal() -> None:
    for kind, page in PAGES.items():
        assert page.strip(), kind
        assert "**Goal**" in page, kind
        assert len(page) <= MAX_PAGE_LENGTH, kind


def test_footer_explains_eddies() -> None:
    assert "Eddies" in FOOTER
    assert "no real value" in FOOTER
