"""The texts of a food the table lacks: the gymer's request and the coach's answer (T11.21)."""

from src import config

_NAME_MAX = config.FOOD_REQUEST_NAME_MAX_CHARS
_NOTE_MAX = config.FOOD_REQUEST_NOTE_MAX_CHARS
_OPEN_MAX = config.FOOD_REQUEST_MAX_OPEN

EN: dict[str, str] = {
    # The gymer: Today's form, a draft card's button and their own list.
    "food_requests.ask_title": "A food not in the list? Ask your coach to add it",
    "food_requests.ask_intro": (
        "Your coach can add it as a recipe of theirs made from USDA foods, which you then log "
        "from Recipes. Your coach reads the name and the note you write here."
    ),
    "food_requests.name": "Food name",
    "food_requests.note": "Note for your coach (optional)",
    "food_requests.send": "Send to my coach",
    "food_requests.privacy": (
        "Your request is stored with your account in this app. Your coach reads it while you "
        "share nutrition with them; it is in your export and deleted with your data or your "
        "coach's. It is never sent to an AI model or to USDA."
    ),
    "food_requests.sent": "Sent to your coach.",
    "food_requests.invalid": (
        f"Write the food's name on one line, at most {_NAME_MAX} characters, and a note of at most "
        f"{_NOTE_MAX} characters."
    ),
    "food_requests.too_many": (
        f"You have {_OPEN_MAX} open requests already. Wait for your coach's answers before asking "
        "for more."
    ),
    "food_requests.no_coach": (
        "Only a gymer who shares nutrition with their coach can ask for a food."
    ),
    "food_requests.card_title": "Foods not found in the list",
    "food_requests.card_button": "Ask your coach to add “{food}”",
    "food_requests.card_button_unnamed": "Ask your coach to add this food",
    "food_requests.mine_title": "Your food requests ({count})",
    "food_requests.status.open": "Waiting for your coach's answer.",
    "food_requests.status.answered": (
        "Your coach added it as the recipe “{recipe}”. Log it from Recipes."
    ),
    "food_requests.status.removed": (
        "Your coach answered with a recipe that is no longer available."
    ),
    "food_requests.status.closed_by_coach": "Your coach closed it: {reason}",
    "food_requests.status.closed": (
        "Closed: you stopped sharing nutrition with this coach, or the relationship ended. You "
        "can ask again."
    ),
    "food_requests.recipes_link": "Open this recipe",
    # The fixed reasons a coach closes a request with (config.FOOD_REQUEST_REASONS).
    "food_requests.reason.in_table": "It is already in the food list under another name.",
    "food_requests.reason.not_buildable": "It cannot be made from USDA foods.",
    "food_requests.reason.unclear": "It is not clear which food is meant.",
    # The coach, on Client week.
    "food_requests.coach_title": "Foods the client asked you to add",
    "food_requests.coach_intro": (
        "Foods the client did not find in the USDA list. Answer with one of your recipes made from "
        "USDA foods (the client logs it from Recipes), or close the request with a reason. The "
        "name and the note are the client's own words, shown as they wrote them."
    ),
    "food_requests.coach_none": "No open requests.",
    "food_requests.asked_at": "Asked {time}",
    "food_requests.answer_how": "Answer",
    "food_requests.answer.recipe": "With a recipe",
    "food_requests.answer.close": "Close with a reason",
    "food_requests.recipe": "Your recipe",
    "food_requests.recipe_placeholder": "Choose one of your recipes",
    "food_requests.reason": "Reason for closing",
    "food_requests.answer_send": "Send answer",
    "food_requests.no_recipes": "You have no recipes yet.",
    "food_requests.library_link": "Make a recipe from USDA foods in your Recipe library",
    "food_requests.answered": "Answer sent.",
    "food_requests.pick_one": "Choose a recipe, or a reason to close the request.",
    "food_requests.gone": (
        "This request can no longer be answered: the client stopped sharing nutrition, the "
        "relationship ended, or the recipe is gone."
    ),
    "food_requests.already_answered": "This request was answered already.",
    "food_requests.coach_answered_title": "Answered ({count})",
    "food_requests.coach_status.answered": "Answered with your recipe “{recipe}”.",
    "food_requests.coach_status.removed": "Answered with a recipe you have since deleted.",
    "food_requests.coach_status.closed_by_coach": "Closed: {reason}",
    # Notifications: a name and a time, never the food's name or the note.
    "notifications.food_requested": "{name} asked you to add a food.",
    "notifications.food_request_answered": "{name} answered your request for a food.",
}

DE: dict[str, str] = {
    "food_requests.ask_title": (
        "Ein Lebensmittel fehlt in der Liste? Bitten Sie Ihren Coach, es hinzuzufügen"
    ),
    "food_requests.ask_intro": (
        "Ihr Coach kann es als eigenes Rezept aus USDA-Lebensmitteln anlegen, das Sie dann unter "
        "Rezepte eintragen. Ihr Coach liest den Namen und die Notiz, die Sie hier schreiben."
    ),
    "food_requests.name": "Name des Lebensmittels",
    "food_requests.note": "Notiz für Ihren Coach (optional)",
    "food_requests.send": "An meinen Coach senden",
    "food_requests.privacy": (
        "Ihre Anfrage wird mit Ihrem Konto in dieser App gespeichert. Ihr Coach liest sie, "
        "solange Sie Ernährung mit ihm teilen; sie steht in Ihrem Export und wird mit Ihren Daten "
        "oder denen Ihres Coachs gelöscht. Sie wird nie an ein KI-Modell oder an USDA gesendet."
    ),
    "food_requests.sent": "An Ihren Coach gesendet.",
    "food_requests.invalid": (
        f"Schreiben Sie den Namen des Lebensmittels in eine Zeile, höchstens {_NAME_MAX} Zeichen, "
        f"und eine Notiz mit höchstens {_NOTE_MAX} Zeichen."
    ),
    "food_requests.too_many": (
        f"Sie haben schon {_OPEN_MAX} offene Anfragen. Warten Sie auf die Antworten Ihres Coachs, "
        "bevor Sie weitere stellen."
    ),
    "food_requests.no_coach": (
        "Nur wer Ernährung mit seinem Coach teilt, kann nach einem Lebensmittel fragen."
    ),
    "food_requests.card_title": "Nicht in der Liste gefundene Lebensmittel",
    "food_requests.card_button": "Coach bitten, „{food}“ hinzuzufügen",
    "food_requests.card_button_unnamed": "Coach bitten, dieses Lebensmittel hinzuzufügen",
    "food_requests.mine_title": "Ihre Anfragen nach Lebensmitteln ({count})",
    "food_requests.status.open": "Wartet auf die Antwort Ihres Coachs.",
    "food_requests.status.answered": (
        "Ihr Coach hat es als Rezept „{recipe}“ angelegt. Tragen Sie es unter Rezepte ein."
    ),
    "food_requests.status.removed": (
        "Ihr Coach hat mit einem Rezept geantwortet, das nicht mehr verfügbar ist."
    ),
    "food_requests.status.closed_by_coach": "Ihr Coach hat die Anfrage geschlossen: {reason}",
    "food_requests.status.closed": (
        "Geschlossen: Sie teilen Ernährung nicht mehr mit diesem Coach, oder die Verbindung ist "
        "beendet. Sie können erneut fragen."
    ),
    "food_requests.recipes_link": "Dieses Rezept öffnen",
    "food_requests.reason.in_table": "Es steht schon unter einem anderen Namen in der Liste.",
    "food_requests.reason.not_buildable": "Es lässt sich nicht aus USDA-Lebensmitteln zubereiten.",
    "food_requests.reason.unclear": "Es ist nicht klar, welches Lebensmittel gemeint ist.",
    "food_requests.coach_title": "Lebensmittel, um die der Klient Sie bittet",
    "food_requests.coach_intro": (
        "Lebensmittel, die der Klient in der USDA-Liste nicht gefunden hat. Antworten Sie mit "
        "einem Ihrer Rezepte aus USDA-Lebensmitteln (der Klient trägt es unter Rezepte ein), oder "
        "schließen Sie die Anfrage mit einem Grund. Name und Notiz sind die eigenen Worte des "
        "Klienten, so gezeigt, wie er sie geschrieben hat."
    ),
    "food_requests.coach_none": "Keine offenen Anfragen.",
    "food_requests.asked_at": "Angefragt am {time}",
    "food_requests.answer_how": "Antwort",
    "food_requests.answer.recipe": "Mit einem Rezept",
    "food_requests.answer.close": "Mit einem Grund schließen",
    "food_requests.recipe": "Ihr Rezept",
    "food_requests.recipe_placeholder": "Wählen Sie eines Ihrer Rezepte",
    "food_requests.reason": "Grund für das Schließen",
    "food_requests.answer_send": "Antwort senden",
    "food_requests.no_recipes": "Sie haben noch keine Rezepte.",
    "food_requests.library_link": (
        "Ein Rezept aus USDA-Lebensmitteln in Ihrer Rezeptsammlung anlegen"
    ),
    "food_requests.answered": "Antwort gesendet.",
    "food_requests.pick_one": (
        "Wählen Sie ein Rezept oder einen Grund für das Schließen der Anfrage."
    ),
    "food_requests.gone": (
        "Diese Anfrage kann nicht mehr beantwortet werden: Der Klient teilt Ernährung nicht mehr, "
        "die Verbindung ist beendet, oder das Rezept gibt es nicht mehr."
    ),
    "food_requests.already_answered": "Diese Anfrage wurde schon beantwortet.",
    "food_requests.coach_answered_title": "Beantwortet ({count})",
    "food_requests.coach_status.answered": "Beantwortet mit Ihrem Rezept „{recipe}“.",
    "food_requests.coach_status.removed": (
        "Beantwortet mit einem Rezept, das Sie inzwischen gelöscht haben."
    ),
    "food_requests.coach_status.closed_by_coach": "Geschlossen: {reason}",
    "notifications.food_requested": "{name} bittet Sie, ein Lebensmittel hinzuzufügen.",
    "notifications.food_request_answered": (
        "{name} hat Ihre Anfrage nach einem Lebensmittel beantwortet."
    ),
}
