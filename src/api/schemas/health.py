"""The health endpoint's answer (T12.3)."""

from typing import Literal

from src.api.schemas import ApiModel


class Health(ApiModel):
    """The API is up and its store opens."""

    status: Literal["ok"]
