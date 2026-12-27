"""Which rate limit a run uses (T11.68): the store's with an account, else the session's."""

from pathlib import Path

import pytest

from src import guard, quota
from tests.fakes import patch_config
from views import account

SESSION = guard.RateLimiter()


@pytest.fixture
def session_limiter(monkeypatch):
    """Make the session's limiter a known object and the store's file a fixed path."""
    monkeypatch.setattr(guard, "session_limiter", lambda state: SESSION)
    monkeypatch.setattr(account, "store_path", lambda: Path("store.sqlite3"))


@pytest.mark.parametrize("role", ["gymer", "coach"])
def test_a_user_with_an_account_counts_in_the_store(monkeypatch, session_limiter, role):
    """A signed-in or demo user with an account gets the store's limiter for their own ID."""
    monkeypatch.setattr(account, "current_user", lambda: {"id": "user-1", "role": role})
    patch_config(monkeypatch, "public_demo", lambda: False)
    limiter = account.limiter()
    assert isinstance(limiter, quota.StoreRateLimiter)
    assert (limiter.user_id, limiter.store_path) == ("user-1", Path("store.sqlite3"))


@pytest.mark.parametrize(
    ("user", "public_demo"),
    [
        (None, False),  # a guest
        ({"id": "user-1", "role": "pending", "display_name": None}, False),  # no account yet
        ({"id": "gymer-demo", "role": "gymer"}, True),  # a public demo visitor
    ],
)
def test_everyone_else_keeps_the_session_s_limiter(monkeypatch, session_limiter, user, public_demo):
    """A guest, a first sign-in and a public demo visitor keep the session's limiter."""
    monkeypatch.setattr(account, "current_user", lambda: user)
    patch_config(monkeypatch, "public_demo", lambda: public_demo)
    assert account.limiter() is SESSION


@pytest.mark.parametrize("role", ["gymer", "coach"])
@pytest.mark.parametrize(("language", "words"), [("en", "request limit"), ("de", "Anfragelimit")])
def test_my_data_names_the_request_rows(role, language, words):
    """My data lists everything stored, so it names the request rows (compliance run 1)."""
    from src import i18n

    assert words in i18n.t(f"my_data.intro_{role}", language)


@pytest.mark.parametrize(
    "key", ["account.guest_note", "account.secrets_broken", "account.sign_in_off"]
)
@pytest.mark.parametrize(
    ("language", "words"), [("en", "with no user"), ("de", "ohne Personenbezug")]
)
def test_a_guest_is_told_only_the_app_s_spend_is_stored(key, language, words):
    """A guest's call adds the app's spend of the day, with no user, so the notes say so."""
    from src import i18n

    assert words in i18n.t(key, language)
