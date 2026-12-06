from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _reset_module_state() -> Iterator[None]:
    yield
    from songbird.listeners import blackwall, link_fixer
    from songbird.listeners import logging as logging_listener
    from songbird.utils import prompts
    from songbird.utils.fonts import pick_font

    prompts._prompt_cache.clear()
    pick_font.cache_clear()
    link_fixer.CACHED_MESSAGES.clear()
    link_fixer.unload_fix()
    blackwall._warn_cooldown.clear()
    logging_listener._BANNED.clear()
