"""The keys, sign-in, demo mode, logging and tracing settings, and the functions that read them.

These functions are the only code that reads `.streamlit/secrets.toml` or the environment. They read
the secrets through a source: by default the same secrets.toml files Streamlit reads (the user's,
then the project's, the later winning), so the API and the scripts need no Streamlit (T12.3); the
Streamlit pages set `st.secrets` as the source (`views/serving.use_streamlit_secrets()`), so a
page, AppTest and a host that hands Streamlit its secrets read them as before.
"""

import base64
import os
import threading
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

# The level of the app's JSON log lines (src/observability.py, T8.2): INFO writes one line per chat
# turn, WARNING only the guard rejections, model errors and failed tool calls.
LOG_LEVEL = "INFO"

# Masked LangSmith tracing (T9.8, D19; src/tracing.py). Off unless both the app's own flag and the
# LangSmith key are set (secrets.toml or the environment); LangSmith's own LANGSMITH_TRACING flag
# is always ignored, as it would trace with no masking. The key follows the OpenRouter key's rules
# (.claude/rules/security-privacy.md): read only by get_langsmith_api_key(), never logged or shown.
LANGSMITH_API_KEY_NAME = "LANGSMITH_API_KEY"
TRACING_FLAG_NAME = "FITKOMPASS_TRACING"
TRACING_ON_VALUES = frozenset({"1", "true", "yes", "on"})
# The EU region: the LangSmith account is created there (O10, T9.8).
LANGSMITH_ENDPOINT = "https://eu.api.smith.langchain.com"
LANGSMITH_PROJECT = "fitkompass"
# Unmasked traces in demo mode only (T9.35, to show a reviewer what a trace holds): on only with
# tracing on, demo mode on (synthetic users, no [auth]) and this flag; the runs go to a project of
# their own, which the owner deletes after the demo.
TRACING_DEMO_UNMASKED_FLAG_NAME = "FITKOMPASS_TRACING_DEMO_UNMASKED"
LANGSMITH_DEMO_PROJECT = "fitkompass-demo"
# What a masked value or key becomes in a trace.
TRACE_MASK = "[masked]"
TRACE_MASKED_KEY = "[masked key {number}]"

# Sign-in (T9.5, D14): st.login with Google, configured by the [auth] section of secrets.toml. The
# user's ID is a keyed hash of the issuer and `sub`, with the secret in its own [account] section
# (a section, so Streamlit does not copy it into os.environ as it does root-level strings).
AUTH_SECTION = "auth"
ACCOUNT_SECTION = "account"
USER_KEY_SECRET_NAME = "user_key_secret"
USER_KEY_SECRET_MIN_CHARS = 32
# Streamlit signs the identity cookie with [auth] cookie_secret; a guessable one would let anyone
# forge a sign-in, so sign-in is not offered with a shorter one.
COOKIE_SECRET_MIN_CHARS = 32
# The placeholders in .streamlit/secrets.toml.example: a copied example is "not set up", so no
# one signs in with a secret that is public in the repo (tests/test_config.py reads the example).
USER_KEY_SECRET_PLACEHOLDER = "replace-with-a-long-random-secret-for-user-ids"
COOKIE_SECRET_PLACEHOLDER = "replace-with-a-long-random-secret-for-the-cookie"
# Demo mode (T9.5, D18): synthetic users on a temporary database, only when DEMO_MODE is set in
# secrets.toml or the environment and there is no [auth] section. Off by default.
DEMO_MODE_NAME = "DEMO_MODE"
DEMO_MODE_ON_VALUES = frozenset({"1", "true", "yes", "on"})
# The public demo (T11.56): demo mode on a public host, where the server holds no model key and
# every AI action replays a model reply recorded beforehand (src/replay.py). Only with DEMO_MODE.
PUBLIC_DEMO_NAME = "PUBLIC_DEMO"
# Recording those replies (T11.56): demo mode on the owner's machine with the key, each model
# reply written to DEMO_REPLAYS_PATH. Only with DEMO_MODE, and never in the public demo.
DEMO_RECORD_NAME = "DEMO_RECORD"
# The chat socket's token secret (T11.4a, D24): it signs the tokens the page mints and the socket
# checks. In its own [chat] section (so Streamlit does not copy it into os.environ), or the
# environment variable; read only by chat_token_secret(), never logged, shown or put in an error.
CHAT_SECTION = "chat"
CHAT_TOKEN_SECRET_NAME = "token_secret"
CHAT_TOKEN_SECRET_ENV_NAME = "FITKOMPASS_CHAT_TOKEN_SECRET"
CHAT_TOKEN_SECRET_MIN_CHARS = 32
CHAT_TOKEN_SECRET_PLACEHOLDER = "replace-with-a-long-random-secret-for-chat-tokens"
# The store's key (T11.77, D39): 32 random bytes, in URL-safe base64, that seal the free-text
# columns of the signed-in users' store (src/store/crypto.py) and the weekly review's checkpoints.
# In its own [store] section (so Streamlit does not copy it into os.environ), or the environment
# variable; read only by store_key(), never logged, shown or put in an error. Losing it loses the
# sealed values, so the owner keeps a copy apart from the store's backups (docs/DEPLOYMENT.md).
STORE_SECTION = "store"
STORE_KEY_NAME = "key"
STORE_KEY_ENV_NAME = "FITKOMPASS_STORE_KEY"
STORE_KEY_BYTES = 32
STORE_KEY_PLACEHOLDER = "replace-with-32-random-bytes-in-url-safe-base64"
# The OpenRouter key (.claude/rules/security-privacy.md): read only by get_api_key().
API_KEY_NAME = "OPENROUTER_API_KEY"
# The USDA FoodData Central API key (T9.9): optional, read only by get_food_api_key().
FOOD_API_KEY_NAME = "USDA_FDC_API_KEY"
# The example secrets file's placeholder (.streamlit/secrets.toml.example) counts as no key.
FOOD_API_KEY_PLACEHOLDER = "your-fdc-api-key-here"
# The keys the public demo must never hold (T11.56): set in its secrets or its environment, any of
# them stops every page, so a key added there by mistake is never used. The placeholder counts too.
SERVER_KEY_NAMES = (API_KEY_NAME, FOOD_API_KEY_NAME, LANGSMITH_API_KEY_NAME)
# The API's development flag (T12.3): with it, the API serves its OpenAPI document at
# /openapi.json; off by default, as the web app's client is generated from the committed file.
API_DOCS_FLAG_NAME = "FITKOMPASS_API_DOCS"


# Where the default source finds secrets.toml: as Streamlit does by default, the user's own file,
# then the project's in the working folder, whose names win over the user's.
SECRETS_FOLDER = ".streamlit"
SECRETS_FILE_NAME = "secrets.toml"


class SecretsSource(Protocol):
    """What the readers below read secrets from: `st.secrets`, or the files when no page set one."""

    def get(self, name: str) -> object:
        """Return the value under `name`, or None; FileNotFoundError when there is no file."""
        ...


class _FileSecrets:
    """Read secrets.toml as Streamlit does: no file is a FileNotFoundError, a broken one too."""

    def get(self, name: str) -> object:
        """Return the value under `name` in the files, read again at each call (a change counts)."""
        merged: dict[str, object] = {}
        found = False
        for path in secrets_files():
            try:
                if not path.is_file():
                    continue
                parsed = tomllib.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
                # As st.secrets does, a file that exists but cannot be read chains its error as the
                # cause (secrets_file_broken() reads that); the message names no path or content.
                raise FileNotFoundError("secrets.toml could not be parsed.") from exc
            found = True
            merged.update(parsed)
        if not found:
            raise FileNotFoundError("No secrets.toml.")
        return merged.get(name)


_FILE_SECRETS = _FileSecrets()
_SOURCE: dict[str, SecretsSource | None] = {"current": None}
_SOURCE_LOCK = threading.Lock()


def secrets_files() -> list[Path]:
    """Return the secrets.toml files the default source reads, in order (the later wins)."""
    user = Path.home() / SECRETS_FOLDER / SECRETS_FILE_NAME
    project = Path.cwd() / SECRETS_FOLDER / SECRETS_FILE_NAME
    return [user] if user == project else [user, project]


def use_secrets_source(source: SecretsSource | None) -> None:
    """Read every secret from `source` from now on; None goes back to the secrets.toml files."""
    with _SOURCE_LOCK:
        _SOURCE["current"] = source


def _secrets() -> SecretsSource:
    """Return the source the readers read now: the one a page set, else the files."""
    return _SOURCE["current"] or _FILE_SECRETS


class MissingAPIKeyError(RuntimeError):
    """Raised when no OpenRouter API key is configured."""


class SecretsFileError(MissingAPIKeyError):
    """Raised when secrets.toml exists but cannot be parsed, and no env var is set."""


def get_api_key() -> str:
    """Return the OpenRouter key from the secrets, falling back to the environment."""
    file_broken = False
    try:
        value = _secrets().get(API_KEY_NAME)
    except FileNotFoundError as exc:
        value = None
        file_broken = _parse_failed(exc)
    secret = value.strip() if isinstance(value, str) else ""
    key = secret or os.environ.get(API_KEY_NAME, "").strip()
    if not key:
        if file_broken:
            # `from None` keeps the parser's message (it may quote file content) out of tracebacks.
            raise SecretsFileError(".streamlit/secrets.toml could not be parsed.") from None
        raise MissingAPIKeyError(f"{API_KEY_NAME} is not set.")
    return key


def get_food_api_key() -> str | None:
    """Return the USDA FoodData Central API key from the secrets or the environment, or None."""
    # Optional (T9.9): without it the food tool uses the local table only. Same rules as the
    # OpenRouter key: never logged, shown, stored in the session or put in an error.
    value = _secret(FOOD_API_KEY_NAME)
    secret = value.strip() if isinstance(value, str) else ""
    key = secret or os.environ.get(FOOD_API_KEY_NAME, "").strip()
    # A key with a line break, another non-printable character or a non-ASCII one inside would
    # make http.client raise an error (one that quotes the header), so it is not used.
    # api.data.gov keys are ASCII letters and digits.
    if not key or key == FOOD_API_KEY_PLACEHOLDER or not (key.isascii() and key.isprintable()):
        return None
    return key


def _secret(name: str) -> object:
    """Return a value of the secrets, or None when it or the secrets file is missing or broken."""
    try:
        return _secrets().get(name)
    except FileNotFoundError:  # no secrets.toml, or one that cannot be parsed
        return None


def _parse_failed(exc: FileNotFoundError) -> bool:
    """Return True if the source's error means the file exists but cannot be parsed."""
    # Both sources raise FileNotFoundError for a missing secrets.toml, and chain the TOML error as
    # the cause when the file exists but cannot be parsed.
    return exc.__cause__ is not None


def secrets_file_broken() -> bool:
    """Return True if secrets.toml exists but cannot be parsed (every secret then reads missing)."""
    try:
        _secrets().get(API_KEY_NAME)
    except FileNotFoundError as exc:
        return _parse_failed(exc)
    return False


def auth_configured() -> bool:
    """Return True if secrets.toml has an [auth] section (sign-in with Google, T9.5)."""
    section = _secret(AUTH_SECTION)
    return isinstance(section, Mapping) and len(section) > 0


def user_key_secret() -> str | None:
    """Return the user ID's hash secret; None if missing, too short or the example's placeholder."""
    section = _secret(ACCOUNT_SECTION)
    value = section.get(USER_KEY_SECRET_NAME) if isinstance(section, Mapping) else None
    secret = value.strip() if isinstance(value, str) else ""
    if len(secret) < USER_KEY_SECRET_MIN_CHARS or secret == USER_KEY_SECRET_PLACEHOLDER:
        return None
    return secret


def chat_token_secret() -> str | None:
    """Return the chat token secret; None if missing, too short or the example's placeholder."""
    # secrets.toml first, then the environment (e.g. a host's secret settings).
    section = _secret(CHAT_SECTION)
    value = section.get(CHAT_TOKEN_SECRET_NAME) if isinstance(section, Mapping) else None
    secret = value.strip() if isinstance(value, str) else ""
    secret = secret or os.environ.get(CHAT_TOKEN_SECRET_ENV_NAME, "").strip()
    if len(secret) < CHAT_TOKEN_SECRET_MIN_CHARS or secret == CHAT_TOKEN_SECRET_PLACEHOLDER:
        return None
    return secret


def store_key() -> bytes | None:
    """Return the store's 32-byte key; None if missing, not 32 bytes or the placeholder."""
    # secrets.toml first, then the environment (e.g. a host's secret settings).
    section = _secret(STORE_SECTION)
    value = section.get(STORE_KEY_NAME) if isinstance(section, Mapping) else None
    text = value.strip() if isinstance(value, str) else ""
    text = text or os.environ.get(STORE_KEY_ENV_NAME, "").strip()
    if not text or text == STORE_KEY_PLACEHOLDER or not text.isascii():
        return None
    try:
        key = base64.b64decode(text, altchars=b"-_", validate=True)
    except ValueError:  # binascii.Error; its message never quotes the value, but none is kept
        return None
    return key if len(key) == STORE_KEY_BYTES else None


def sign_in_ready() -> bool:
    """Return True if sign-in can be offered: [auth] with a long, real cookie secret and the key."""
    if not auth_configured():
        return False
    value = _secret(AUTH_SECTION).get("cookie_secret")
    cookie = value.strip() if isinstance(value, str) else ""
    if len(cookie) < COOKIE_SECRET_MIN_CHARS or cookie == COOKIE_SECRET_PLACEHOLDER:
        return False
    return user_key_secret() is not None


def demo_mode() -> bool:
    """Return True if demo mode is on: DEMO_MODE set (secrets or environment) and no [auth]."""
    if auth_configured():
        return False
    return _flag(DEMO_MODE_NAME)


def public_demo_requested() -> bool:
    """Return True if PUBLIC_DEMO is set, whether or not demo mode is on (T11.56)."""
    # Read on its own so the page can refuse to start when the flag is on but demo mode is not
    # (a misspelt DEMO_MODE, or an [auth] section): the app must never fall back to a guest app.
    return _flag(PUBLIC_DEMO_NAME)


def public_demo() -> bool:
    """Return True if the public demo is on: PUBLIC_DEMO set, and demo mode on (T11.56)."""
    return demo_mode() and public_demo_requested()


def demo_recording() -> bool:
    """Return True if model replies are recorded for the public demo: DEMO_RECORD in demo mode."""
    return demo_mode() and not public_demo() and _flag(DEMO_RECORD_NAME)


def server_key_set() -> bool:
    """Return True if a key the public demo must never hold is set, or secrets.toml is broken."""
    # The public demo fails closed on this (T11.56): it checks that a value is there and never
    # reads it into anything else, so the key readers above are not called. A broken file could
    # hide a key, so it counts too.
    if secrets_file_broken():
        return True
    for name in SERVER_KEY_NAMES:
        value = _secret(name)
        if (isinstance(value, str) and value.strip()) or os.environ.get(name, "").strip():
            return True
    return False


def _flag(name: str) -> bool:
    """Return True if a setting (secrets, else the environment) reads as on."""
    value = _secret(name)
    if value is None:
        value = os.environ.get(name, "")
    return str(value).strip().lower() in DEMO_MODE_ON_VALUES


def api_docs_on() -> bool:
    """Return True if the API's development flag is on (secrets or environment), T12.3."""
    return _flag(API_DOCS_FLAG_NAME)


def get_langsmith_api_key() -> str | None:
    """Return the LangSmith key from the secrets or the environment; None when it is not set."""
    # Missing is not an error: tracing is simply off (T9.8). A broken secrets.toml reads as missing.
    value = _secret(LANGSMITH_API_KEY_NAME)
    secret = value.strip() if isinstance(value, str) else ""
    return secret or os.environ.get(LANGSMITH_API_KEY_NAME, "").strip() or None


def tracing_requested() -> bool:
    """Return True if the app's tracing flag is on (secrets or environment), key or not (T9.8)."""
    value = _secret(TRACING_FLAG_NAME)
    if value is None:
        value = os.environ.get(TRACING_FLAG_NAME, "")
    return str(value).strip().lower() in TRACING_ON_VALUES


def tracing_demo_unmasked() -> bool:
    """Return True if traces go unmasked: tracing and the demo flag on, in demo mode (T9.35)."""
    # Demo mode has synthetic users only and is never on with [auth]; a signed-in user's runs are
    # therefore always masked, whatever the flag says.
    if not tracing_requested() or not demo_mode():
        return False
    value = _secret(TRACING_DEMO_UNMASKED_FLAG_NAME)
    if value is None:
        value = os.environ.get(TRACING_DEMO_UNMASKED_FLAG_NAME, "")
    return str(value).strip().lower() in TRACING_ON_VALUES
