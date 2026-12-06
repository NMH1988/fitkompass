"""Consent (e) for the coach's notes about a client (T11.16): its text and version.

Consent (e) has no uses: it is one text, given to one coach and kept with that relationship
(`src/store/ai_consents.py`, `src/store/notes.py`). Its version is worked out from the text in both
languages, so a change asks the gymer again; the coach's display name is shown in the text but is
put in as a fixed placeholder when the version is worked out, so a coach renaming themselves asks
nobody again.

This module imports no streamlit.
"""

from src import coach_thread, i18n

PURPOSE = "client_notes"
TEXT_KEY = "client_notes.consent"
# What stands for the coach's name when a version is worked out.
_COACH_PLACEHOLDER = "{coach}"


def text(lang: i18n.Language, coach: str) -> str:
    """Return consent (e)'s text in a language, naming the coach and the model's provider."""
    return i18n.t(TEXT_KEY, lang, coach=coach, provider=coach_thread.model_provider())


def version() -> str:
    """Return the version of consent (e)'s text, from both languages."""
    # Imported here: src/chat.py imports the tools, as coach_thread.use_version() notes.
    from src.chat import prompt_version

    return prompt_version("\n".join(text(lang, _COACH_PLACEHOLDER) for lang in ("en", "de")))
