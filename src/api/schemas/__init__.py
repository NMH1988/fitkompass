"""The API's request and response models (T12.3): each forbids unknown fields and is no store row.

A model is written for its endpoint, so no field is returned by accident and none is written by
mass assignment (OWASP API3); `ApiModel` sets `extra="forbid"` for all of them
(`tests/test_api_layout.py` checks every model here).
"""

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    """The base of every request and response model: unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")
