from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.games.settings import GuildGamesSettings, guild_games_settings_table


@dataclass
class GuildGamesSettingsRepository:
    session: AsyncSession

    async def find(self, guild_id: int) -> GuildGamesSettings | None:
        stmt = select(guild_games_settings_table).where(guild_games_settings_table.c.guild_id == guild_id)
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        return GuildGamesSettings.model_validate(row) if row is not None else None

    async def ensure(self, guild_id: int) -> GuildGamesSettings:
        stmt = (
            pg_insert(guild_games_settings_table)
            .values(guild_id=guild_id)
            .on_conflict_do_nothing(index_elements=[guild_games_settings_table.c.guild_id])
            .returning(guild_games_settings_table)
        )
        row = (await self.session.execute(stmt)).mappings().one_or_none()
        if row is not None:
            return GuildGamesSettings.model_validate(row)

        found = await self.find(guild_id)
        if found is None:
            raise RuntimeError(f"guild_games_settings {guild_id} disappeared during upsert")
        return found

    async def set_enabled(self, guild_id: int, enabled: bool) -> GuildGamesSettings:
        stmt = (
            update(guild_games_settings_table)
            .where(guild_games_settings_table.c.guild_id == guild_id)
            .values(enabled=enabled)
            .returning(guild_games_settings_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GuildGamesSettings.model_validate(row)

    async def set_daily_channel(self, guild_id: int, channel_id: int | None) -> GuildGamesSettings:
        stmt = (
            update(guild_games_settings_table)
            .where(guild_games_settings_table.c.guild_id == guild_id)
            .values(daily_channel_id=channel_id)
            .returning(guild_games_settings_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GuildGamesSettings.model_validate(row)

    async def set_last_posted_on(self, guild_id: int, day: date) -> GuildGamesSettings:
        stmt = (
            update(guild_games_settings_table)
            .where(guild_games_settings_table.c.guild_id == guild_id)
            .values(last_posted_on=day)
            .returning(guild_games_settings_table)
        )
        row = (await self.session.execute(stmt)).mappings().one()
        return GuildGamesSettings.model_validate(row)

    async def daily_targets(self, today: date) -> list[GuildGamesSettings]:
        """Enabled guilds with a daily channel that have not been posted to today."""
        stmt = (
            select(guild_games_settings_table)
            .where(
                guild_games_settings_table.c.enabled.is_(True),
                guild_games_settings_table.c.daily_channel_id.is_not(None),
                (guild_games_settings_table.c.last_posted_on.is_(None)) | (guild_games_settings_table.c.last_posted_on < today),
            )
            .order_by(guild_games_settings_table.c.guild_id)
        )
        rows = (await self.session.execute(stmt)).mappings()
        return [GuildGamesSettings.model_validate(row) for row in rows]
