"""The error body every refused or failed request gets (T12.3): a fixed code, never a message."""

from src.api.schemas import ApiModel


class FieldError(ApiModel):
    """One field a request got wrong: where it is and Pydantic's error type, never its value."""

    field: str
    type: str


class ErrorDetail(ApiModel):
    """The code of what went wrong and, for an invalid request, the fields."""

    code: str
    fields: list[FieldError] | None = None


class ErrorBody(ApiModel):
    """The whole body of an error answer."""

    error: ErrorDetail
