"""Write the API's OpenAPI document to its committed file (T12.3).

Run `python -m scripts.export_openapi` from the checkout after changing a route or a model.
The file (`config.API_OPENAPI_PATH`, `docs/api/openapi.json`) is the web app's contract: its client
is generated from it (T12.5), and `tests/test_api_openapi.py` fails when it differs from the app's,
so a change to a route, a model or an operation ID comes with the file written again. The document
is built from the app's routes; the app need not serve it (`create_app(docs=False)`).
"""

import json
import sys
from pathlib import Path

from src import config, observability
from src.api.app import create_app


def document() -> str:
    """Return the app's OpenAPI document as the committed file holds it (sorted, indented)."""
    return json.dumps(create_app(docs=False).openapi(), indent=2, sort_keys=True) + "\n"


def main(path: Path = config.API_OPENAPI_PATH) -> int:
    """Write the document to `path`; return 0."""
    observability.configure_logging()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document(), encoding="utf-8", newline="\n")
    root = config.PROJECT_ROOT
    print(f"Wrote {(path.relative_to(root) if path.is_relative_to(root) else path).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
