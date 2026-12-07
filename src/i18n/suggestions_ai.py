"""The coach's AI draft of the suggested foods list and the gymer's label for it (T11.15)."""

EN: dict[str, str] = {
    "suggestions.ai_intro": (
        "The AI can draft this list from the client's own messages of this week and their target, "
        "only if the client switched this use on. You edit the draft and approve it before "
        "anything is saved. The client's messages and their target are sent through OpenRouter to "
        "{provider}."
    ),
    "suggestions.ai_button": "Draft from the client's messages",
    "suggestions.ai_drafting": "Drafting the list...",
    "suggestions.ai_label": (
        "AI-generated draft. It is only a proposal: check every food and amount, edit the list "
        "below and save it, or discard the draft."
    ),
    "suggestions.ai_no_allergy_check": (
        "The app checks no allergy or intolerance in a draft: you are responsible for the foods "
        "you save."
    ),
    "suggestions.ai_left_out": (
        "{count} message(s) of the client were left out by the automatic checks (for example about "
        "pain or an injury). Read them in the thread."
    ),
    "suggestions.ai_dropped": (
        "{count} proposed food(s) were dropped: not in the USDA table or an amount out of range."
    ),
    "suggestions.ai_nothing": "No draft was made: there is nothing to draft from this week.",
    "suggestions.ai_empty": "The AI proposed no food that passed the checks ({count} dropped).",
    "suggestions.ai_discard": "Discard the AI draft",
    "suggestions.ai_discarded": "The AI draft was discarded; nothing was saved.",
    "suggestions.ai_approved": "AI draft approved by the coach",
}

DE: dict[str, str] = {
    "suggestions.ai_intro": (
        "Die KI kann diese Liste aus den eigenen Nachrichten des Klienten dieser Woche und seinem "
        "Ziel entwerfen, nur wenn der Klient diese Nutzung eingeschaltet hat. Sie bearbeiten den "
        "Entwurf und geben ihn frei, bevor etwas gespeichert wird. Die Nachrichten des Klienten "
        "und sein Ziel werden über OpenRouter an {provider} gesendet."
    ),
    "suggestions.ai_button": "Aus den Nachrichten des Klienten entwerfen",
    "suggestions.ai_drafting": "Die Liste wird entworfen ...",
    "suggestions.ai_label": (
        "KI-generierter Entwurf. Er ist nur ein Vorschlag: Prüfen Sie jedes Lebensmittel und jede "
        "Menge, bearbeiten Sie die Liste unten und speichern Sie sie, oder verwerfen Sie den "
        "Entwurf."
    ),
    "suggestions.ai_no_allergy_check": (
        "Die App prüft in einem Entwurf keine Allergie und keine Unverträglichkeit: Sie sind für "
        "die Lebensmittel verantwortlich, die Sie speichern."
    ),
    "suggestions.ai_left_out": (
        "{count} Nachricht(en) des Klienten wurden von den automatischen Prüfungen ausgelassen "
        "(zum Beispiel zu Schmerzen oder einer Verletzung). Lesen Sie sie im Gespräch."
    ),
    "suggestions.ai_dropped": (
        "{count} vorgeschlagene(s) Lebensmittel wurde(n) verworfen: nicht in der USDA-Tabelle "
        "oder eine Menge außerhalb des Bereichs."
    ),
    "suggestions.ai_nothing": (
        "Es wurde kein Entwurf erstellt: Aus dieser Woche gibt es nichts zu entwerfen."
    ),
    "suggestions.ai_empty": (
        "Die KI schlug kein Lebensmittel vor, das die Prüfungen bestand ({count} verworfen)."
    ),
    "suggestions.ai_discard": "KI-Entwurf verwerfen",
    "suggestions.ai_discarded": "Der KI-Entwurf wurde verworfen; nichts wurde gespeichert.",
    "suggestions.ai_approved": "KI-Entwurf, vom Coach freigegeben",
}
