from pydantic import BaseModel

from songbird.models.exception import SongbirdException


class ImageTranslationError(SongbirdException):
    """Raised when an image cannot be read, translated, or redrawn."""

    default_message = "Image translation failed"


class ImageTranslationResult(BaseModel):
    image: bytes
    source_name: str
    target_name: str
