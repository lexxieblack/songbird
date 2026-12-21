from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from songbird.db.models.chat.message_file import CreateMessageFile, MessageFile, message_file_table
from songbird.utils.id_factory import make_id


@dataclass
class MessageFileRepository:
    session: AsyncSession

    async def create_many(self, files: list[CreateMessageFile]) -> list[MessageFile]:
        """Insert every file for one model message. The message must already exist."""
        if not files:
            return []

        stmt = (
            insert(message_file_table)
            .values(
                [
                    {
                        "id": make_id(),
                        "message_id": file.message_id,
                        "filename": file.filename,
                        "content": file.content,
                        "size_bytes": len(file.content.encode("utf-8")),
                    }
                    for file in files
                ]
            )
            .returning(message_file_table)
        )
        result = await self.session.execute(stmt)
        return [MessageFile.model_validate(row) for row in result.mappings()]

    async def list_for_messages(self, message_ids: list[UUID]) -> dict[UUID, list[MessageFile]]:
        """Group files by message, in filename order, for history rendering."""
        if not message_ids:
            return {}

        stmt = (
            select(message_file_table)
            .where(message_file_table.c.message_id.in_(message_ids))
            .order_by(message_file_table.c.message_id, message_file_table.c.filename)
        )
        result = await self.session.execute(stmt)
        grouped: dict[UUID, list[MessageFile]] = defaultdict(list)
        for row in result.mappings():
            file = MessageFile.model_validate(row)
            grouped[file.message_id].append(file)
        return dict(grouped)
