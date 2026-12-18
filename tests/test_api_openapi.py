"""The committed OpenAPI document matches the app (T12.3): CI fails when one changes alone."""

import json

from scripts import export_openapi
from src import config
from src.api.app import create_app
from src.api.schemas import ApiModel


def test_the_committed_openapi_document_is_the_app_s():
    """docs/api/openapi.json is what scripts/export_openapi.py writes from the app now."""
    committed = config.API_OPENAPI_PATH.read_text(encoding="utf-8")
    assert committed == export_openapi.document(), (
        "The API changed: run `python -m scripts.export_openapi` and commit docs/api/openapi.json"
    )


def test_the_document_names_every_operation_and_the_error_body():
    """The health operation by its fixed ID, under /api/v1, with the error body's schema."""
    document = json.loads(config.API_OPENAPI_PATH.read_text(encoding="utf-8"))
    operation = document["paths"][config.API_PREFIX + "/health"]["get"]
    assert operation["operationId"] == "getHealth"
    assert "ErrorBody" in document["components"]["schemas"]


def test_the_script_writes_the_file(tmp_path, capsys):
    """main() writes the same document to the path it is given, its folder made if missing."""
    target = tmp_path / "api" / "openapi.json"
    assert export_openapi.main(target) == 0
    assert target.read_text(encoding="utf-8") == export_openapi.document()
    assert "Wrote" in capsys.readouterr().out


class _Body(ApiModel):
    """A test request body."""

    name: str


def test_a_422_is_documented_as_the_body_the_api_sends():
    """A route with a body documents the API's own error body for 422, not FastAPI's default."""
    app = create_app(docs=False)

    @app.post(config.API_PREFIX + "/test/body", operation_id="testBody")
    def body(payload: _Body) -> _Body:
        """Return the body."""
        return payload

    # Routes added to the app itself get no router's responses: the test route declares none, so
    # this also checks the routers' default by adding the route through a router.
    from fastapi import APIRouter

    from src.api.app import COMMON_RESPONSES

    router = APIRouter()
    router.post("/test/routed", operation_id="testRouted")(body)
    app.include_router(router, prefix=config.API_PREFIX, responses=COMMON_RESPONSES)
    document = app.openapi()
    routed = document["paths"][config.API_PREFIX + "/test/routed"]["post"]["responses"]["422"]
    assert routed["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorBody")
    committed = config.API_OPENAPI_PATH.read_text(encoding="utf-8")
    assert "HTTPValidationError" not in committed
