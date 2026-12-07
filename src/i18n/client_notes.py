"""The texts of consent (e), the coach's AI keeping notes about the gymer (T11.16)."""

EN: dict[str, str] = {
    "client_notes.title": "Your coach's notes about you",
    # Consent (e) of docs/PRD.md. Its version (src/client_notes.py) changes when the text changes,
    # so the gymer is asked again. The coach's name is shown, never part of the version.
    "client_notes.consent": (
        "Consent (Art. 9 GDPR) to your coach's AI keeping notes about you, given to {coach} "
        "only. With it, {coach}'s AI may draft short notes from your own messages, never from "
        "{coach}'s: a food you like or dislike, when you eat or train, your equipment, or the "
        "context of a goal. To draft them, your own messages of your conversation with {coach} "
        "are sent through OpenRouter to an AI model and on to the model's provider, "
        "{provider}. Your messages can hold health data, and everything in a message goes with "
        "it, other people's names included; the app's automatic checks leave out messages they "
        "flag (for example about pain or an injury), but they can miss some. A note is kept "
        "only after {coach} approves it, and it is labelled as drafted by AI and approved by "
        "the coach. A note about food can reveal health or beliefs (a vegetarian or halal diet, "
        "for instance). The app's automatic checks keep allergies, intolerances, conditions "
        "and injuries out of notes, but they can miss some: a list without them says nothing "
        "about them. Once kept, {coach}'s notes about you are sent, as "
        "above, to the AI in {coach}'s AI chat, in the drafts of your weekly review and, when "
        "it is available, in the drafts of suggested foods for you; nobody else's AI reads "
        "them. You read every note on My data and can delete any of them; deleting one also "
        "deletes a weekly review draft waiting for {coach} that used notes. Refusing or "
        "switching this off changes nothing else in your coaching. Switching it off, or the "
        "end of your coaching, deletes {coach}'s notes about you at once, and a weekly review "
        "draft waiting for {coach} that used them is deleted; a draft of suggested foods "
        "waiting for {coach} is dropped when {coach} decides. A weekly review statement or a "
        "list of suggested foods made while the notes existed stays after they are deleted; "
        "you can delete such a weekly review whole on My week."
    ),
    "client_notes.allow": "Allow notes",
    "client_notes.stop": "Stop notes",
    "client_notes.on": "Notes: on",
    "client_notes.off": "Notes: off",
    "client_notes.changed": (
        "The text of this consent has changed since you gave it: give it again to keep it. "
        "Until you do, neither your coach nor the AI reads the notes kept about you; they stay "
        "until you stop notes or your coaching ends, and giving the consent again uses them "
        "again."
    ),
    "client_notes.given": "Consent given.",
    "client_notes.withdrawn": "Consent withdrawn: the notes about you are deleted.",
}

DE: dict[str, str] = {
    "client_notes.title": "Die Notizen Ihres Coachs über Sie",
    "client_notes.consent": (
        "Einwilligung (Art. 9 DSGVO) darin, dass die KI Ihres Coachs Notizen über Sie führt, "
        "nur an {coach} erteilt. Damit darf die KI von {coach} aus Ihren eigenen Nachrichten, "
        "nie aus denen von {coach}, kurze Notizen entwerfen: ein Lebensmittel, das Sie mögen "
        "oder nicht mögen, wann Sie essen oder trainieren, Ihre Ausstattung oder den "
        "Hintergrund eines Ziels. Dafür werden Ihre eigenen Nachrichten aus Ihrem Gespräch mit "
        "{coach} über OpenRouter an ein KI-Modell und weiter an den Anbieter des Modells, "
        "{provider}, gesendet. Ihre Nachrichten können Gesundheitsdaten enthalten, und alles in"
        " einer Nachricht geht mit, auch die Namen anderer Personen; die automatischen "
        "Prüfungen der App lassen Nachrichten weg, die sie beanstanden (zum Beispiel zu "
        "Schmerzen oder einer Verletzung), können aber manche übersehen. Eine Notiz wird erst "
        "gespeichert, nachdem {coach} sie freigegeben hat, und sie ist als von der KI entworfen"
        " und vom Coach freigegeben gekennzeichnet. Eine Notiz zum Essen kann Gesundheit oder "
        "Überzeugungen verraten (zum Beispiel eine vegetarische oder halal Ernährung). Die "
        "automatischen Prüfungen der App halten Allergien, Unverträglichkeiten, Erkrankungen "
        "und Verletzungen aus Notizen heraus, können aber manche übersehen: eine Liste ohne sie"
        " sagt darüber nichts aus. Einmal gespeichert, werden die Notizen von {coach} über Sie,"
        " wie oben, an die KI im KI-Chat von {coach}, in den Entwürfen Ihrer Wochenauswertung "
        "und, sobald verfügbar, in den Entwürfen vorgeschlagener Lebensmittel für Sie gesendet;"
        " die KI anderer liest sie nicht. Sie lesen jede Notiz unter Meine Daten und können "
        "jede löschen; das Löschen einer Notiz löscht auch einen Entwurf der Wochenauswertung, "
        "der auf {coach} wartet und Notizen genutzt hat. Wenn Sie ablehnen oder dies "
        "ausschalten, ändert sich sonst nichts an Ihrem Coaching. Schalten Sie es aus oder "
        "endet Ihr Coaching, werden die Notizen von {coach} über Sie sofort gelöscht, und ein "
        "Entwurf der Wochenauswertung, der auf {coach} wartet und sie genutzt hat, wird "
        "gelöscht; ein wartender Entwurf vorgeschlagener Lebensmittel wird verworfen, sobald "
        "{coach} entscheidet. Eine Aussage der Wochenauswertung oder eine Liste vorgeschlagener"
        " Lebensmittel, die entstand, solange die Notizen bestanden, bleibt nach dem Löschen "
        "bestehen; eine solche Wochenauswertung können Sie unter Meine Woche ganz löschen."
    ),
    "client_notes.allow": "Notizen erlauben",
    "client_notes.stop": "Notizen beenden",
    "client_notes.on": "Notizen: ein",
    "client_notes.off": "Notizen: aus",
    "client_notes.changed": (
        "Der Text dieser Einwilligung hat sich seit Ihrer Zustimmung geändert: erteilen Sie sie "
        "erneut, um sie zu behalten. Bis dahin liest weder Ihr Coach noch die KI die Notizen "
        "über Sie; sie bleiben gespeichert, bis Sie die Notizen beenden oder Ihr Coaching "
        "endet, und mit Ihrer erneuten Einwilligung werden sie wieder genutzt."
    ),
    "client_notes.given": "Einwilligung erteilt.",
    "client_notes.withdrawn": "Einwilligung widerrufen: die Notizen über Sie sind gelöscht.",
}
