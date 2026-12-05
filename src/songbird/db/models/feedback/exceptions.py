from songbird.models.exception import SongbirdException


class FeedbackThreadAlreadyClaimedError(SongbirdException):
    default_message = "Feedback thread already belongs to another user"
