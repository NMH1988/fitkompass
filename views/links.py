"""Links to the role's pages by their URL path, for the getting started box and empty states.

A link or a switch finds a page that st.navigation registered by its URL path alone (Streamlit
hashes the path), so the st.Page here only needs the path: building it from the page's own module
would import page modules into each other in a loop (Clients imports Client week, for one). The
paths are the pages' own (`tests/test_app_getting_started.py` checks them against
`views/navigation.py`).
"""

import streamlit as st

from views.text import t

PROFILE = "profile"
TODAY = "today"
SHARING = "sharing"
CLIENTS = "clients"
RECIPE_LIBRARY = "recipe-library"
# Each path's link label and icon.
_LINKS = {
    PROFILE: ("links.profile", ":material/person:"),
    TODAY: ("links.today", ":material/restaurant:"),
    SHARING: ("links.sharing", ":material/share:"),
    CLIENTS: ("links.clients", ":material/groups:"),
    RECIPE_LIBRARY: ("links.recipe_library", ":material/cooking:"),
}


def _registered() -> None:
    """Stand in for the page function: st.navigation runs the real one, found by the path."""


def page_ref(url_path: str) -> st.Page:
    """Return a page as st.navigation registers it, by its URL path, for a link or a switch."""
    return st.Page(_registered, url_path=url_path)


def link(url_path: str) -> None:
    """Draw a link to one of the role's pages, with its own label and icon."""
    label, icon = _LINKS[url_path]
    st.page_link(page_ref(url_path), label=t(label), icon=icon)
