"""An application error with a stable public response code."""

from monsoon.api.schemas import ErrorDetail


class APIProblem(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []
