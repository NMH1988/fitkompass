"""The texts that guide a new user (T11.46): the getting started box, the welcome dialog, links.

None of them names an AI consent or a sharing scope as a step to take (`src/onboarding.py`).
"""

from src import config

_APP = config.APP_TITLE

EN: dict[str, str] = {
    # The getting started box on each role's home.
    "getting_started.title": "Getting started",
    "getting_started.progress": "{done} of {total} done",
    "getting_started.done": "Done",
    "getting_started.todo": "To do",
    "getting_started.hide": "Hide for now",
    "getting_started.step.profile": (
        "Save your details, with your age, so the app can work out your daily targets."
    ),
    "getting_started.step.food": "Log a food on Today.",
    "getting_started.step.coach": "Connect with your coach by the code they gave you.",
    "getting_started.step.code": "Create an invitation code and give it to your client.",
    "getting_started.step.client": "Your first client joins with your code.",
    "getting_started.step.recipe": "Add your first recipe to your library.",
    # The welcome dialog, once per user and session.
    "welcome.title": f"Welcome to {_APP}",
    "welcome.gymer": (
        "Here you keep your details, your food and your workouts, and work with your coach: "
        "you message them, book their free times and follow the meal plan and recipes they set. "
        "On Coach and sharing you choose which of your data your coach can see."
    ),
    "welcome.coach": (
        "Here you coach your clients: invite them with a code, keep a recipe library, set meal "
        "plans and targets, message them and review their weeks. The chat answers questions on "
        "nutrition and training from open-access research."
    ),
    "welcome.ai": (
        "An AI draft is only a suggestion: a person reads it and decides before the draft is "
        "saved or sent on. AI answers can be wrong, and nothing here is medical advice."
    ),
    "welcome.next": "The Getting started box on your first page lists your first steps.",
    "welcome.start": "Start",
    "welcome.skip": "Skip",
    # The links of the box and of the empty states that lead on.
    "links.profile": "Go to My profile",
    "links.today": "Go to Today",
    "links.sharing": "Go to Coach and sharing",
    "links.clients": "Go to Clients",
    "links.recipe_library": "Go to Recipe library",
}

DE: dict[str, str] = {
    "getting_started.title": "Erste Schritte",
    "getting_started.progress": "{done} von {total} erledigt",
    "getting_started.done": "Erledigt",
    "getting_started.todo": "Offen",
    "getting_started.hide": "Vorerst ausblenden",
    "getting_started.step.profile": (
        "Speichern Sie Ihre Angaben mit Ihrem Alter, damit die App Ihre Tagesziele berechnen kann."
    ),
    "getting_started.step.food": "Tragen Sie unter Heute ein Lebensmittel ein.",
    "getting_started.step.coach": (
        "Verbinden Sie sich mit Ihrem Coach über den Code, den er Ihnen gegeben hat."
    ),
    "getting_started.step.code": (
        "Erstellen Sie einen Einladungscode und geben Sie ihn Ihrem Klienten."
    ),
    "getting_started.step.client": "Ihr erster Klient verbindet sich mit Ihrem Code.",
    "getting_started.step.recipe": "Legen Sie Ihr erstes Rezept in Ihrer Sammlung an.",
    "welcome.title": f"Willkommen bei {_APP}",
    "welcome.gymer": (
        "Hier führen Sie Ihre Angaben, Ihr Essen und Ihr Training und arbeiten mit Ihrem Coach: "
        "Sie schreiben ihm, buchen seine freien Zeiten und folgen dem Ernährungsplan und den "
        "Rezepten, die er festlegt. Unter „Coach und Freigaben“ wählen Sie, welche Ihrer Daten "
        "Ihr Coach sehen kann."
    ),
    "welcome.coach": (
        "Hier betreuen Sie Ihre Klienten: Sie laden sie mit einem Code ein, führen eine "
        "Rezeptsammlung, legen Ernährungspläne und Ziele fest, schreiben ihnen und prüfen ihre "
        "Wochen. Der Chat beantwortet Fragen zu Ernährung und Training aus frei zugänglicher "
        "Forschung."
    ),
    "welcome.ai": (
        "Ein KI-Entwurf ist nur ein Vorschlag: Ein Mensch liest ihn und entscheidet, bevor der "
        "Entwurf gespeichert oder weitergeschickt wird. KI-Antworten können falsch sein, und nichts hier ist "
        "medizinischer Rat."
    ),
    "welcome.next": (
        "Der Kasten „Erste Schritte“ auf Ihrer ersten Seite zeigt Ihre ersten Schritte."
    ),
    "welcome.start": "Los geht's",
    "welcome.skip": "Überspringen",
    "links.profile": "Zu Mein Profil",
    "links.today": "Zu Heute",
    "links.sharing": "Zu Coach und Freigaben",
    "links.clients": "Zu Klienten",
    "links.recipe_library": "Zur Rezeptsammlung",
}
