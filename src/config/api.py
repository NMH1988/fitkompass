"""The API's settings (T12.3, D33, D35): where it listens, its version prefix, limits and headers.

The API (`src/api/`) serves JSON under `API_PREFIX` beside the Streamlit pages, on the same store
file; its development flag is read in `environment` (`api_docs_on()`), like every other setting
from secrets.toml or the environment.
"""

from src.config.paths import PROJECT_ROOT

# Where `python -m src.api` listens: this machine only, as Streamlit does (`server.address`), on a
# port of its own. A public deployment puts the reverse proxy in front (T12.6).
API_HOST = "127.0.0.1"
API_PORT = 8000
# Every route is under one version; within it only additive changes (TARGET_ARCHITECTURE 6.2).
API_PREFIX = "/api/v1"
# The largest request body read: a JSON request is small; a photo or a voice note gets its own
# limit when its endpoint comes (T12.16). A bigger body is refused before or while it is read.
API_MAX_BODY_BYTES = 64 * 1024
# The committed OpenAPI file, written by scripts/export_openapi.py and checked against the app by
# tests/test_api_openapi.py; the web app's client is generated from it (T12.5).
API_OPENAPI_PATH = PROJECT_ROOT / "docs" / "api" / "openapi.json"
# The headers every response carries (docs/TARGET_ARCHITECTURE.md section 7.3). HSTS has no
# preload: that is a promise about a real domain, which T12.6 makes. Cache-Control is no-store on
# every response, as most of the API's answers will hold personal data. The CSP fits a JSON
# answer, which loads nothing; the web app's own CSP for its files is T12.6's. The
# Permissions-Policy is the web app's (one document, so one policy): the camera and microphone for
# the app's own photo and voice drafts, every other powerful feature off.
API_PERMISSIONS_POLICY = ", ".join(
    (
        "accelerometer=()",
        "autoplay=()",
        "bluetooth=()",
        "browsing-topics=()",
        "camera=(self)",
        "display-capture=()",
        "encrypted-media=()",
        "fullscreen=()",
        "geolocation=()",
        "gyroscope=()",
        "hid=()",
        "idle-detection=()",
        "magnetometer=()",
        "microphone=(self)",
        "midi=()",
        "payment=()",
        "picture-in-picture=()",
        "publickey-credentials-get=()",
        "screen-wake-lock=()",
        "serial=()",
        "usb=()",
        "xr-spatial-tracking=()",
    )
)
API_SECURITY_HEADERS = (
    ("strict-transport-security", "max-age=63072000; includeSubDomains"),
    ("x-content-type-options", "nosniff"),
    ("referrer-policy", "strict-origin-when-cross-origin"),
    ("permissions-policy", API_PERMISSIONS_POLICY),
    ("cache-control", "no-store"),
    ("content-security-policy", "default-src 'none'; frame-ancestors 'none'"),
    ("x-frame-options", "DENY"),
)
