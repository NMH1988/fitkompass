"""The texts of consent (b), the coach's AI and the client's thread (T11.6a), its chat line, and
the coach's AI reply drafts (T11.6b)."""

from src import config
from src.i18n.core import de_number

EN: dict[str, str] = {
    "coach_ai.title": "Your coach's AI and your conversation",
    # Consent (b) of docs/PRD.md: its common part and each use's part make that use's text, whose
    # version (src/coach_thread.py) changes when either changes, so the gymer is asked again for
    # that use alone. The coach's name is shown, never part of the version.
    "coach_ai.consent_intro": (
        "Consent (Art. 9 GDPR) to AI help with your conversation with your coach, {coach}. Each "
        "use below is switched on or off on its own, at any time, with one click; switching one "
        "off stops it before the next AI call and changes nothing else in your coaching. For a use "
        "you switch on, messages of your conversation, yours and {coach}'s, are sent through "
        "OpenRouter to an AI model and on to the model's provider, {provider}. Your messages can "
        "hold health data, and everything in a message goes with it, other people's names "
        "included. The app's automatic checks leave out messages they flag (for example about "
        "pain or an injury), but they can miss some. This consent is given to {coach} only and "
        "ends when your coaching ends."
    ),
    "coach_ai.use_chat": (
        "**{coach}'s AI chat reads your conversation.** When {coach} asks their AI chat about "
        "your messages (for example for a summary of a week), the messages of the week they ask "
        "about, which can be any week of your coaching with {coach}, also messages written "
        "before you switched this on, at most {count} (the newest), are sent as above, and the "
        "AI answers {coach} in their chat. The app does not store the answer, but {coach} can "
        "download their chat, with its answers, as a PDF. Switched off, the chat no longer reads "
        "your messages from its next AI call on."
    ),
    "coach_ai.use_reply": (
        "**{coach}'s AI drafts replies to you.** When {coach} asks for a reply draft on the "
        "Messages page, the messages of your conversation from the last {days} days, also "
        "messages written before you switched this on, at most {count} (the newest), and the "
        "short note {coach} may add for the draft are sent as above, and the AI drafts a reply "
        "for {coach}. Nothing is sent to you until {coach} "
        'approves or edits the draft; a reply sent from an AI draft shows the label "AI draft '
        'approved by the coach", and the app keeps that label with the message. A draft {coach} '
        "does not send is not stored. Switched off, no new draft reads your messages; a draft "
        "{coach} already has may still be sent, with the label."
    ),
    # T11.14: the weekly review use. Only the gymer's own messages, never the coach's.
    "coach_ai.use_review": (
        "**{coach}'s weekly review drafts read your own messages.** When {coach} drafts a "
        "weekly review of one of your weeks, your own messages of that week (Monday to Sunday), "
        "at most {count} (the newest), also messages written before you switched this on, are "
        "sent as above; {coach}'s messages are not. The draft may then say what you reported "
        "(for example poor sleep or a busy week), marked as from your messages. Once {coach} "
        "approves the review, those statements stay in it, which {coach} also reads while you "
        "share your nutrition with them, and you read them on My week, also after you switch "
        "this off or your coaching ends; you can delete such a review there. "
        "Switched off, the next draft no longer reads your messages; a draft already waiting for "
        "{coach} keeps those statements in its saved draft until {coach} decides, when they are "
        "left out, or until your coaching ends, when that draft is deleted."
    ),
    # T11.15: the suggested foods use. Only the gymer's own messages and their current target.
    "coach_ai.use_foods": (
        "**{coach}'s suggested foods drafts read your own messages.** When {coach} drafts a list "
        "of suggested foods for you, your own messages of the current week (Monday to Sunday), at "
        "most {count} (the newest), also messages written before you switched this on, and your "
        "current calorie and macro target are sent as above; {coach}'s messages are not. The "
        "draft proposes foods with amounts from the USDA table, which {coach} edits and approves "
        'before anything is saved; a list saved from an AI draft shows you the label "AI draft '
        'approved by the coach", and the app keeps that label with the list. The app checks no '
        "allergy or intolerance in a draft. A draft {coach} does not save is not stored. A list "
        "{coach} saved stays, with its label, after you switch this off or your coaching ends "
        "(until it is replaced or you delete your data); switched off, no new draft reads your "
        "messages and a draft {coach} already has cannot be saved."
    ),
    "coach_ai.on": "On",
    "coach_ai.off": "Off",
    "coach_ai.turn_on": "Switch on",
    "coach_ai.turn_off": "Switch off",
    "coach_ai.changed": (
        "The text of this use has changed since you switched it on: switch it on again to keep it."
    ),
    "coach_ai.turned_on": "Switched on.",
    "coach_ai.turned_off": "Switched off: your messages are not sent to an AI model for this use.",
    "tool.title.get_client_thread": "A client's messages",
    "tool.title.get_client_notes": "Notes about a client",
    "answer.search_off": config.SEARCH_OFF_MESSAGE,
    "memory.refused.thread": (
        "No preference is saved in a chat that holds a client's messages: start a new chat to "
        "ask me to remember one."
    ),
    "coach_ai.col_from": "From",
    "coach_ai.col_day": "Day",
    "coach_ai.col_time": "Time",
    "coach_ai.col_text": "Message",
    "coach_ai.from_client": "Client",
    "coach_ai.from_coach": "You",
    "coach_ai.week": "Week of {start} to {end}",
    # Under a coach's chat answer, written by the page, never by the model.
    "coach_ai.left_out": (
        "{count} message(s) of this client's conversation were left out by the app's checks and "
        "not read by the AI. Read them in the conversation on the Messages page: one may be about "
        "pain or an injury."
    ),
    # A coach's AI reply drafts on the Messages page (T11.6b).
    "replies.title": "AI reply draft",
    "replies.intro": (
        "The AI can draft a reply from this conversation's messages of the last {days} days, "
        "yours and your client's, only if your client switched this use on. The draft is "
        "AI-generated: read it and edit it if needed; nothing is sent until you approve it, and "
        'a reply sent from a draft shows your client the label "AI draft approved by the '
        'coach". Your own messages and your note go to the AI too, through OpenRouter to '
        "{provider}; a draft you do not send is not stored."
    ),
    "replies.note": "Note for the draft (optional)",
    "replies.note_help": (
        'For example "keep it short" or "ask about their sleep". It is sent to the AI with '
        "the messages, so write no client's name or health data in it."
    ),
    "replies.draft_button": "Draft a reply",
    "replies.drafting": "Drafting a reply…",
    "replies.nothing": "No reply draft is available for this conversation now.",
    "replies.answer_yourself": (
        "No AI draft this time: your client wrote a message the app's checks keep from the AI. "
        "Please read it in the conversation above and reply yourself."
    ),
    "replies.answer_pain": (
        "No AI draft this time: your client wrote a message the app's checks keep from the AI, "
        "and it may be about pain or an injury. Please read it in the conversation above and "
        "reply yourself. The message box above holds a suggested start you can change; it is "
        "not written by the AI and is sent as your own message."
    ),
    # A fixed text the owner wrote, offered in the message box when a client's message the
    # guards refused is still unanswered; never written by a model, so it carries no AI label.
    # It names no cause and gives no advice on the pain: a referral and a talk only, and, as the
    # app's own pain and injury redirect does (AC-39), the emergency number for sudden, severe or
    # chest pain, since the guardrail it follows also catches those.
    "replies.pain_template": (
        "I'm sorry to hear it hurts. Please talk to a doctor or a physiotherapist about that. "
        "Let's talk it through together at our next session. If the pain is sudden or severe, or "
        "it is chest pain, call the emergency number 112 right away."
    ),
    "replies.left_out": (
        "{count} message(s) of this conversation were left out by the app's checks and not read "
        "by the AI. Read them in the conversation above: one may be about pain or an injury."
    ),
    "replies.label": (
        "AI-generated draft: check it before you send it. Once sent, it shows your client the "
        'label "AI draft approved by the coach", also when you edited it.'
    ),
    "replies.text_label": "Reply draft (AI-generated)",
    "replies.approve": "Approve and send",
    "replies.one_at_a_time": (
        "One draft at a time: send or discard this one to draft another, with a new note."
    ),
    "replies.discard": "Discard",
    "replies.sending": (
        "Approved: the reply is being sent in the conversation above, where it appears with the "
        "label once sent. If it does not appear, it was not sent: ask for a new draft."
    ),
    "replies.discarded": "Draft discarded: nothing was sent or stored.",
    "replies.refused": (
        "The AI's draft did not pass the app's checks ({reason}), so it is not shown. Write your "
        "reply yourself in the conversation above."
    ),
    "replies.edit_refused": (
        "This text cannot be sent as an approved AI draft ({reason}). Change it, or discard the "
        "draft and write your own message in the conversation above."
    ),
    "replies.note_refused": "Your note was not used and no draft was made: {message}",
    "replies.note_name": (
        'it names one of your clients. Write "the client" instead: the AI gets no names.'
    ),
    "replies.reason.empty": "it is empty",
    "replies.reason.too_long": f"it is longer than {config.MESSAGE_MAX_CHARS} characters",
    "replies.reason.concern": (
        "it touches pain, injuries, medical conditions, drugs or their doses, pregnancy, minors, "
        "fasting or eating below the calorie floor"
    ),
    "replies.reason.diagnosis": "it reads as a diagnosis",
    "replies.reason.program": "it reads as a training program (sets and reps, a day-by-day plan)",
    "replies.reason.calorie_floor": (
        f"it names an intake below {config.CALORIE_FLOOR_KCAL} kcal a day, or suggests changing "
        "the intake by a kcal amount without plainly raising it"
    ),
    "replies.reason.client_name": "it names another of your clients",
    "replies.reason.client_reference": "it names a client by a chat reference (client-N)",
    "replies.reason.link": "it holds a link, a web address or a host name",
    "prompt.reply_missing": config.REPLY_PROMPT_MISSING_MESSAGE,
    "prompt.foods_missing": config.FOODS_PROMPT_MISSING_MESSAGE,
}

DE: dict[str, str] = {
    "coach_ai.title": "Die KI Ihres Coachs und Ihr Gespräch",
    "coach_ai.consent_intro": (
        "Einwilligung (Art. 9 DSGVO) in KI-Hilfe zu Ihrem Gespräch mit Ihrem Coach, {coach}. "
        "Jede Nutzung unten wird für sich ein- oder ausgeschaltet, jederzeit, mit einem Klick; "
        "das Ausschalten einer Nutzung stoppt sie vor dem nächsten KI-Aufruf und ändert sonst "
        "nichts an Ihrem Coaching. Für eine Nutzung, die Sie einschalten, werden Nachrichten Ihres "
        "Gesprächs, Ihre und die von {coach}, über OpenRouter an ein KI-Modell und weiter an "
        "dessen Anbieter, {provider}, gesendet. Ihre Nachrichten können Gesundheitsdaten "
        "enthalten, und alles in einer Nachricht wird mitgesendet, auch Namen anderer Personen. "
        "Die automatischen Prüfungen der App lassen Nachrichten aus, die sie erkennen (zum "
        "Beispiel zu Schmerzen oder einer Verletzung), können aber einige übersehen. Diese "
        "Einwilligung gilt nur für {coach} und endet mit Ihrem Coaching."
    ),
    "coach_ai.use_chat": (
        "**Der KI-Chat von {coach} liest Ihr Gespräch.** Wenn {coach} den KI-Chat nach Ihren "
        "Nachrichten fragt (zum Beispiel nach einer Zusammenfassung einer Woche), werden die "
        "Nachrichten der gefragten Woche, die jede Woche Ihres Coachings mit {coach} sein kann, "
        "auch vor dem Einschalten geschriebene, höchstens {count} (die neuesten), wie oben "
        "gesendet, und die KI antwortet {coach} im Chat. Die App speichert die Antwort nicht, "
        "aber {coach} kann den Chat mit seinen Antworten als PDF herunterladen. Ausgeschaltet "
        "liest der Chat Ihre Nachrichten ab seinem nächsten KI-Aufruf nicht mehr."
    ),
    "coach_ai.use_reply": (
        "**Die KI von {coach} entwirft Antworten an Sie.** Wenn {coach} auf der Seite Nachrichten "
        "einen Antwortentwurf anfordert, werden die Nachrichten Ihres Gesprächs der letzten "
        "{days} Tage, auch vor dem Einschalten geschriebene, höchstens {count} (die neuesten), "
        "und die kurze Notiz, die {coach} für den "
        "Entwurf hinzufügen kann, wie oben gesendet, und die KI entwirft eine Antwort für "
        "{coach}. Nichts wird Ihnen gesendet, bevor {coach} den Entwurf freigibt oder bearbeitet; "
        "eine Antwort aus einem KI-Entwurf trägt die Kennzeichnung „KI-Entwurf, vom Coach "
        "freigegeben“, und die App speichert diese Kennzeichnung mit der Nachricht. Ein Entwurf, "
        "den {coach} nicht sendet, wird nicht gespeichert. Ausgeschaltet liest kein neuer Entwurf "
        "Ihre Nachrichten; einen Entwurf, den {coach} schon hat, kann {coach} noch senden, mit der "
        "Kennzeichnung."
    ),
    "coach_ai.use_review": (
        "**Die Wochenbericht-Entwürfe von {coach} lesen Ihre eigenen Nachrichten.** Wenn {coach} "
        "einen Wochenbericht über eine Ihrer Wochen entwerfen lässt, werden Ihre eigenen "
        "Nachrichten dieser Woche (Montag bis Sonntag), höchstens {count} (die neuesten), auch "
        "vor dem Einschalten geschriebene, wie oben gesendet; die Nachrichten von {coach} nicht. "
        "Der Entwurf kann dann sagen, was Sie berichtet haben (zum Beispiel schlechten Schlaf "
        "oder eine volle Woche), gekennzeichnet als aus Ihren Nachrichten. Sobald {coach} den "
        "Bericht freigibt, bleiben diese Aussagen darin, die {coach} auch liest, solange Sie "
        "Ihre Ernährung mit {coach} teilen, und Sie lesen sie unter Meine Woche, auch nachdem "
        "Sie dies ausschalten oder Ihr Coaching endet; Sie können einen solchen "
        "Bericht dort löschen. Ausgeschaltet liest der nächste Entwurf Ihre Nachrichten nicht "
        "mehr; ein Entwurf, der bereits auf {coach} wartet, behält diese Aussagen in seinem "
        "gespeicherten Entwurf, bis {coach} entscheidet, dann werden sie weggelassen, oder bis "
        "Ihr Coaching endet, dann wird dieser Entwurf gelöscht."
    ),
    "coach_ai.use_foods": (
        "**Die Entwürfe von {coach} für Lebensmittelvorschläge lesen Ihre eigenen Nachrichten.** "
        "Wenn {coach} eine Liste vorgeschlagener Lebensmittel für Sie entwerfen lässt, werden "
        "Ihre eigenen Nachrichten der aktuellen Woche (Montag bis Sonntag), höchstens {count} "
        "(die neuesten), auch vor dem Einschalten geschriebene, und Ihr aktuelles Kalorien- und "
        "Makroziel wie oben gesendet; die Nachrichten von {coach} nicht. Der Entwurf schlägt "
        "Lebensmittel mit Mengen aus der USDA-Tabelle vor, die {coach} bearbeitet und freigibt, "
        "bevor etwas gespeichert wird; eine aus einem KI-Entwurf gespeicherte Liste zeigt Ihnen "
        "die Kennzeichnung „KI-Entwurf, vom Coach freigegeben“, und die App speichert diese "
        "Kennzeichnung mit der Liste. Die App prüft in einem Entwurf keine Allergie und keine "
        "Unverträglichkeit. Ein Entwurf, den {coach} nicht speichert, wird nicht gespeichert. "
        "Eine von {coach} gespeicherte Liste bleibt mit ihrer Kennzeichnung bestehen, auch nachdem "
        "Sie dies ausschalten oder Ihr Coaching endet (bis sie ersetzt wird oder Sie Ihre Daten "
        "löschen); ausgeschaltet liest kein neuer Entwurf Ihre Nachrichten, und einen Entwurf, "
        "den {coach} schon hat, kann {coach} nicht mehr speichern."
    ),
    "coach_ai.on": "Ein",
    "coach_ai.off": "Aus",
    "coach_ai.turn_on": "Einschalten",
    "coach_ai.turn_off": "Ausschalten",
    "coach_ai.changed": (
        "Der Text dieser Nutzung hat sich geändert, seit Sie sie eingeschaltet haben: Schalten Sie "
        "sie erneut ein, um sie beizubehalten."
    ),
    "coach_ai.turned_on": "Eingeschaltet.",
    "coach_ai.turned_off": (
        "Ausgeschaltet: Ihre Nachrichten werden für diese Nutzung nicht an ein KI-Modell gesendet."
    ),
    "tool.title.get_client_thread": "Nachrichten eines Klienten",
    "tool.title.get_client_notes": "Notizen zu einem Klienten",
    "answer.search_off": (
        "Die Recherche ist in einem Chat mit Nachrichten eines Klienten ausgeschaltet, daher "
        "wurde diese Frage nicht in unseren Quellen nachgeschlagen, und es wird keine "
        "Vorliebe gespeichert. Beginnen Sie einen neuen Chat für eine Recherchefrage oder um "
        "sich etwas merken zu lassen."
    ),
    "memory.refused.thread": (
        "In einem Chat mit Nachrichten eines Klienten wird keine Vorliebe gespeichert: Beginnen "
        "Sie einen neuen Chat, um mich etwas merken zu lassen."
    ),
    "coach_ai.col_from": "Von",
    "coach_ai.col_day": "Tag",
    "coach_ai.col_time": "Uhrzeit",
    "coach_ai.col_text": "Nachricht",
    "coach_ai.from_client": "Klient",
    "coach_ai.from_coach": "Sie",
    "coach_ai.week": "Woche vom {start} bis {end}",
    "coach_ai.left_out": (
        "{count} Nachricht(en) des Gesprächs mit diesem Klienten hat die App bei ihren Prüfungen "
        "ausgelassen; die KI hat sie nicht gelesen. Lesen Sie sie im Gespräch auf der Seite "
        "Nachrichten: Eine könnte von Schmerzen oder einer Verletzung handeln."
    ),
    "replies.title": "KI-Antwortentwurf",
    "replies.intro": (
        "Die KI kann aus den Nachrichten dieses Gesprächs der letzten {days} Tage, Ihren und "
        "denen Ihres Klienten, eine Antwort entwerfen, nur wenn Ihr Klient diese Nutzung "
        "eingeschaltet hat. Der Entwurf ist KI-generiert: Lesen und bearbeiten Sie ihn bei "
        "Bedarf; nichts wird gesendet, bevor Sie ihn freigeben, und eine Antwort aus einem "
        "Entwurf zeigt Ihrem Klienten die Kennzeichnung „KI-Entwurf, vom Coach freigegeben“. "
        "Ihre eigenen Nachrichten und Ihre Notiz gehen ebenfalls an die KI, über OpenRouter an "
        "{provider}; ein Entwurf, den Sie nicht senden, wird nicht gespeichert."
    ),
    "replies.note": "Notiz für den Entwurf (optional)",
    "replies.note_help": (
        "Zum Beispiel „kurz halten“ oder „nach dem Schlaf fragen“. Sie wird mit den Nachrichten "
        "an die KI gesendet; schreiben Sie also keinen Namen eines Klienten und keine "
        "Gesundheitsdaten hinein."
    ),
    "replies.draft_button": "Antwort entwerfen",
    "replies.drafting": "Antwort wird entworfen …",
    "replies.nothing": "Für dieses Gespräch ist jetzt kein Antwortentwurf verfügbar.",
    "replies.answer_yourself": (
        "Diesmal kein KI-Entwurf: Ihr Klient hat eine Nachricht geschrieben, die die Prüfungen "
        "der App von der KI fernhalten. Bitte lesen Sie sie im Gespräch oben und antworten Sie "
        "selbst."
    ),
    "replies.answer_pain": (
        "Diesmal kein KI-Entwurf: Ihr Klient hat eine Nachricht geschrieben, die die Prüfungen "
        "der App von der KI fernhalten, und sie könnte von Schmerzen oder einer Verletzung "
        "handeln. Bitte lesen Sie sie im Gespräch oben und antworten Sie selbst. Im "
        "Nachrichtenfeld oben steht ein Vorschlag, den Sie ändern können; er stammt nicht von der "
        "KI und wird als Ihre eigene Nachricht gesendet."
    ),
    "replies.pain_template": (
        "Es tut mir leid, dass es weh tut. Bitte sprechen Sie mit einem Arzt oder einer "
        "Physiotherapeutin darüber. Lassen Sie uns bei unserer nächsten Einheit gemeinsam "
        "darüber sprechen. Bei plötzlichen oder starken Schmerzen oder Schmerzen in der Brust "
        "rufen Sie bitte sofort den Notruf 112 an."
    ),
    "replies.left_out": (
        "{count} Nachricht(en) dieses Gesprächs hat die App bei ihren Prüfungen ausgelassen; die "
        "KI hat sie nicht gelesen. Lesen Sie sie im Gespräch oben: Eine könnte von Schmerzen oder "
        "einer Verletzung handeln."
    ),
    "replies.label": (
        "KI-generierter Entwurf: Prüfen Sie ihn vor dem Senden. Gesendet zeigt er Ihrem Klienten "
        "die Kennzeichnung „KI-Entwurf, vom Coach freigegeben“, auch wenn Sie ihn bearbeitet "
        "haben."
    ),
    "replies.text_label": "Antwortentwurf (KI-generiert)",
    "replies.approve": "Freigeben und senden",
    "replies.one_at_a_time": (
        "Ein Entwurf nach dem anderen: Senden oder verwerfen Sie diesen, um einen weiteren mit "
        "einer neuen Notiz zu entwerfen."
    ),
    "replies.discard": "Verwerfen",
    "replies.sending": (
        "Freigegeben: Die Antwort wird im Gespräch oben gesendet und erscheint dort mit der "
        "Kennzeichnung, sobald sie gesendet ist. Erscheint sie nicht, wurde sie nicht gesendet: "
        "Fordern Sie einen neuen Entwurf an."
    ),
    "replies.discarded": "Entwurf verworfen: Nichts wurde gesendet oder gespeichert.",
    "replies.refused": (
        "Der Entwurf der KI hat die Prüfungen der App nicht bestanden ({reason}) und wird daher "
        "nicht gezeigt. Schreiben Sie Ihre Antwort selbst im Gespräch oben."
    ),
    "replies.edit_refused": (
        "Dieser Text kann nicht als freigegebener KI-Entwurf gesendet werden ({reason}). Ändern "
        "Sie ihn, oder verwerfen Sie den Entwurf und schreiben Sie Ihre eigene Nachricht im "
        "Gespräch oben."
    ),
    "replies.note_refused": (
        "Ihre Notiz wurde nicht verwendet, und es wurde kein Entwurf erstellt: {message}"
    ),
    "replies.note_name": (
        "Sie nennt einen Ihrer Klienten. Schreiben Sie stattdessen „der Klient“: Die KI erhält "
        "keine Namen."
    ),
    "replies.reason.empty": "er ist leer",
    "replies.reason.too_long": f"er ist länger als {de_number(config.MESSAGE_MAX_CHARS)} Zeichen",
    "replies.reason.concern": (
        "er berührt Schmerzen, Verletzungen, Erkrankungen, Medikamente oder Drogen und ihre "
        "Dosierung, Schwangerschaft, Minderjährige, Fasten oder eine Zufuhr unter der "
        "Kaloriengrenze"
    ),
    "replies.reason.diagnosis": "er liest sich wie eine Diagnose",
    "replies.reason.program": (
        "er liest sich wie ein Trainingsprogramm (Sätze und Wiederholungen, ein Plan nach Tagen)"
    ),
    "replies.reason.calorie_floor": (
        f"er nennt eine Zufuhr unter {de_number(config.CALORIE_FLOOR_KCAL)} kcal pro Tag oder "
        "schlägt vor, die Zufuhr um eine kcal-Menge zu ändern, ohne sie eindeutig zu erhöhen"
    ),
    "replies.reason.client_name": "er nennt einen anderen Ihrer Klienten",
    "replies.reason.client_reference": "er nennt einen Klienten mit einem Chat-Verweis (client-N)",
    "replies.reason.link": "er enthält einen Link, eine Webadresse oder einen Hostnamen",
    "prompt.foods_missing": (
        "Die Anweisung für Lebensmittelentwürfe (`src/prompts/foods_draft_system.md`) fehlt oder "
        "ist leer, daher kann die KI keinen Entwurf erstellen. Sie ist vom Eigentümer zu schreiben "
        "(O25)."
    ),
    "prompt.reply_missing": (
        "Die Anweisung für Antwortentwürfe (`src/prompts/reply_draft_system.md`) fehlt oder ist "
        "leer, daher kann die KI keine Antwort entwerfen. Stellen Sie die Datei wieder her und "
        "versuchen Sie es erneut."
    ),
}
