"""UI text for dish suggestions for a meal of the coach's plan (T11.9), in English and German."""

EN: dict[str, str] = {
    "dishes.title": "Dish ideas for a meal",
    "dishes.intro": (
        "Pick a meal of your coach's plan to see dishes made from its foods: your coach's own "
        "recipes first, scaled to the plan's grams, then, with your consent below, well-known "
        "dishes an AI model names from part of the meal's foods. The app checks every dish's "
        "foods, grams and energy before you see it (not allergens), and nothing is logged until "
        "you approve it."
    ),
    "dishes.consent_text": (
        "Consent (Art. 9 GDPR) to AI dish suggestions from your coach's meal plan. When you ask "
        "for dishes for a meal and fewer than {count} of your coach's recipes fit it, the meal's "
        "slot (breakfast, lunch, dinner or snack) and its foods with their grams from your "
        "coach's plan, with the language the page is shown in and nothing else about you, are "
        "sent to an AI model through OpenRouter and on to the model's provider, {provider}, "
        "which names dishes for the app to check. OpenRouter and {provider} handle them under "
        "their own terms, which can let them keep them for a time (for example to check for "
        "abuse). A meal plan can say "
        "something about your health or beliefs (for example gluten-free or halal foods). "
        "Your coach's recipes are never sent. You can withdraw this consent at any time with one "
        "click: that stops the next AI suggestion. Without it, only your coach's recipes are "
        "suggested, and nothing else in the app changes."
    ),
    "dishes.consent_title": "Your consent to AI dish suggestions",
    "dishes.consent_give": "Give this consent",
    "dishes.consent_withdraw": "Withdraw this consent",
    "dishes.consent_given": "You gave this consent.",
    "dishes.consent_changed": (
        "The text of this consent has changed since you agreed to it: give it again for AI dish "
        "suggestions."
    ),
    "dishes.consent_withdrawn": (
        "Consent withdrawn: your coach's plan is not sent to an AI model; only your coach's "
        "recipes are suggested."
    ),
    "dishes.meal": "Meal",
    "dishes.button": "Suggest dishes",
    "dishes.button_help": (
        "Shows up to {count} dishes for the meal: your coach's recipes first, then, with your "
        "consent, dishes an AI model names."
    ),
    "dishes.limit_line": (
        "AI suggestions left today: {left} of {limit}. A suggestion counts once the AI model is "
        "asked, even if the call fails or no dish passes the app's checks; your coach's recipes "
        "alone never count."
    ),
    "dishes.note.no_consent": "Without your consent above, no AI dish is suggested.",
    "dishes.note.prompt_missing": (
        "The AI's instruction for dish suggestions is missing, so no AI dish is suggested."
    ),
    "dishes.note.daily_limit": (
        "You have used today's {limit} AI suggestions, so no AI dish is suggested. More tomorrow."
    ),
    "dishes.note.rate_window": (
        "Too many AI requests in a short time, so no AI dish is suggested. Wait up to {window} "
        "seconds after your last AI request, then try again."
    ),
    "dishes.note.session_limit": (
        "This session's limit of AI requests is reached, so no AI dish is suggested."
    ),
    "dishes.note.rate_day": (
        "Today's limit of AI requests is reached, so no AI dish is suggested. It starts again at "
        "midnight (Berlin time)."
    ),
    "dishes.note.limit_unavailable": (
        "Your limit of AI requests could not be checked, so no AI dish is suggested. Please try "
        "again later."
    ),
    "dishes.note.model_setup": (
        "The AI model could not be asked, so no AI dish is suggested (this did not count as one "
        "of today's AI suggestions)."
    ),
    "dishes.note.model_error": (
        "The AI model gave no usable answer, so no AI dish is suggested (this counted as one of "
        "today's AI suggestions)."
    ),
    "dishes.note.food_table": (
        "The app could not check the AI's dishes, so none of them is shown (this counted as one "
        "of today's AI suggestions)."
    ),
    "dishes.note.all_dropped": (
        "None of the AI's dishes passed the app's checks, so none of them is shown."
    ),
    "dishes.dropped": "Dishes that did not pass the app's checks and are not shown: {count}.",
    "dishes.nothing": "No dish fits this meal of your coach's plan.",
    "dishes.no_plan": "This meal is no longer in your coach's plan.",
    "dishes.changed": (
        "Your coach's plan or recipe changed since the suggestion, so nothing was logged. Ask for "
        "dishes again."
    ),
    "dishes.not_found": "Nothing was logged: your coach's plan is no longer available.",
    "dishes.logged": "Entries logged for the dish: {count}.",
    "dishes.log_invalid": "This dish cannot be logged as it is. Pick another day or dish.",
    "dishes.recipe_label": "Your coach's recipe, at {portion}× its amounts",
    "dishes.ai_label": (
        "Named by an AI model ({provider} through OpenRouter). The foods and grams are from your "
        "coach's plan and were checked by the app; the values come from the USDA table. The app "
        "checks only foods, grams and energy, not allergens or intolerances: the basics and the "
        "recipes you find on YouTube may add other ingredients."
    ),
    "dishes.food_line": "{food}: {grams} g",
    "dishes.usda_note": "The dishes' values come from the USDA table, worked out by the app.",
    "dishes.basics_line": "Plus basics, not counted or logged: {basics}",
    "dishes.basic.water": "water",
    "dishes.basic.salt": "salt",
    "dishes.basic.black pepper": "black pepper",
    "dishes.basic.dried herbs": "dried herbs",
    "dishes.basic.ground spices": "ground spices",
    "dishes.totals": "{kcal} kcal · protein {protein} g · carbs {carbs} g · fat {fat} g",
    "dishes.day_with": "Your plan's day with this dish in place of the meal: {kcal} kcal.",
    "dishes.pick": "Pick this dish",
    "dishes.stop": "Close the suggestions",
    "dishes.youtube": "Find recipes on YouTube",
    "dishes.youtube_help": (
        "Opens YouTube (Google) in a new tab and searches for the dish's name; Google receives "
        "that search."
    ),
    "dishes.confirm_title": "Log this dish?",
    "dishes.day": "Day",
    "dishes.approve": "Log it",
    "dishes.back": "Back to the dishes",
    "dishes.rate": "How did you like your coach's recipe?",
    # After the stars, a comment for the coach or none (T11.25).
    "dishes.comment_skip": "No comment",
}

DE: dict[str, str] = {
    "dishes.title": "Gerichte für eine Mahlzeit",
    "dishes.intro": (
        "Wählen Sie eine Mahlzeit aus dem Plan Ihres Coachs, um Gerichte aus ihren Lebensmitteln "
        "zu sehen: zuerst die eigenen Rezepte Ihres Coachs, auf die Gramm des Plans skaliert, "
        "dann, mit Ihrer Einwilligung unten, bekannte Gerichte, die ein KI-Modell aus einem Teil "
        "der Lebensmittel der Mahlzeit nennt. Die App prüft Lebensmittel, Gramm und Energie jedes "
        "Gerichts, bevor Sie es sehen (keine Allergene), und nichts wird eingetragen, bevor Sie es "
        "bestätigen."
    ),
    "dishes.consent_text": (
        "Einwilligung (Art. 9 DSGVO) in KI-Gerichtsvorschläge aus dem Ernährungsplan Ihres Coachs. "
        "Wenn Sie Gerichte für eine Mahlzeit anfragen und weniger als {count} Rezepte Ihres "
        "Coachs dazu passen, werden die Mahlzeit (Frühstück, Mittagessen, Abendessen oder Snack) "
        "und ihre Lebensmittel mit ihren Grammangaben aus dem Plan Ihres Coachs, mit der Sprache, "
        "in der die Seite angezeigt wird, und sonst nichts über Sie, über OpenRouter an ein "
        "KI-Modell und weiter an dessen Anbieter, {provider}, gesendet, der Gerichte nennt, die "
        "die App prüft. OpenRouter und {provider} verarbeiten sie nach ihren eigenen "
        "Bedingungen, die ihnen erlauben können, sie eine Zeit lang aufzubewahren (zum Beispiel "
        "zur Prüfung auf Missbrauch). Ein Ernährungsplan kann etwas über Ihre Gesundheit "
        "oder Ihre Überzeugungen aussagen (zum Beispiel glutenfreie oder halale Lebensmittel). "
        "Die Rezepte Ihres Coachs werden nie gesendet. Sie können diese Einwilligung jederzeit "
        "mit einem Klick widerrufen: Das stoppt den nächsten KI-Vorschlag. Ohne sie werden nur "
        "die Rezepte Ihres Coachs vorgeschlagen, und sonst ändert sich nichts in der App."
    ),
    "dishes.consent_title": "Ihre Einwilligung in KI-Gerichtsvorschläge",
    "dishes.consent_give": "Einwilligung erteilen",
    "dishes.consent_withdraw": "Einwilligung widerrufen",
    "dishes.consent_given": "Sie haben diese Einwilligung erteilt.",
    "dishes.consent_changed": (
        "Der Text dieser Einwilligung hat sich geändert, seit Sie zugestimmt haben: Erteilen Sie "
        "sie erneut für KI-Gerichtsvorschläge."
    ),
    "dishes.consent_withdrawn": (
        "Einwilligung widerrufen: Der Plan Ihres Coachs wird nicht an ein KI-Modell gesendet; "
        "es werden nur die Rezepte Ihres Coachs vorgeschlagen."
    ),
    "dishes.meal": "Mahlzeit",
    "dishes.button": "Gerichte vorschlagen",
    "dishes.button_help": (
        "Zeigt bis zu {count} Gerichte für die Mahlzeit: zuerst die Rezepte Ihres Coachs, dann, "
        "mit Ihrer Einwilligung, Gerichte, die ein KI-Modell nennt."
    ),
    "dishes.limit_line": (
        "Verbleibende KI-Vorschläge heute: {left} von {limit}. Ein Vorschlag zählt, sobald das "
        "KI-Modell angefragt wird, auch wenn die Anfrage scheitert oder kein Gericht die "
        "Prüfungen der App besteht; die Rezepte Ihres Coachs allein zählen nie."
    ),
    "dishes.note.no_consent": ("Ohne Ihre Einwilligung oben wird kein KI-Gericht vorgeschlagen."),
    "dishes.note.prompt_missing": (
        "Die Anweisung der KI für Gerichtsvorschläge fehlt, daher wird kein KI-Gericht "
        "vorgeschlagen."
    ),
    "dishes.note.daily_limit": (
        "Sie haben die {limit} KI-Vorschläge von heute verbraucht, daher wird kein KI-Gericht "
        "vorgeschlagen. Morgen gibt es neue."
    ),
    "dishes.note.rate_window": (
        "Zu viele KI-Anfragen in kurzer Zeit, daher wird kein KI-Gericht vorgeschlagen. Warten "
        "Sie bis zu {window} Sekunden nach Ihrer letzten KI-Anfrage und versuchen Sie es dann "
        "erneut."
    ),
    "dishes.note.session_limit": (
        "Das Limit an KI-Anfragen dieser Sitzung ist erreicht, daher wird kein KI-Gericht "
        "vorgeschlagen."
    ),
    "dishes.note.rate_day": (
        "Das heutige Limit an KI-Anfragen ist erreicht, daher wird kein KI-Gericht vorgeschlagen. "
        "Es beginnt um Mitternacht (Berliner Zeit) neu."
    ),
    "dishes.note.limit_unavailable": (
        "Ihr Limit an KI-Anfragen konnte nicht geprüft werden, daher wird kein KI-Gericht "
        "vorgeschlagen. Bitte versuchen Sie es später erneut."
    ),
    "dishes.note.model_setup": (
        "Das KI-Modell konnte nicht angefragt werden, daher wird kein KI-Gericht vorgeschlagen "
        "(dies zählte nicht als einer der KI-Vorschläge von heute)."
    ),
    "dishes.note.model_error": (
        "Das KI-Modell gab keine verwendbare Antwort, daher wird kein KI-Gericht vorgeschlagen "
        "(dies zählte als einer der KI-Vorschläge von heute)."
    ),
    "dishes.note.food_table": (
        "Die App konnte die Gerichte der KI nicht prüfen, daher wird keines gezeigt (dies zählte "
        "als einer der KI-Vorschläge von heute)."
    ),
    "dishes.note.all_dropped": (
        "Keines der Gerichte der KI hat die Prüfungen der App bestanden, daher wird keines gezeigt."
    ),
    "dishes.dropped": (
        "Gerichte, die die Prüfungen der App nicht bestanden haben und nicht gezeigt werden: "
        "{count}."
    ),
    "dishes.nothing": "Kein Gericht passt zu dieser Mahlzeit im Plan Ihres Coachs.",
    "dishes.no_plan": "Diese Mahlzeit ist nicht mehr im Plan Ihres Coachs.",
    "dishes.changed": (
        "Der Plan oder ein Rezept Ihres Coachs hat sich seit dem Vorschlag geändert, daher wurde "
        "nichts eingetragen. Fragen Sie erneut nach Gerichten."
    ),
    "dishes.not_found": (
        "Es wurde nichts eingetragen: Der Plan Ihres Coachs ist nicht mehr verfügbar."
    ),
    "dishes.logged": "Für das Gericht eingetragene Einträge: {count}.",
    "dishes.log_invalid": (
        "Dieses Gericht kann so nicht eingetragen werden. Wählen Sie einen anderen Tag oder ein "
        "anderes Gericht."
    ),
    "dishes.recipe_label": "Rezept Ihres Coachs, mit {portion}× seiner Mengen",
    "dishes.ai_label": (
        "Von einem KI-Modell ({provider} über OpenRouter) genannt. Die Lebensmittel und "
        "Grammangaben stammen aus dem Plan Ihres Coachs und wurden von der App geprüft; die Werte "
        "stammen aus der USDA-Tabelle. Die App prüft nur Lebensmittel, Gramm und Energie, keine "
        "Allergene oder Unverträglichkeiten: Die Grundzutaten und die Rezepte, die Sie auf YouTube "
        "finden, können weitere Zutaten hinzufügen."
    ),
    "dishes.food_line": "{food}: {grams} g",
    "dishes.usda_note": (
        "Die Werte der Gerichte stammen aus der USDA-Tabelle und werden von der App berechnet."
    ),
    "dishes.basics_line": "Dazu Grundzutaten, nicht gezählt oder eingetragen: {basics}",
    "dishes.basic.water": "Wasser",
    "dishes.basic.salt": "Salz",
    "dishes.basic.black pepper": "schwarzer Pfeffer",
    "dishes.basic.dried herbs": "getrocknete Kräuter",
    "dishes.basic.ground spices": "gemahlene Gewürze",
    "dishes.totals": ("{kcal} kcal · Eiweiß {protein} g · Kohlenhydrate {carbs} g · Fett {fat} g"),
    "dishes.day_with": (
        "Der Tag Ihres Plans mit diesem Gericht anstelle der Mahlzeit: {kcal} kcal."
    ),
    "dishes.pick": "Dieses Gericht wählen",
    "dishes.stop": "Vorschläge schließen",
    "dishes.youtube": "Rezepte auf YouTube finden",
    "dishes.youtube_help": (
        "Öffnet YouTube (Google) in einem neuen Tab und sucht nach dem Namen des Gerichts; Google "
        "erhält diese Suche."
    ),
    "dishes.confirm_title": "Dieses Gericht eintragen?",
    "dishes.day": "Tag",
    "dishes.approve": "Eintragen",
    "dishes.back": "Zurück zu den Gerichten",
    "dishes.rate": "Wie hat Ihnen das Rezept Ihres Coachs geschmeckt?",
    "dishes.comment_skip": "Kein Kommentar",
}
