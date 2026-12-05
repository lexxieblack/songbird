from songbird.models.exception import SongbirdException


class FeedbackChannelNotFoundError(SongbirdException):
    default_message = "Feedback channel not found"


class NotForumChannel(SongbirdException):
    default_message = "Not a forum channel"


class FeedbackThreadAlreadyClaimedError(SongbirdException):
    default_message = "Feedback thread already belongs to another user"
