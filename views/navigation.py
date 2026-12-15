"""The pages each kind of user may open, with st.navigation (T9.5, D20).

Only the pages listed for the user's role are registered in a run, so a page of another role (or a
signed-in user's page for a guest) cannot be opened even by its URL: Streamlit shows the role's
home instead. A new session sees only the start page (sign in, or in demo mode a made-up user; no
guest) when sign-in is set up or in demo mode. A guest (a copy with no [auth]) has one page, the
chat with today's tabs, so no menu shows. A user signed in with Google who has no account yet
("pending") sees only the welcome page. A coach has the chat, Clients (T9.12), Messages
(T11.4b), Client week (T9.15), Recipe library (T11.8), Notifications (T9.29) and My data; a gymer
My profile, Today (the food and weight diary, T9.13), Meal plan (T11.7), Recipes (T11.8), Workouts
(T9.14), My week (T9.15), Coach and sharing (T9.12), Messages (T11.4b), Notifications (T9.29) and
My data, no chat (T9.24).
"""

import streamlit as st
from streamlit.errors import FragmentHandledException

from src import page_errors
from views import (
    account,
    calendar,
    client_week,
    clients,
    meal_plan,
    messages,
    my_data,
    my_week,
    notifications,
    pages,
    recipe_library,
    recipes,
    sharing,
    today,
    workouts,
)
from views.text import t

CHAT = "chat"
PROFILE = pages.PROFILE_URL_PATH
TODAY = today.URL_PATH
MY_DATA = my_data.URL_PATH
CLIENTS = clients.URL_PATH
SHARING = sharing.URL_PATH
WORKOUTS = workouts.URL_PATH
CLIENT_WEEK = client_week.URL_PATH
MY_WEEK = my_week.URL_PATH
MEAL_PLAN = meal_plan.URL_PATH
RECIPE_LIBRARY = recipe_library.URL_PATH
RECIPES = recipes.URL_PATH
NOTIFICATIONS = notifications.URL_PATH
MESSAGES = messages.URL_PATH
CALENDAR = calendar.URL_PATH
WELCOME = "welcome"
START = "start"
PENDING = "pending"
# The first page of each list is the role's home (AC-18). Later tickets add their pages here.
PAGES_BY_ROLE: dict[str | None, tuple[str, ...]] = {
    None: (CHAT,),
    START: (START,),
    PENDING: (WELCOME,),
    # Both roles have the Notifications page before My data (T9.29), and Messages (T11.4b) after
    # the page where the relationship starts (Clients, Coach and sharing). The coach's Recipe
    # library (T11.8) comes after Client week, and the Calendar (T11.39) after Messages for both.
    "coach": (
        CHAT,
        CLIENTS,
        MESSAGES,
        CALENDAR,
        CLIENT_WEEK,
        RECIPE_LIBRARY,
        NOTIFICATIONS,
        MY_DATA,
    ),
    # No chat for a gymer (T9.24): the profile, the diary (T9.13; the profile stays the home), the
    # workouts (T9.14), the coach (T9.12), their week with the approved reviews (T9.15), their
    # coach's meal plan (T11.7, read-only, after Today), their coach's recipes (T11.8, after the
    # plan) and their data.
    "gymer": (
        PROFILE,
        TODAY,
        MEAL_PLAN,
        RECIPES,
        WORKOUTS,
        MY_WEEK,
        SHARING,
        MESSAGES,
        CALENDAR,
        NOTIFICATIONS,
        MY_DATA,
    ),
}
_PAGES = {
    CHAT: (pages.chat_page, "page.chat", ":material/chat:"),
    PROFILE: (pages.profile_page, "page.profile", ":material/person:"),
    CLIENTS: (clients.page, "page.clients", ":material/groups:"),
    SHARING: (sharing.page, "page.sharing", ":material/share:"),
    TODAY: (today.page, "page.today", ":material/restaurant:"),
    WORKOUTS: (workouts.page, "page.workouts", ":material/fitness_center:"),
    CLIENT_WEEK: (client_week.page, "page.client_week", ":material/calendar_month:"),
    MY_WEEK: (my_week.page, "page.my_week", ":material/calendar_month:"),
    MEAL_PLAN: (meal_plan.page, "page.meal_plan", ":material/menu_book:"),
    RECIPE_LIBRARY: (recipe_library.page, "page.recipe_library", ":material/cooking:"),
    RECIPES: (recipes.page, "page.recipes", ":material/cooking:"),
    NOTIFICATIONS: (notifications.page, "page.notifications", notifications.ICON),
    MESSAGES: (messages.page, "page.messages", ":material/forum:"),
    CALENDAR: (calendar.page, "page.calendar", ":material/event:"),
    MY_DATA: (my_data.page, "page.my_data", ":material/folder_shared:"),
    WELCOME: (account.welcome_page, "page.welcome", ":material/waving_hand:"),
    START: (account.start_page, "page.start", ":material/login:"),
}


def role_key(user: dict | None) -> str | None:
    """Return the key of PAGES_BY_ROLE for the session's user (None for a guest)."""
    if account.needs_start(user):
        return START
    return None if user is None else user["role"]


def pages_for(user: dict | None) -> list[st.Page]:
    """Return the st.Page objects of the user's role, its home first and default."""
    found = []
    for index, url_path in enumerate(PAGES_BY_ROLE[role_key(user)]):
        page, title, icon = _PAGES[url_path]
        found.append(
            st.Page(page, title=t(title), icon=icon, url_path=url_path, default=index == 0)
        )
    return found


def run_page(page: st.Page) -> None:
    """Run the page; an error its code did not catch logs its diagnostic and shows a fixed text."""
    # st.rerun(), st.stop() and st.switch_page() raise BaseExceptions, which pass through. A
    # fragment's error was logged and shown by Streamlit already (as a page_error line, through
    # src/page_errors.py's filter) and stops the run with this exception: Streamlit's own handling
    # of it goes on unchanged (T11.74).
    try:
        page.run()
    except FragmentHandledException:
        raise
    except Exception as exc:  # noqa: BLE001 - every bug in a page ends here, as Streamlit would
        page_errors.record(exc)
        st.error(t("app.page_error"), icon=":material/error:")
        # Stopped, not finished: a run that ends normally makes Streamlit drop the state of every
        # widget the page did not reach (a box typed in lower down), and a stop keeps it, as the
        # uncaught error did. The rest of app.py is not drawn, also as before.
        st.stop()
