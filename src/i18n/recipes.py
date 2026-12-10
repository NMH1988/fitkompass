"""The texts of the coach's Recipe library and the gymer's Recipes page (T11.8)."""

from src import config
from src.i18n.core import plain

_MIN = config.RATING_MIN_RATERS
_NAME = config.RECIPE_NAME_MAX_CHARS
_STEPS = f"{config.RECIPE_STEPS_MAX_CHARS:,}"
_FOODS = config.MAX_RECIPE_INGREDIENTS
_RECIPES = config.MAX_RECIPES_PER_COACH
# The portion range as the picker shows it ("0.25" to "3", "0,25" bis "3").
_LOW, _HIGH = (plain(bound, "en") for bound in config.RECIPE_PORTION_RANGE)
_LOW_DE, _HIGH_DE = (plain(bound, "de") for bound in config.RECIPE_PORTION_RANGE)
# The video pages a link may open, as the texts name them (T11.11). Written by hand from
# config.VIDEO_LINK_PAGES: change them together (tests/test_store_video_clicks.py checks every
# YouTube host is named).
_PAGES = (
    "youtube.com/watch?v=…, youtube.com/shorts/…, youtube.com/live/… (also on the mobile "
    "site m.youtube.com) or youtu.be/…"
)
_PAGES_DE = (
    "youtube.com/watch?v=…, youtube.com/shorts/…, youtube.com/live/… (auch auf der "
    "mobilen Seite m.youtube.com) oder youtu.be/…"
)
_LINK_CHARS = config.VIDEO_LINK_MAX_CHARS
_COMMENT = config.RATING_COMMENT_MAX_CHARS

EN: dict[str, str] = {
    "page.recipe_library": "Recipe library",
    "page.recipes": "Recipes",
    # The coach's Recipe library.
    "recipes.coach_intro": (
        "Your own recipes: a name, foods from the USDA table with grams, and the steps in your own "
        "words. The clients you are connected with now see them and log one in a click; a client "
        f"who logged a recipe can rate it from 1 to 5 stars. You see a recipe's average only once "
        f"at least {_MIN} clients who share nutrition with you have rated it, never a client's "
        "stars; your clients see the same average and number of ratings beside the recipe's name. "
        "A client may add a comment beside their stars, which you read with their name, so you "
        "see that they rated the recipe. "
        "Recipes are stored in this app's data file on this computer and are not sent to the AI. "
        "Every client you are connected with sees every recipe: do not name a client or write "
        "about anyone's health in it."
    ),
    "recipes.coach_not_checked": (
        "The app does not check a recipe for allergens or intolerances, nor a coach's "
        "qualifications, and your clients are told so."
    ),
    "recipes.none_coach": "You have no recipes yet.",
    "recipes.new": "New recipe",
    "recipes.editing": "Edit: {name}",
    # The form marks what it needs and says what is still missing while it is filled in.
    "recipes.required_note": "Fields marked * are required.",
    "recipes.name_required": "Name *",
    "recipes.steps_required": "Steps *",
    "recipes.foods_required": "Foods *",
    "recipes.still_needed": "To save, still needed: {items}.",
    "recipes.need_name": "a name",
    "recipes.need_steps": "the steps",
    "recipes.need_food": "at least one food",
    "recipes.need_video": "a valid video link (or an empty field)",
    "recipes.steps_help": (
        f"In your own words, up to {_STEPS} characters. Markdown formatting (bold, lists) works; "
        "images and links show as plain text."
    ),
    "recipes.draft_empty": "No foods in the recipe yet.",
    "recipes.add_food": "Add to the recipe",
    "recipes.remove_pick": "Food to take out",
    "recipes.remove_food": "Take out",
    "recipes.save": "Save the recipe",
    "recipes.cancel": "Cancel",
    "recipes.edit": "Edit",
    "recipes.delete": "Delete",
    "recipes.delete_confirm": (
        "Delete this recipe with its ratings? Meals your clients logged from it stay in their "
        "diaries. This cannot be undone."
    ),
    "recipes.delete_yes": "Delete for good",
    "recipes.delete_no": "Keep it",
    "recipes.saved": "Recipe saved.",
    "recipes.deleted": "Recipe deleted.",
    "recipes.refused": "This recipe can no longer be changed.",
    "recipes.invalid": "The recipe could not be saved. Check its name, steps and foods.",
    "recipes.rating_line": "Rated {average} of 5 by {count} clients.",
    "recipes.rating_not_enough": "Not enough ratings yet.",
    "recipes.rating_note_coach": (
        f"Only ratings of clients who share nutrition with you count, from {_MIN} of them. Your "
        "clients see the same average and number of ratings beside the recipe's name."
    ),
    # A recipe's average beside its name, on both pages (T11.29).
    "recipes.stars_label": "{name} · {stars} {average} · {count} ratings",
    # The clients' comments on the coach's page (T11.25).
    "recipes.comments_toggle": "Show clients' comments",
    "recipes.comments_toggle_help": (
        "Shows each recipe's newest comment of every client who shares nutrition with you, with "
        "their name. While this is on, each time the page shows them it reads every such client, "
        "one by one, and records each read in the audit log, as for any read of a client's data. "
        "Comments are not sent to the AI."
    ),
    "recipes.comments_title": "Clients' comments",
    "recipes.comments_none": "No comment from a client who shares nutrition with you.",
    "recipes.comment_earlier": "written about an earlier version",
    # The coach's own video link and its click count (T11.11).
    "recipes.video_link": "Video link (optional)",
    "recipes.video_link_help": (
        "A link to your own video of this recipe, starting with https://: a YouTube video "
        f"({_PAGES}) or a Vimeo video (vimeo.com/ and the video's number). Your clients get a "
        "button that opens it in a new tab; the app shows no video, image or thumbnail from those "
        "sites. A YouTube share ID (si=…), which tells YouTube who shared the link, is removed "
        "when you save. Leave it empty for no video."
    ),
    "recipes.video_help_coach": (
        "Opens your video on {site} in a new tab. Your own clicks here are not counted."
    ),
    "recipes.video_clicks": "Video button clicks: {count}.",
    "recipes.video_clicks_note": (
        "A click is counted when your video is opened through the app's link: a client's button "
        "on their Recipes page, or that link typed into a browser. The count holds no name and "
        "no time, but with only one client it shows that client clicked."
    ),
    "recipes.video_clicks_off": (
        "Video clicks are counted only while the app runs with real-time messages "
        "(`streamlit run serve.py`); right now the button opens the video directly and is not "
        "counted."
    ),
    # Shared by both pages.
    "recipes.food_line": "{food}: {grams} g, {kcal} kcal",
    "recipes.total": (
        "Total: {kcal} kcal, {protein} g protein, {carbs} g carbohydrate, {fat} g fat."
    ),
    "recipes.usda_note": (
        "Energy and nutrients are worked out from the USDA table when the coach saved the recipe."
    ),
    # The gymer's Recipes page.
    "recipes.gymer_intro": (
        "Recipes by {coach}, shared with all their clients. Log one in a click at its own "
        "amounts, or choose a "
        "portion: each food goes into your diary for the day and meal you pick, marked as from "
        "this recipe. After you have logged a recipe you can rate it."
    ),
    "recipes.stars_note": (
        "The stars beside a recipe's name are the average of the newest ratings of your coach's "
        f"clients who share nutrition with your coach, shown once at least {_MIN} of them have "
        "rated it."
    ),
    "recipes.gymer_not_checked": (
        "These are your coach's recipes, not the app's. The app does not check them for allergens "
        "or intolerances, and does not check a coach's qualifications: tell your coach about any "
        "allergy, and see a doctor for a medical diet."
    ),
    "recipes.profile_first": (
        "Save your details on My profile first: the app is for adults, and your age is checked "
        "there. Then your coach's recipes show here."
    ),
    "recipes.no_coach": (
        "You have no recipes. Recipes come from the coach you are connected with. Connect with "
        "your coach on Coach and sharing."
    ),
    "recipes.none_gymer": "Your coach has not written any recipes yet.",
    "recipes.day": "Day",
    "recipes.meal": "Meal",
    "recipes.portion": "Portion",
    "recipes.portion_help": (
        f"1 is the recipe's own amounts; from {_LOW} to {_HIGH} times them, every food alike."
    ),
    "recipes.show_all": "Show all recipes",
    "recipes.find": "Find a recipe",
    "recipes.find_placeholder": "All recipes",
    "recipes.log": "Log this recipe",
    "recipes.pick_meal": "Pick a meal at the top of the page to log this recipe.",
    "recipes.logged": "Recipe logged.",
    "recipes.video": "Watch on {site}",
    "recipes.video_help": (
        "Opens your coach's video on {site} in a new tab; {site} then receives your visit."
    ),
    "recipes.video_help_counted": (
        "Opens your coach's video on {site} in a new tab; {site} then receives your visit. Your "
        "coach sees how many times this button was clicked, never by whom, but with few clients "
        "the count may show that you clicked."
    ),
    "recipes.video_counted_note": (
        "Your coach sees how many times this video button was clicked, never by whom; with few "
        "clients the count may show that you clicked."
    ),
    "recipes.rate": "Your rating",
    "recipes.rated": "Rating saved.",
    "recipes.rate_after_log": "Log this recipe to rate it.",
    "recipes.rating_counts_note": (
        "Your coach and your coach's other clients see only the average and the number of "
        f"ratings beside the recipe's name, never your rating alone, from {_MIN} ratings, and "
        "your rating counts only while you share nutrition with your coach. With few ratings "
        "your coach or another client may still work out your rating, for example from how the "
        "average changes after you rate. If you add a comment, your coach sees with your name that "
        "you rated this recipe. Your rating is deleted if your coach deletes the recipe or their "
        "account."
    ),
    # A comment beside the stars (T11.25), the gymer's own words, read by the coach.
    "recipes.comment": "Your comment (optional)",
    "recipes.comment_yours": "Your comment now:",
    "recipes.comment_label": "Tell your coach what you think of this recipe",
    "recipes.comment_note": (
        "Use made-up data only: do not write real health data. Your comment is stored in this "
        "app's data file. "
        "Your coach reads your comment with your name while you share nutrition with them, so "
        "your coach sees that you rated this recipe. Your stars themselves stay in the average, "
        "but a comment can show your coach how you rated, also when it appears just as the "
        "average changes. Leave out health details you do not want your coach to have. Your "
        'comment is not sent to an AI. You can replace it, or delete it with "Delete my '
        'comment"; it is also deleted with your data, or when your coach deletes the recipe or '
        "their account. If the relationship ends, your coach no longer sees it and the Recipes "
        "page no longer lists the recipe, so the comment is kept until you delete your data; it "
        "shows to this coach again if you connect with them and share nutrition again."
    ),
    "recipes.comment_kept": (
        "No entry in your diary is logged from this recipe any more, so you can no longer replace "
        "this comment; your coach still reads it while you share nutrition with them. You can "
        "delete it."
    ),
    "recipes.comment_save": "Save comment",
    "recipes.comment_replace": "Replace my comment",
    "recipes.comment_delete": "Delete my comment",
    "recipes.comment_saved": "Comment saved.",
    "recipes.comment_deleted": "Comment deleted.",
    # Errors (the codes of diary.DiaryError).
    "recipes.twice": "That food is already in the recipe; change its grams instead.",
    "recipes.name_needed": "Give the recipe a name.",
    "recipes.steps_needed": "Write the recipe's steps.",
    "recipes.too_long": (
        f"Keep the name to {_NAME} characters and the steps to {_STEPS} characters."
    ),
    "recipes.empty": "Add at least one food to the recipe.",
    "recipes.full": f"A recipe holds at most {_FOODS} foods.",
    "recipes.too_many": f"You can keep at most {_RECIPES} recipes; delete one first.",
    "recipes.portion_range": f"Choose a portion from {_LOW} to {_HIGH}.",
    "recipes.video_bad": (
        "The video link must start with https:// and open one video: on YouTube "
        f"{_PAGES}, on Vimeo vimeo.com/ and the video's number; with no port or user name, at "
        f"most {_LINK_CHARS} characters."
    ),
    "recipes.gone": (
        "This recipe is no longer available: your coach deleted it, or you are no longer connected."
    ),
    "recipes.scaled_grams": (
        "At this portion a food would be outside the diary's gram range; choose another portion."
    ),
    "recipes.stars": "Choose from 1 to 5 stars.",
    "recipes.cannot_rate": "You can rate only a recipe of your coach that you have logged.",
    "recipes.comment_empty": "Write your comment first, or leave it out.",
    "recipes.comment_too_long": f"Keep the comment to {_COMMENT} characters.",
    "recipes.cannot_comment": (
        "You can comment only on a recipe of your coach that you have logged and rated."
    ),
}

DE: dict[str, str] = {
    "page.recipe_library": "Rezeptsammlung",
    "page.recipes": "Rezepte",
    "recipes.coach_intro": (
        "Ihre eigenen Rezepte: ein Name, Lebensmittel aus der USDA-Tabelle mit Grammangaben und "
        "die Zubereitung in Ihren eigenen Worten. Die Klienten, mit denen Sie jetzt verbunden "
        "sind, sehen sie und erfassen eines mit einem Klick; wer ein Rezept erfasst hat, kann es "
        f"mit 1 bis 5 Sternen bewerten. Den Durchschnitt eines Rezepts sehen Sie erst, wenn "
        f"mindestens {_MIN} Klienten, die ihre Ernährung mit Ihnen teilen, es bewertet haben, und "
        "nie die Sterne eines Klienten; Ihre Klienten sehen denselben Durchschnitt und dieselbe "
        "Anzahl der Bewertungen neben dem Namen des Rezepts. Ein Klient kann neben seinen Sternen "
        "einen Kommentar hinzufügen, den Sie mit seinem Namen lesen; so sehen Sie, dass er das "
        "Rezept bewertet hat. Rezepte werden in der Datendatei dieser "
        "App auf diesem Computer "
        "gespeichert und nicht an die KI gesendet. Jeder Klient, mit dem Sie verbunden sind, sieht "
        "jedes Rezept: Nennen Sie darin keinen Klienten und schreiben Sie nichts über die "
        "Gesundheit von jemandem."
    ),
    "recipes.coach_not_checked": (
        "Die App prüft Rezepte nicht auf Allergene oder Unverträglichkeiten und prüft die "
        "Qualifikationen eines Coachs nicht; Ihre Klienten werden darauf hingewiesen."
    ),
    "recipes.none_coach": "Sie haben noch keine Rezepte.",
    "recipes.new": "Neues Rezept",
    "recipes.editing": "Bearbeiten: {name}",
    "recipes.required_note": "Mit * markierte Felder sind Pflichtfelder.",
    "recipes.name_required": "Name *",
    "recipes.steps_required": "Zubereitung *",
    "recipes.foods_required": "Lebensmittel *",
    "recipes.still_needed": "Zum Speichern fehlt noch: {items}.",
    "recipes.need_name": "ein Name",
    "recipes.need_steps": "die Zubereitung",
    "recipes.need_food": "mindestens ein Lebensmittel",
    "recipes.need_video": "ein gültiger Videolink (oder ein leeres Feld)",
    "recipes.steps_help": (
        f"In Ihren eigenen Worten, bis zu {_STEPS.replace(',', '.')} Zeichen. Markdown "
        "(fett, Listen) funktioniert; Bilder und Links erscheinen als einfacher Text."
    ),
    "recipes.draft_empty": "Noch keine Lebensmittel im Rezept.",
    "recipes.add_food": "Zum Rezept hinzufügen",
    "recipes.remove_pick": "Lebensmittel zum Entfernen",
    "recipes.remove_food": "Entfernen",
    "recipes.save": "Rezept speichern",
    "recipes.cancel": "Abbrechen",
    "recipes.edit": "Bearbeiten",
    "recipes.delete": "Löschen",
    "recipes.delete_confirm": (
        "Dieses Rezept mit seinen Bewertungen löschen? Mahlzeiten, die Ihre Klienten damit "
        "erfasst haben, bleiben in deren Tagebuch. Das lässt sich nicht rückgängig machen."
    ),
    "recipes.delete_yes": "Endgültig löschen",
    "recipes.delete_no": "Behalten",
    "recipes.saved": "Rezept gespeichert.",
    "recipes.deleted": "Rezept gelöscht.",
    "recipes.refused": "Dieses Rezept kann nicht mehr geändert werden.",
    "recipes.invalid": (
        "Das Rezept konnte nicht gespeichert werden. Prüfen Sie Name, Zubereitung und Lebensmittel."
    ),
    "recipes.rating_line": "Von {count} Klienten mit {average} von 5 Sternen bewertet.",
    "recipes.rating_not_enough": "Noch nicht genug Bewertungen.",
    "recipes.rating_note_coach": (
        f"Es zählen nur Bewertungen von Klienten, die ihre Ernährung mit Ihnen teilen, ab {_MIN} "
        "von ihnen. Ihre Klienten sehen denselben Durchschnitt und dieselbe Anzahl der "
        "Bewertungen neben dem Namen des Rezepts."
    ),
    "recipes.stars_label": "{name} · {stars} {average} · {count} Bewertungen",
    "recipes.comments_toggle": "Kommentare der Klienten zeigen",
    "recipes.comments_toggle_help": (
        "Zeigt zu jedem Rezept den neuesten Kommentar jedes Klienten, der seine Ernährung mit "
        "Ihnen teilt, mit seinem Namen. Solange dies an ist, liest die Seite bei jeder Anzeige "
        "jeden dieser Klienten einzeln und hält jeden Lesezugriff im Prüfprotokoll fest, wie bei "
        "jedem Lesen der Daten eines Klienten. Kommentare werden nicht an die KI gesendet."
    ),
    "recipes.comments_title": "Kommentare der Klienten",
    "recipes.comments_none": "Kein Kommentar eines Klienten, der seine Ernährung mit Ihnen teilt.",
    "recipes.comment_earlier": "zu einer früheren Version geschrieben",
    "recipes.video_link": "Videolink (optional)",
    "recipes.video_link_help": (
        "Ein Link zu Ihrem eigenen Video dieses Rezepts, beginnend mit https://: ein YouTube-"
        f"Video ({_PAGES_DE}) oder ein Vimeo-Video (vimeo.com/ und die Nummer des Videos). Ihre "
        "Klienten erhalten eine Schaltfläche, die es in einem neuen Tab öffnet; die App zeigt kein "
        "Video, Bild oder Vorschaubild dieser Seiten. Eine YouTube-Teilen-Kennung (si=…), die "
        "YouTube zeigt, wer den Link geteilt hat, wird beim Speichern entfernt. Lassen Sie das "
        "Feld leer, wenn es kein Video gibt."
    ),
    "recipes.video_help_coach": (
        "Öffnet Ihr Video auf {site} in einem neuen Tab. Ihre eigenen Klicks hier werden nicht "
        "gezählt."
    ),
    "recipes.video_clicks": "Klicks auf die Video-Schaltfläche: {count}.",
    "recipes.video_clicks_note": (
        "Ein Klick wird gezählt, wenn Ihr Video über den Link der App geöffnet wird: die "
        "Schaltfläche eines Klienten auf seiner Rezepte-Seite oder dieser Link, in einen Browser "
        "eingegeben. Die Zählung enthält keinen Namen und keine Uhrzeit, aber bei nur "
        "einem Klienten zeigt sie, dass dieser geklickt hat."
    ),
    "recipes.video_clicks_off": (
        "Video-Klicks werden nur gezählt, solange die App mit Echtzeit-Nachrichten läuft "
        "(`streamlit run serve.py`); im Moment öffnet die Schaltfläche das Video direkt und wird "
        "nicht gezählt."
    ),
    "recipes.food_line": "{food}: {grams} g, {kcal} kcal",
    "recipes.total": (
        "Summe: {kcal} kcal, {protein} g Protein, {carbs} g Kohlenhydrate, {fat} g Fett."
    ),
    "recipes.usda_note": (
        "Energie und Nährstoffe werden aus der USDA-Tabelle berechnet, als der Coach das Rezept "
        "gespeichert hat."
    ),
    "recipes.gymer_intro": (
        "Rezepte von {coach}, für alle Klienten gleich. Erfassen Sie eines mit einem Klick in "
        "seinen eigenen Mengen oder wählen Sie eine Portion: Jedes Lebensmittel kommt für den Tag "
        "und die Mahlzeit, die Sie wählen, in Ihr Tagebuch, als aus diesem Rezept markiert. Wenn "
        "Sie ein Rezept erfasst haben, können Sie es bewerten."
    ),
    "recipes.stars_note": (
        "Die Sterne neben dem Namen eines Rezepts sind der Durchschnitt der neuesten Bewertungen "
        "der Klienten Ihres Coachs, die ihre Ernährung mit Ihrem Coach teilen, angezeigt, sobald "
        f"mindestens {_MIN} von ihnen es bewertet haben."
    ),
    "recipes.gymer_not_checked": (
        "Das sind die Rezepte Ihres Coachs, nicht der App. Die App prüft sie nicht auf Allergene "
        "oder Unverträglichkeiten und prüft die Qualifikationen eines Coachs nicht: Sagen Sie "
        "Ihrem Coach, wenn Sie eine Allergie haben, und wenden Sie sich für eine medizinische Diät "
        "an eine Ärztin oder einen Arzt."
    ),
    "recipes.profile_first": (
        "Speichern Sie zuerst Ihre Angaben unter Mein Profil: Die App ist für Erwachsene, und Ihr "
        "Alter wird dort geprüft. Danach erscheinen hier die Rezepte Ihres Coachs."
    ),
    "recipes.no_coach": (
        "Sie haben keine Rezepte. Rezepte kommen von dem Coach, mit dem Sie verbunden sind. "
        "Verbinden Sie sich unter „Coach und Freigaben“ mit Ihrem Coach."
    ),
    "recipes.none_gymer": "Ihr Coach hat noch keine Rezepte geschrieben.",
    "recipes.day": "Tag",
    "recipes.meal": "Mahlzeit",
    "recipes.portion": "Portion",
    "recipes.portion_help": (
        f"1 sind die Mengen des Rezepts; von {_LOW_DE} bis "
        f"{_HIGH_DE} mal so viel, alle Lebensmittel gleich."
    ),
    "recipes.show_all": "Alle Rezepte anzeigen",
    "recipes.find": "Rezept suchen",
    "recipes.find_placeholder": "Alle Rezepte",
    "recipes.log": "Dieses Rezept erfassen",
    "recipes.pick_meal": (
        "Wählen Sie oben auf der Seite eine Mahlzeit, um dieses Rezept zu erfassen."
    ),
    "recipes.logged": "Rezept erfasst.",
    "recipes.video": "Auf {site} ansehen",
    "recipes.video_help": (
        "Öffnet das Video Ihres Coachs auf {site} in einem neuen Tab; {site} erhält dann Ihren "
        "Besuch."
    ),
    "recipes.video_help_counted": (
        "Öffnet das Video Ihres Coachs auf {site} in einem neuen Tab; {site} erhält dann Ihren "
        "Besuch. Ihr Coach sieht, wie oft diese Schaltfläche angeklickt wurde, nie von wem, aber "
        "bei wenigen Klienten kann die Zahl zeigen, dass Sie geklickt haben."
    ),
    "recipes.video_counted_note": (
        "Ihr Coach sieht, wie oft diese Video-Schaltfläche angeklickt wurde, nie von wem; bei "
        "wenigen Klienten kann die Zahl zeigen, dass Sie geklickt haben."
    ),
    "recipes.rate": "Ihre Bewertung",
    "recipes.rated": "Bewertung gespeichert.",
    "recipes.rate_after_log": "Erfassen Sie dieses Rezept, um es zu bewerten.",
    "recipes.rating_counts_note": (
        "Ihr Coach und die anderen Klienten Ihres Coachs sehen nur den Durchschnitt und die "
        "Anzahl der Bewertungen neben dem Namen des Rezepts, nie Ihre einzelne Bewertung, ab "
        f"{_MIN} Bewertungen, und Ihre Bewertung zählt nur, solange Sie Ihre Ernährung mit Ihrem "
        "Coach teilen. Bei wenigen Bewertungen können Ihr Coach oder ein anderer Klient Ihre "
        "Bewertung trotzdem erschließen, zum Beispiel daraus, wie sich der Durchschnitt nach "
        "Ihrer Bewertung ändert. Wenn Sie einen Kommentar hinzufügen, sieht Ihr Coach mit Ihrem "
        "Namen, dass Sie dieses Rezept bewertet haben. Ihre Bewertung wird gelöscht, wenn Ihr "
        "Coach das Rezept oder das eigene Konto löscht."
    ),
    "recipes.comment": "Ihr Kommentar (optional)",
    "recipes.comment_yours": "Ihr Kommentar jetzt:",
    "recipes.comment_label": "Sagen Sie Ihrem Coach, was Sie von diesem Rezept halten",
    "recipes.comment_note": (
        "Verwenden Sie nur erfundene Daten: Schreiben Sie keine echten Gesundheitsdaten. Ihr "
        "Kommentar wird in der Datendatei dieser App gespeichert. "
        "Ihr Coach liest Ihren Kommentar mit Ihrem Namen, solange Sie Ihre Ernährung mit Ihrem "
        "Coach teilen, und sieht so, dass Sie dieses Rezept bewertet haben. Ihre Sterne selbst "
        "bleiben im Durchschnitt, aber ein Kommentar kann Ihrem Coach zeigen, wie Sie bewertet "
        "haben, auch wenn er gerade dann erscheint, wenn sich der Durchschnitt ändert. Lassen "
        "Sie Gesundheitsangaben weg, die Ihr Coach nicht haben soll. Ihr Kommentar wird nicht an "
        "eine KI gesendet. Sie können ihn ersetzen oder mit „Meinen Kommentar löschen“ löschen; "
        "er wird auch mit Ihren Daten gelöscht oder wenn Ihr Coach das Rezept oder das eigene "
        "Konto löscht. Endet die Beziehung, sieht Ihr Coach ihn nicht mehr und die Seite "
        "„Rezepte“ zeigt das Rezept nicht mehr; der Kommentar bleibt dann gespeichert, bis Sie "
        "Ihre Daten löschen, und dieser Coach sieht ihn wieder, wenn Sie sich erneut mit ihm "
        "verbinden und Ihre Ernährung teilen."
    ),
    "recipes.comment_kept": (
        "Kein Eintrag in Ihrem Tagebuch stammt mehr aus diesem Rezept, daher können Sie diesen "
        "Kommentar nicht mehr ersetzen; Ihr Coach liest ihn weiter, solange Sie Ihre Ernährung "
        "mit ihm teilen. Sie können ihn löschen."
    ),
    "recipes.comment_save": "Kommentar speichern",
    "recipes.comment_replace": "Meinen Kommentar ersetzen",
    "recipes.comment_delete": "Meinen Kommentar löschen",
    "recipes.comment_saved": "Kommentar gespeichert.",
    "recipes.comment_deleted": "Kommentar gelöscht.",
    "recipes.twice": (
        "Dieses Lebensmittel ist schon im Rezept; ändern Sie stattdessen seine Grammangabe."
    ),
    "recipes.name_needed": "Geben Sie dem Rezept einen Namen.",
    "recipes.steps_needed": "Schreiben Sie die Zubereitung des Rezepts.",
    "recipes.too_long": (
        f"Der Name darf höchstens {_NAME} Zeichen haben, die Zubereitung höchstens "
        f"{_STEPS.replace(',', '.')} Zeichen."
    ),
    "recipes.empty": "Fügen Sie dem Rezept mindestens ein Lebensmittel hinzu.",
    "recipes.full": f"Ein Rezept enthält höchstens {_FOODS} Lebensmittel.",
    "recipes.too_many": (
        f"Sie können höchstens {_RECIPES} Rezepte behalten; löschen Sie zuerst eines."
    ),
    "recipes.portion_range": (f"Wählen Sie eine Portion von {_LOW_DE} bis {_HIGH_DE}."),
    "recipes.video_bad": (
        "Der Videolink muss mit https:// beginnen und ein Video öffnen: auf YouTube "
        f"{_PAGES_DE}, auf Vimeo vimeo.com/ und die Nummer des Videos; ohne Port oder "
        f"Benutzernamen, höchstens {_LINK_CHARS} Zeichen."
    ),
    "recipes.gone": (
        "Dieses Rezept ist nicht mehr verfügbar: Ihr Coach hat es gelöscht, oder Sie sind nicht "
        "mehr verbunden."
    ),
    "recipes.scaled_grams": (
        "Bei dieser Portion läge ein Lebensmittel außerhalb des Grammbereichs des Tagebuchs; "
        "wählen Sie eine andere Portion."
    ),
    "recipes.stars": "Wählen Sie 1 bis 5 Sterne.",
    "recipes.cannot_rate": (
        "Sie können nur ein Rezept Ihres Coachs bewerten, das Sie erfasst haben."
    ),
    "recipes.comment_empty": "Schreiben Sie zuerst Ihren Kommentar, oder lassen Sie ihn weg.",
    "recipes.comment_too_long": f"Der Kommentar darf höchstens {_COMMENT} Zeichen haben.",
    "recipes.cannot_comment": (
        "Sie können nur ein Rezept Ihres Coachs kommentieren, das Sie erfasst und bewertet haben."
    ),
}
