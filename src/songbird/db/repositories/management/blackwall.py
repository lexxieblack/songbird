from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.blackwall import Blackwall, BlackwallPunishment, CreateBlackwall, blackwall_table
from songbird.db.models.management.exceptions import BlackwallAlreadyExistsError, BlackwallNotFoundError

UPDATABLE_FIELDS = frozenset({"channel_id", "log_channel_id", "whitelisted_roles", "punishment"})


@dataclass
class BlackwallRepository:
    session: AsyncSession

    async def create(self, config: CreateBlackwall) -> Blackwall:
        """Create config for an existing guild; the guild row must already exist."""
        stmt = (
            pg_insert(blackwall_table)
            .values(
                guild_id=config.guild_id,
                channel_id=config.channel_id,
                log_channel_id=config.log_channel_id,
                whitelisted_roles=list(config.whitelisted_roles),
                punishment=config.punishment.value,
            )
            .on_conflict_do_nothing(index_elements=[blackwall_table.c.guild_id])
            .returning(blackwall_table)
        )
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise BlackwallAlreadyExistsError(data={"guild_id": config.guild_id})
        return Blackwall.model_validate(row)

    async def get(self, guild_id: int) -> Blackwall | None:
        stmt = select(blackwall_table).where(blackwall_table.c.guild_id == guild_id)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        return Blackwall.model_validate(row) if row is not None else None

    async def update(self, guild_id: int, **values: Any) -> Blackwall:
        if not values:
            raise ValueError("update requires at least one field")

        unknown = set(values) - UPDATABLE_FIELDS
        if unknown:
            raise ValueError(f"unsupported fields: {', '.join(sorted(unknown))}")

        normalized = {key: value.value if isinstance(value, BlackwallPunishment) else value for key, value in values.items()}
        stmt = update(blackwall_table).where(blackwall_table.c.guild_id == guild_id).values(**normalized).returning(blackwall_table)
        result = await self.session.execute(stmt)
        row = result.mappings().one_or_none()
        if row is None:
            raise BlackwallNotFoundError(data={"guild_id": guild_id})
        return Blackwall.model_validate(row)

    async def delete(self, guild_id: int) -> bool:
        stmt = delete(blackwall_table).where(blackwall_table.c.guild_id == guild_id).returning(blackwall_table.c.guild_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None
