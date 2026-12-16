"""The licence allowlist and SPDX reading shared by the Python and JavaScript licence checks.

`tests/test_dependency_licences.py` (T1.11) checks the Python packages and
`tests/test_js_licences.py` (T12.2) the JavaScript ones; both hold a shipped package to the same
`ALLOWED` list, so one decision about a licence applies to both languages. Never widen `ALLOWED`
without the owner's decision (`.claude/rules/copyright.md` rule 9).
"""

from dataclasses import dataclass

# SPDX identifiers the checks accept (compared without case). "BSD (classifier)" stands for the
# generic "BSD License" Python classifier, which names no clause count; its space keeps it from
# matching an SPDX token, so only that classifier reaches it. MPL-2.0 is file-level copyleft:
# allowed because we use those packages unchanged (certifi, orjson and tqdm today). MIT-0 is MIT
# without the attribution condition (cffi, through cryptography and Authlib, T9.5; LICENSE read by
# hand). CC-BY-4.0 (data such as caniuse-lite's) and BlueOak-1.0.0 (a permissive licence common in
# the JavaScript tree) meet copyright rule 1: redistribution, derivatives and commercial use with
# attribution only (added for T12.2).
ALLOWED = frozenset(
    name.lower()
    for name in (
        "MIT",
        "MIT-0",
        "MIT-CMU",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "BSD (classifier)",
        "0BSD",
        "ISC",
        "Apache-2.0",
        "PSF-2.0",
        "CNRI-Python",
        "Zlib",
        "CC0-1.0",
        "MPL-2.0",
        "CC-BY-4.0",
        "BlueOak-1.0.0",
    )
)
# Words and brackets that cannot stand where an SPDX identifier or exception is expected.
OPERATORS = {"AND", "OR", "WITH", "(", ")"}
# Free-text spellings of a licence field that are not SPDX expressions, seen in today's set
# (lower case, spaces collapsed). "apache 2.0" is flatbuffers' (pulled in by chromadb through
# onnxruntime), which reads only that since 26.12.11 dropped its licence classifier; its LICENSE
# file at the release's tag is the standard Apache-2.0 text, read by hand (T1.17). The JavaScript
# check applies them to npm's `license` field too, which older packages fill with free text
# (T12.2, 2026-12-14); each spelling still names one allowed licence.
ALIASES = {
    "apache2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "3-clause bsd license": "BSD-3-Clause",
    "mit license": "MIT",
}


@dataclass(frozen=True)
class HandChecked:
    """A package the owner checked by hand: the licence text it reads, why it is fine, and when."""

    licence: str
    reason: str
    checked: str


def _tokens(text: str) -> list[str]:
    """Split an SPDX expression into parentheses and words."""
    return text.replace("(", " ( ").replace(")", " ) ").split()


def spdx_allowed(text: str, allowed: frozenset[str] = ALLOWED) -> bool:
    """Whether an SPDX expression meets `allowed`; raise ValueError if it does not parse."""
    tokens = _tokens(text)
    position = 0

    def peek() -> str | None:
        """Return the next token, upper-cased, or None at the end."""
        return tokens[position].upper() if position < len(tokens) else None

    def take() -> str:
        """Return the next token and move past it."""
        nonlocal position
        if position >= len(tokens):
            raise ValueError("expression ends early")
        position += 1
        return tokens[position - 1]

    def either() -> bool:
        """Parse `a OR b ...`: allowed if one side is."""
        result = both()
        while peek() == "OR":
            take()
            result = both() or result
        return result

    def both() -> bool:
        """Parse `a AND b ...`: allowed if every side is."""
        result = one()
        while peek() == "AND":
            take()
            result = one() and result
        return result

    def one() -> bool:
        """Parse a bracketed expression or an identifier, with an optional `WITH` exception."""
        token = take()
        if token == "(":
            result = either()
            if take() != ")":
                raise ValueError("unbalanced parentheses")
            return result
        if token.upper() in OPERATORS:
            raise ValueError(f"unexpected {token!r}")
        if peek() == "WITH":
            # An exception only adds permissions, so the licence it qualifies decides.
            take()
            if take().upper() in OPERATORS:
                raise ValueError("WITH needs an exception")
        return token.lower() in allowed

    result = either()
    if position != len(tokens):
        raise ValueError("text after the expression")
    return result
