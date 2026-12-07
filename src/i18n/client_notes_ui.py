"""The texts of the coach's client notes and of the gymer's list of them (T11.16)."""

from src import config

EN: dict[str, str] = {
    "client_notes.coach_title": "Notes about this client",
    "client_notes.coach_intro": (
        "Short notes kept with the client's consent, drafted by AI from their own messages and "
        "kept only after you approve each one. The app's automatic checks keep allergies, "
        "intolerances, conditions and injuries out of notes, but they can miss some: a list "
        "without them says nothing about them."
    ),
    "client_notes.label": "Drafted by AI, approved by the coach",
    "client_notes.none": "No notes are shown for this client.",
    "client_notes.draft": "Draft notes from the client's messages",
    "client_notes.drafting": "Drafting notes ...",
    "client_notes.nothing": "No notes could be drafted now.",
    "client_notes.left_out": (
        "{count} of the client's messages were left out by the app's automatic checks."
    ),
    "client_notes.dropped": "{count} proposed notes were dropped by the app's automatic checks.",
    "client_notes.review_title": "Proposed notes: decide each one, nothing is saved before you do",
    "client_notes.card": "Proposed note",
    "client_notes.approve": "Save as written",
    "client_notes.edit": "Edit, then save",
    "client_notes.reject": "Reject",
    "client_notes.edit_box": "The note's text",
    "client_notes.save": "Save my decisions",
    "client_notes.saved": "{count} notes saved.",
    "client_notes.refused": "Nothing was saved: {reason}.",
    "client_notes.gone": (
        "Nothing was saved: the client's consent or your coaching with them has ended."
    ),
    "client_notes.reason.invalid": "a decision is missing",
    "client_notes.reason.empty": "a note is empty",
    "client_notes.reason.too_long": "a note is too long",
    "client_notes.reason.guard": "a note touches a topic the app does not keep notes on",
    "client_notes.reason.allergy": "a note names an allergy or an intolerance",
    "client_notes.reason.name": "a note holds a client's name",
    "client_notes.reason.reference": "a note holds a client reference",
    "client_notes.reason.link": "a note holds a link, a web address or a host name",
    "prompt.notes_missing": config.NOTE_PROMPT_MISSING_MESSAGE,
    "client_notes.own_title": "Notes your coach's AI drafted about you",
    "client_notes.own_intro": (
        "Notes your coach's AI drafted from your messages and your coach approved. Delete any "
        "of them here; a weekly review draft still waiting for your coach that used notes is "
        'deleted with it. Switching off "Your coach\'s notes about you" on the Messages page, '
        "or ending your coaching, deletes all of them."
    ),
    "client_notes.own_none": "No notes are kept about you.",
    "client_notes.own_limit": (
        "The app's automatic checks keep allergies, intolerances, conditions and injuries out of "
        "notes, but they can miss some: a list without them says nothing about them."
    ),
    "client_notes.own_from": "From {coach}, {date}",
    "client_notes.delete": "Delete this note",
    "client_notes.pick": "A note to delete",
    "client_notes.deleted": "Note deleted.",
    "client_notes.topic": "Topic",
    "client_notes.kind.food_preference": "Food preference",
    "client_notes.kind.food_dislike": "Food dislike",
    "client_notes.kind.eating_schedule": "Eating schedule",
    "client_notes.kind.training_schedule_equipment": "Training schedule and equipment",
    "client_notes.kind.goal_context": "Goal context",
}

DE: dict[str, str] = {
    "client_notes.coach_title": "Notizen zu diesem Klienten",
    "client_notes.coach_intro": (
        "Kurze Notizen, die mit der Einwilligung des Klienten geführt werden: von der KI aus "
        "seinen eigenen Nachrichten entworfen und erst gespeichert, wenn Sie jede freigeben. Die "
        "automatischen Prüfungen der App halten Allergien, Unverträglichkeiten, Erkrankungen und "
        "Verletzungen aus Notizen heraus, können aber manche übersehen: eine Liste ohne sie sagt "
        "darüber nichts aus."
    ),
    "client_notes.label": "Von der KI entworfen, vom Coach freigegeben",
    "client_notes.none": "Zu diesem Klienten werden keine Notizen angezeigt.",
    "client_notes.draft": "Notizen aus den Nachrichten des Klienten entwerfen",
    "client_notes.drafting": "Notizen werden entworfen ...",
    "client_notes.nothing": "Jetzt konnten keine Notizen entworfen werden.",
    "client_notes.left_out": (
        "{count} Nachrichten des Klienten wurden von den automatischen Prüfungen der App "
        "weggelassen."
    ),
    "client_notes.dropped": (
        "{count} vorgeschlagene Notizen wurden von den automatischen Prüfungen der App verworfen."
    ),
    "client_notes.review_title": (
        "Vorgeschlagene Notizen: entscheiden Sie über jede, vor Ihrer Entscheidung wird nichts "
        "gespeichert"
    ),
    "client_notes.card": "Vorgeschlagene Notiz",
    "client_notes.approve": "Wie geschrieben speichern",
    "client_notes.edit": "Bearbeiten, dann speichern",
    "client_notes.reject": "Ablehnen",
    "client_notes.edit_box": "Text der Notiz",
    "client_notes.save": "Meine Entscheidungen speichern",
    "client_notes.saved": "{count} Notizen gespeichert.",
    "client_notes.refused": "Es wurde nichts gespeichert: {reason}.",
    "client_notes.gone": (
        "Es wurde nichts gespeichert: die Einwilligung des Klienten oder Ihr Coaching mit ihm "
        "ist beendet."
    ),
    "client_notes.reason.invalid": "eine Entscheidung fehlt",
    "client_notes.reason.empty": "eine Notiz ist leer",
    "client_notes.reason.too_long": "eine Notiz ist zu lang",
    "client_notes.reason.guard": "eine Notiz berührt ein Thema, zu dem die App keine Notizen führt",
    "client_notes.reason.allergy": "eine Notiz nennt eine Allergie oder eine Unverträglichkeit",
    "client_notes.reason.name": "eine Notiz enthält den Namen eines Klienten",
    "client_notes.reason.reference": "eine Notiz enthält eine Klientenreferenz",
    "client_notes.reason.link": (
        "eine Notiz enthält einen Link, eine Webadresse oder einen Hostnamen"
    ),
    "prompt.notes_missing": (
        "Die Anweisung für Klientennotizen (`src/prompts/client_notes_system.md`) fehlt oder ist "
        "leer, daher kann die KI keine Notiz entwerfen. Stellen Sie die Datei wieder her und "
        "versuchen Sie es erneut."
    ),
    "client_notes.own_title": "Notizen, die die KI Ihres Coachs über Sie entworfen hat",
    "client_notes.own_intro": (
        "Notizen, die die KI Ihres Coachs aus Ihren Nachrichten entworfen und Ihr Coach "
        "freigegeben hat. Löschen Sie hier jede einzelne; ein Entwurf der Wochenauswertung, der "
        "noch auf Ihren Coach wartet und Notizen genutzt hat, wird mit gelöscht. Wenn Sie "
        "„Die Notizen Ihres Coachs über Sie“ auf der Seite Nachrichten ausschalten oder Ihr "
        "Coaching endet, werden alle gelöscht."
    ),
    "client_notes.own_none": "Es werden keine Notizen über Sie geführt.",
    "client_notes.own_limit": (
        "Die automatischen Prüfungen der App halten Allergien, Unverträglichkeiten, Erkrankungen "
        "und Verletzungen aus Notizen heraus, können aber manche übersehen: eine Liste ohne sie "
        "sagt darüber nichts aus."
    ),
    "client_notes.own_from": "Von {coach}, {date}",
    "client_notes.delete": "Diese Notiz löschen",
    "client_notes.pick": "Eine Notiz zum Löschen",
    "client_notes.deleted": "Notiz gelöscht.",
    "client_notes.topic": "Thema",
    "client_notes.kind.food_preference": "Lebensmittelvorliebe",
    "client_notes.kind.food_dislike": "Lebensmittelabneigung",
    "client_notes.kind.eating_schedule": "Essenszeiten",
    "client_notes.kind.training_schedule_equipment": "Trainingszeiten und Ausstattung",
    "client_notes.kind.goal_context": "Hintergrund des Ziels",
}
