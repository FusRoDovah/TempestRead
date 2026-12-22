"""Problems whose message is written for the user."""


class AppError(Exception):
    """Shown as it is. Everything else is logged and reported as an internal error."""


class OfflineError(AppError):
    """A service could not be reached."""


class RateLimited(AppError):
    """A service asked to wait longer than a user would."""

    def __init__(self, service: str, seconds: int) -> None:
        super().__init__(f"{service} is limiting requests. Try again in {seconds} seconds.")
        self.seconds = seconds
