from songbird.models.exception import SongbirdException


class ConversationNotFoundError(SongbirdException):
    default_message = "Conversation not found"


class ChatError(SongbirdException):
    default_message = "Chat failed"


class EmptyMessageError(ChatError):
    default_message = "No message provided"


class ChatUnavailableError(ChatError):
    default_message = "The model is unavailable"


class ChatSaveError(ChatError):
    default_message = "Failed to save the conversation"


class MemoryNotFoundError(SongbirdException):
    default_message = "Memory not found"


class MemoryDuplicateError(SongbirdException):
    default_message = "That memory already exists"


class MemoryLimitError(SongbirdException):
    default_message = "Memory limit reached"
