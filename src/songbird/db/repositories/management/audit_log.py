from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.management.audit_log import AuditLog, AuditLogAction, CreateAuditLog, audit_log_table
from songbird.utils.id_factory import make_id


@dataclass
class AuditLogRepository:
    session: AsyncSession

    async def create(self, log: CreateAuditLog) -> AuditLog:
        """Append an entry; ``guild_id`` requires the guild row to already exist."""
        stmt = (
            insert(audit_log_table)
            .values(
                id=make_id(),
                guild_id=log.guild_id,
                actor_id=log.actor_id,
                target_id=log.target_id,
                channel_id=log.channel_id,
                action=log.action.value,
                metadata=dict(log.metadata),
            )
            .returning(audit_log_table)
        )
        result = await self.session.execute(stmt)
        return AuditLog.model_validate(result.mappings().one())

    async def count(self, guild_id: int, actions: Collection[AuditLogAction] | None = None) -> int:
        stmt = select(func.count()).select_from(audit_log_table).where(audit_log_table.c.guild_id == guild_id)
        if actions is not None:
            stmt = stmt.where(audit_log_table.c.action.in_([action.value for action in actions]))

        result = await self.session.execute(stmt)
        return int(result.scalar_one())
