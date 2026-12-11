"""The texts of the Messages page (T11.4b): a coach-client conversation in real time."""

from src import config

_MAX = config.MESSAGE_MAX_CHARS

EN: dict[str, str] = {
    # A layered privacy notice (T11.58): one sentence above the conversation, the whole notice in a
    # collapsed expander under it, one text per use, so a phone reaches the message box sooner.
    "messages.summary_coach": (
        "Messages are stored on this computer, read by you and the client, and sent to the AI "
        "only with the client's consent."
    ),
    "messages.summary_gymer": (
        "Messages are stored on this computer, read by you and your coach, and sent to the AI "
        "only with your consent."
    ),
    "messages.about": "How messages work",
    "messages.intro_coach": (
        "Messages between you and your clients, one conversation per client. They are stored in "
        "this app's data file on this computer, with the sender and the time. A former client "
        "still reads your conversation after your relationship ends, and so do you; neither of "
        "you can send then. Either side's Delete everything (My data) deletes the conversation for "
        "both. Messages are sent to the AI only with the client's consent for each use:"
    ),
    "messages.use_drafts_coach": (
        "A client's own messages, when the client asks for AI drafts of their log entries."
    ),
    "messages.use_chat_coach": (
        "Both sides' messages of the week you ask about, when you ask your AI chat about a "
        "client's messages."
    ),
    "messages.use_reply_coach": (
        f"Both sides' messages of the last {config.REPLY_DAYS} days, with your note, when you ask "
        "for a reply draft."
    ),
    "messages.use_review_coach": (
        "The client's own messages of the review's week (never yours), when you draft their "
        "weekly review."
    ),
    "messages.use_foods_coach": (
        "The client's own messages of the current week (never yours), when you draft a list of "
        "suggested foods for them."
    ),
    "messages.use_notes_coach": (
        f"The client's own messages of the last {config.NOTE_DRAFT_DAYS} days (never yours), when "
        "you ask for AI notes about them; notes you approve then reach the AI in your AI chat and "
        "the client's weekly review drafts."
    ),
    "messages.uses_end_coach": "The last five end with your relationship.",
    "messages.intro_gymer": (
        "Messages between you and your coach. They are stored in this app's data file on this "
        "computer, with the sender and the time. A former coach still reads your conversation "
        "after your relationship ends, and so do you; neither of you can send then. Either side's "
        "Delete everything (My data) deletes the conversation for both. Messages are sent to the "
        "AI only with your consent for each use, which you give or withdraw on this page under "
        "the conversation with your current coach:"
    ),
    "messages.use_drafts_gymer": (
        "Your own messages, when you press the button for AI drafts of your log entries."
    ),
    "messages.use_chat_gymer": (
        "Both sides' messages of a week, when your coach asks their AI chat about them."
    ),
    "messages.use_reply_gymer": (
        f"Both sides' messages of the last {config.REPLY_DAYS} days, when your coach asks for a "
        "reply draft."
    ),
    "messages.use_review_gymer": (
        "Your own messages of the week (never your coach's), when your coach drafts your weekly "
        "review."
    ),
    "messages.use_foods_gymer": (
        "Your own messages of the current week (never your coach's), when your coach drafts a "
        "list of suggested foods for you."
    ),
    "messages.use_notes_gymer": (
        f"Your own messages of the last {config.NOTE_DRAFT_DAYS} days (never your coach's), when "
        "your coach's AI drafts notes about you; notes your coach approves then reach the AI in "
        "your coach's AI chat and your weekly review drafts."
    ),
    "messages.uses_end_gymer": (
        "The last five are given to your coach only and end with your coaching."
    ),
    "messages.made_up_only": "Use made-up data only: do not write real health data.",
    "messages.pick": "Conversation",
    "messages.with": "Conversation with {name}",
    "messages.ended_suffix": "{name} (ended)",
    "messages.ended": (
        "This relationship has ended: you both can still read the conversation, but neither of "
        "you can send."
    ),
    "messages.none_coach": (
        "No conversations yet: a conversation starts when a client connects with your code."
    ),
    "messages.none_gymer": "No conversations yet: connect with a coach on Coach and sharing.",
    "messages.realtime_off": (
        "Real-time messages are off, so you can read this conversation but not send: start the "
        "app with `streamlit run serve.py` instead of `streamlit run app.py`."
    ),
    "messages.wrong_address": (
        "Real-time messages work only when the app is opened at {address}, so you can read this "
        "conversation but not send here."
    ),
    "messages.send": "Send",
    "messages.placeholder": "Write a message (Ctrl+Enter sends)",
    "messages.placeholder_touch": "Write a message",
    "messages.you": "You",
    "messages.empty": "No messages yet.",
    "messages.connecting": "Connecting…",
    "messages.live": "Connected: new messages appear here.",
    "messages.stopped": "Not connected. Reload the page to try again.",
    "messages.not_sent": "Your message was not sent.",
    "messages.too_long": f"The message is too long: at most {_MAX:,} characters.",
    "messages.other_thread": "New message in another conversation.",
    # Under a message sent from an AI reply draft the coach approved (T11.6b), on both sides.
    "messages.ai_draft": "AI draft approved by the coach",
    "messages.draft_not_sent": (
        "The approved AI draft was not sent. Ask for a new draft below, or write your own message."
    ),
}

DE: dict[str, str] = {
    "messages.summary_coach": (
        "Nachrichten werden auf diesem Computer gespeichert, von Ihnen und dem Klienten gelesen "
        "und nur mit Einwilligung des Klienten an die KI gesendet."
    ),
    "messages.summary_gymer": (
        "Nachrichten werden auf diesem Computer gespeichert, von Ihnen und Ihrem Coach gelesen "
        "und nur mit Ihrer Einwilligung an die KI gesendet."
    ),
    "messages.about": "So funktionieren Nachrichten",
    "messages.intro_coach": (
        "Nachrichten zwischen Ihnen und Ihren Klienten, ein Gespräch je Klient. Sie werden mit "
        "Absender und Uhrzeit in der Datendatei dieser App auf diesem Computer gespeichert. Ein "
        "ehemaliger Klient liest Ihr Gespräch auch nach dem Ende Ihrer Verbindung weiter, ebenso "
        "Sie; senden kann dann keiner von Ihnen. „Alles löschen“ (Meine Daten) löscht das Gespräch "
        "für beide Seiten, egal wer es auslöst. Nachrichten werden nur mit Einwilligung des "
        "Klienten für die jeweilige Nutzung an die KI gesendet:"
    ),
    "messages.use_drafts_coach": (
        "Die eigenen Nachrichten eines Klienten, wenn er KI-Entwürfe seiner Tagebucheinträge "
        "anfordert."
    ),
    "messages.use_chat_coach": (
        "Die Nachrichten beider Seiten der gefragten Woche, wenn Sie Ihren KI-Chat nach den "
        "Nachrichten eines Klienten fragen."
    ),
    "messages.use_reply_coach": (
        f"Die Nachrichten beider Seiten der letzten {config.REPLY_DAYS} Tage, mit Ihrer Notiz, "
        "wenn Sie einen Antwortentwurf anfordern."
    ),
    "messages.use_review_coach": (
        "Die eigenen Nachrichten des Klienten aus der Woche des Berichts (nie Ihre), wenn Sie "
        "seinen Wochenbericht entwerfen."
    ),
    "messages.use_foods_coach": (
        "Die eigenen Nachrichten des Klienten der laufenden Woche (nie Ihre), wenn Sie eine Liste "
        "vorgeschlagener Lebensmittel für ihn entwerfen."
    ),
    "messages.use_notes_coach": (
        f"Die eigenen Nachrichten des Klienten der letzten {config.NOTE_DRAFT_DAYS} Tage (nie "
        "Ihre), wenn Sie KI-Notizen über ihn anfordern; Notizen, die Sie freigeben, gehen danach "
        "in Ihrem KI-Chat und in den Entwürfen seiner Wochenberichte an die KI."
    ),
    "messages.uses_end_coach": "Die letzten fünf enden mit Ihrer Verbindung.",
    "messages.intro_gymer": (
        "Nachrichten zwischen Ihnen und Ihrem Coach. Sie werden mit Absender und Uhrzeit in der "
        "Datendatei dieser App auf diesem Computer gespeichert. Ein ehemaliger Coach liest Ihr "
        "Gespräch auch nach dem Ende Ihrer Verbindung weiter, ebenso Sie; senden kann dann keiner "
        "von Ihnen. „Alles löschen“ (Meine Daten) löscht das Gespräch für beide Seiten, egal wer "
        "es auslöst. Nachrichten werden nur mit Ihrer Einwilligung für die jeweilige Nutzung an "
        "die KI gesendet, die Sie auf dieser Seite unter dem Gespräch mit Ihrem aktuellen Coach "
        "geben oder widerrufen:"
    ),
    "messages.use_drafts_gymer": (
        "Ihre eigenen Nachrichten, wenn Sie auf die Schaltfläche für KI-Entwürfe Ihrer "
        "Tagebucheinträge klicken."
    ),
    "messages.use_chat_gymer": (
        "Die Nachrichten beider Seiten einer Woche, wenn Ihr Coach seinen KI-Chat danach fragt."
    ),
    "messages.use_reply_gymer": (
        f"Die Nachrichten beider Seiten der letzten {config.REPLY_DAYS} Tage, wenn Ihr Coach "
        "einen Antwortentwurf anfordert."
    ),
    "messages.use_review_gymer": (
        "Ihre eigenen Nachrichten der Woche (nie die Ihres Coachs), wenn Ihr Coach Ihren "
        "Wochenbericht entwirft."
    ),
    "messages.use_foods_gymer": (
        "Ihre eigenen Nachrichten der laufenden Woche (nie die Ihres Coachs), wenn Ihr Coach eine "
        "Liste vorgeschlagener Lebensmittel für Sie entwirft."
    ),
    "messages.use_notes_gymer": (
        f"Ihre eigenen Nachrichten der letzten {config.NOTE_DRAFT_DAYS} Tage (nie die Ihres "
        "Coachs), wenn die KI Ihres Coachs Notizen über Sie entwirft; Notizen, die Ihr Coach "
        "freigibt, gehen danach im KI-Chat Ihres Coachs und in den Entwürfen Ihrer "
        "Wochenberichte an die KI."
    ),
    "messages.uses_end_gymer": (
        "Die letzten fünf gelten nur für Ihren Coach und enden mit Ihrem Coaching."
    ),
    "messages.made_up_only": (
        "Verwenden Sie nur erfundene Daten: Schreiben Sie keine echten Gesundheitsdaten."
    ),
    "messages.pick": "Gespräch",
    "messages.with": "Gespräch mit {name}",
    "messages.ended_suffix": "{name} (beendet)",
    "messages.ended": (
        "Diese Verbindung ist beendet: Sie beide können das Gespräch weiter lesen, aber keiner "
        "von Ihnen kann senden."
    ),
    "messages.none_coach": (
        "Noch keine Gespräche: Ein Gespräch beginnt, wenn sich ein Klient mit Ihrem Code verbindet."
    ),
    "messages.none_gymer": (
        "Noch keine Gespräche: Verbinden Sie sich unter „Coach und Freigaben“ mit einem Coach."
    ),
    "messages.realtime_off": (
        "Echtzeit-Nachrichten sind aus, daher können Sie dieses Gespräch lesen, aber nicht "
        "senden: Starten Sie die App mit `streamlit run serve.py` statt `streamlit run app.py`."
    ),
    "messages.wrong_address": (
        "Echtzeit-Nachrichten funktionieren nur, wenn die App unter {address} geöffnet ist; hier "
        "können Sie dieses Gespräch lesen, aber nicht senden."
    ),
    "messages.send": "Senden",
    "messages.placeholder": "Nachricht schreiben (Strg+Enter sendet)",
    "messages.placeholder_touch": "Nachricht schreiben",
    "messages.you": "Sie",
    "messages.empty": "Noch keine Nachrichten.",
    "messages.connecting": "Verbindung wird hergestellt …",
    "messages.live": "Verbunden: Neue Nachrichten erscheinen hier.",
    "messages.stopped": "Nicht verbunden. Laden Sie die Seite neu, um es erneut zu versuchen.",
    "messages.not_sent": "Ihre Nachricht wurde nicht gesendet.",
    "messages.too_long": (
        f"Die Nachricht ist zu lang: höchstens {_MAX:,} Zeichen.".replace(",", ".")
    ),
    "messages.other_thread": "Neue Nachricht in einem anderen Gespräch.",
    "messages.ai_draft": "KI-Entwurf, vom Coach freigegeben",
    "messages.draft_not_sent": (
        "Der freigegebene KI-Entwurf wurde nicht gesendet. Fordern Sie unten einen neuen Entwurf "
        "an, oder schreiben Sie Ihre eigene Nachricht."
    ),
}
