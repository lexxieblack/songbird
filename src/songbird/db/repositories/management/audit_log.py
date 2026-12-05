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

    async def list_entries(
        self,
        guild_id: int | None = None,
        *,
        global_only: bool = False,
        action: AuditLogAction | None = None,
        limit: int = 100,
    ) -> list[AuditLog]:
        if guild_id is not None and global_only:
            raise ValueError("guild_id and global_only are mutually exclusive")

        stmt = select(audit_log_table).order_by(audit_log_table.c.created_at.desc(), audit_log_table.c.id.desc())
        if global_only:
            stmt = stmt.where(audit_log_table.c.guild_id.is_(None))
        elif guild_id is not None:
            stmt = stmt.where(audit_log_table.c.guild_id == guild_id)
        if action is not None:
            stmt = stmt.where(audit_log_table.c.action == action.value)

        result = await self.session.execute(stmt.limit(limit))
        return [AuditLog.model_validate(row) for row in result.mappings()]

    async def list_for_target(self, target_id: int, limit: int = 100) -> list[AuditLog]:
        stmt = (
            select(audit_log_table)
            .where(audit_log_table.c.target_id == target_id)
            .order_by(audit_log_table.c.created_at.desc(), audit_log_table.c.id.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return [AuditLog.model_validate(row) for row in result.mappings()]

    async def count(self, guild_id: int, actions: Collection[AuditLogAction] | None = None) -> int:
        stmt = select(func.count()).select_from(audit_log_table).where(audit_log_table.c.guild_id == guild_id)
        if actions is not None:
            stmt = stmt.where(audit_log_table.c.action.in_([action.value for action in actions]))

        result = await self.session.execute(stmt)
        return int(result.scalar_one())
