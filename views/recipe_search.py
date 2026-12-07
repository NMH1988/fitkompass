"""The search box above a list of recipes, on the gymer's Recipes page and the coach's library.

From two recipes on, a select box ("Find a recipe", typing narrows the names) picks one recipe to
show alone and open; clearing it shows the whole list again. The box's options are the IDs of the
recipes the page already got from the store, so it reads and stores nothing. The pick is kept by the
recipe's ID in a session key of its own and the box is set from it before every run: the browser
names a pick by its label, which a rename or a deletion could give to another recipe. Everything
lives in the session's state, never in the URL, and it holds only while the person stays on the
page (Streamlit drops a widget's state when a run does not draw it).
"""

import streamlit as st

from views.text import t


def labels(found: list[dict]) -> dict[int, str]:
    """Return a label for each recipe ID that no other option has, as plain text."""
    # Streamlit 1.66 tells a select box's options apart by their labels, so two recipes with the
    # same name would pick the wrong one. A repeated name gets the lowest "(n)", n from 2, that is
    # neither a listed recipe's own name nor a label already given.
    names = {recipe["name"] for recipe in found}
    given: set[str] = set()
    result: dict[int, str] = {}
    for recipe in found:
        label = recipe["name"]
        if label in given:
            number = 2
            while f"{recipe['name']} ({number})" in names | given:
                number += 1
            label = f"{recipe['name']} ({number})"
        given.add(label)
        result[recipe["id"]] = label
    return result


def _changed(box: str, pick: str, param: str | None) -> None:
    """Keep the box's recipe as the picked ID and drop a link's parameter, so it cannot return."""
    value = st.session_state.get(box)
    if value is None:
        st.session_state.pop(pick, None)
    else:
        st.session_state[pick] = value
    if param is not None and param in st.query_params:
        del st.query_params[param]


def show_all(scope: str, param: str | None = None) -> None:
    """Empty the pick and drop a link's parameter; the button's `on_click`, before the next run."""
    st.session_state.pop(f"{scope}_pick", None)
    if param is not None and param in st.query_params:
        del st.query_params[param]


def picker(
    found: list[dict], *, scope: str, link_id: int | None = None, param: str | None = None
) -> int | None:
    """Draw the box above the list and return the picked recipe's ID, or None for the whole list."""
    box, pick = f"{scope}_find", f"{scope}_pick"
    if len(found) < 2:
        # Nothing to narrow down: no box, and a pick of an earlier list is forgotten.
        st.session_state.pop(box, None)
        st.session_state.pop(pick, None)
        return None
    if box not in st.session_state:
        # The person came from another page: an earlier pick is gone, but a link's recipe is picked.
        st.session_state.pop(pick, None)
        if link_id is not None:
            st.session_state[pick] = link_id
    ids = [recipe["id"] for recipe in found]
    picked = st.session_state.get(pick)
    if picked not in ids:
        st.session_state.pop(pick, None)  # deleted in any session: the whole list
        picked = None
    # Set from the ID on every run, so the browser holds the picked recipe's current label.
    st.session_state[box] = picked
    names = labels(found)
    st.selectbox(
        t("recipes.find"),
        ids,
        index=None,
        format_func=names.__getitem__,
        placeholder=t("recipes.find_placeholder"),
        key=box,
        on_change=_changed,
        args=(box, pick, param),
    )
    return picked
