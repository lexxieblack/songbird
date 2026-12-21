from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _reset_module_state() -> Iterator[None]:
    yield
    from songbird.games import words
    from songbird.listeners import blackwall, link_fixer, member_events
    from songbird.utils import prompts
    from songbird.utils.fonts import pick_font

    prompts._prompt_cache.clear()
    words.clear_cache()
    pick_font.cache_clear()
    link_fixer.CACHED_MESSAGES.clear()
    link_fixer.unload_fix()
    blackwall._warn_cooldown.clear()
    member_events.BANNED.clear()
