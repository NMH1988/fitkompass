"""Serve the API on this machine: `python -m src.api [--port N]` (T12.3).

uvicorn runs `create_app()` on `config.API_HOST` with its access log off (the line would hold the
client's address and the path, which carries thread and run IDs), no logging config of its own and
no `server` header; the app's lifespan hook routes its loggers through the JSON formatter at
WARNING. Run it beside `streamlit run serve.py`: outside demo mode both use the store file
`config.STORE_PATH` (docs/DEPLOYMENT.md).
"""

import argparse

import uvicorn

from src import config, observability
from src.api.app import create_app


def main(argv: list[str] | None = None) -> None:
    """Parse the port and serve the API until stopped."""
    parser = argparse.ArgumentParser(prog="python -m src.api", description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=config.API_PORT, help="the port to listen on")
    port = parser.parse_args(argv).port
    observability.configure_logging()
    observability.capture_library_logs(observability.LIBRARY_LOGGERS)
    uvicorn.run(
        create_app(port=port),
        host=config.API_HOST,
        port=port,
        access_log=False,
        log_config=None,
        server_header=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
