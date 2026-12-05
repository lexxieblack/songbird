"""Shared metadata for the public schema.

Migrations are the source of truth for DDL. In particular, ``updated_at`` is
maintained by database triggers that SQLAlchemy metadata cannot express; do not
use ``create_all()`` as a schema bootstrap for production.
"""

from pydantic import BaseModel, ConfigDict
from sqlalchemy import MetaData

metadata = MetaData()


class BaseDBModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
