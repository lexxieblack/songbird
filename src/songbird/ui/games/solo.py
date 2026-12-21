"""Shared start path for free solo games that live on the hub message."""

from typing import TYPE_CHECKING

import structlog

from songbird.db.models.games.game import GameSnapshot

if TYPE_CHECKING:
    from songbird.services.container import ServiceContainer

logger = structlog.get_logger(__name__)


async def start_solo(
    services: "ServiceContainer",
    *,
    kind: str,
    user_id: int,
    guild_id: int | None,
    channel_id: int,
    message_id: int | None,
) -> GameSnapshot:
    """Start a free solo game and point it at the message it will live on."""
    lobby = await services.game.create_lobby(kind, user_id, guild_id, channel_id, stake=0)
    try:
        snapshot = await services.game.start(lobby.game.game_id, user_id)
    except Exception:
        # Do not leave an orphaned lobby row behind if the start fails.
        try:
            await services.game.leave(lobby.game.game_id, user_id)
        except Exception:
            logger.exception("Failed to abandon a solo lobby", game_id=str(lobby.game.game_id))
        raise
    if message_id is not None:
        snapshot = await services.game.attach_board(lobby.game.game_id, channel_id, message_id)
    return snapshot
