"""The texts of the booking calendar (T11.39): the Calendar page and its notifications."""

from src import config

_HORIZON = config.BOOKING_HORIZON_DAYS
_NOTICE = config.BOOKING_MIN_NOTICE_MINUTES
_MAX_ACTIVE = config.BOOKING_MAX_ACTIVE
_MAX_SLOTS = config.BOOKING_MAX_OPEN_SLOTS

EN: dict[str, str] = {
    "page.calendar": "Calendar",
    "calendar.intro_coach": (
        "Open the times you are free; your clients book one, and you confirm or decline it. "
        "Agree on the place and the kind of session in Messages."
    ),
    "calendar.intro_gymer": (
        "Book one of your coach's free times; it waits for your coach's confirmation. Agree on "
        "the place and the kind of session in Messages."
    ),
    "calendar.privacy": (
        "A booking holds the time, who booked it and when, and each confirm, decline or cancel "
        "with who did it and when. It is stored in this app's data file on this computer: the "
        "coach and the client see it, also after the coaching ended. It is in both exports and "
        "deleted with either side's data. Nothing here is sent to an AI model."
    ),
    "calendar.privacy_coach": (
        "Your current clients see your free times, never who booked a time that is taken."
    ),
    "calendar.month.1": "January",
    "calendar.month.2": "February",
    "calendar.month.3": "March",
    "calendar.month.4": "April",
    "calendar.month.5": "May",
    "calendar.month.6": "June",
    "calendar.month.7": "July",
    "calendar.month.8": "August",
    "calendar.month.9": "September",
    "calendar.month.10": "October",
    "calendar.month.11": "November",
    "calendar.month.12": "December",
    "calendar.title": "{month} {year}",
    "calendar.weekday.0": "Mon",
    "calendar.weekday.1": "Tue",
    "calendar.weekday.2": "Wed",
    "calendar.weekday.3": "Thu",
    "calendar.weekday.4": "Fri",
    "calendar.weekday.5": "Sat",
    "calendar.weekday.6": "Sun",
    "calendar.prev": "Previous month",
    "calendar.next": "Next month",
    "calendar.mark.pending": "Waiting for confirmation",
    "calendar.mark.confirmed": "Confirmed",
    "calendar.mark.free": "Free time",
    "calendar.day_heading": "{weekday}, {day} {month}",
    "calendar.today": "today",
    "calendar.times": "{start}–{end} (Berlin time)",
    "calendar.nothing": "Nothing on this day.",
    "calendar.no_coach": "Connect with a coach to book a time.",
    "calendar.free_coach": "Free",
    "calendar.free_gymer": "Free with {coach}",
    "calendar.status.pending": "waiting for confirmation",
    "calendar.status.confirmed": "confirmed",
    "calendar.status.declined": "declined",
    "calendar.status.cancelled": "cancelled",
    "calendar.status.expired": "not confirmed in time",
    "calendar.status.ended": "closed, the coaching ended",
    "calendar.booking_line": "{name} · {status}",
    "calendar.unknown_name": "a former client",
    "calendar.book": "Book",
    "calendar.confirm": "Confirm",
    "calendar.decline": "Decline",
    "calendar.cancel": "Cancel booking",
    "calendar.withdraw": "Remove",
    "calendar.open_title": "Open free times",
    "calendar.open_day": "Day",
    "calendar.open_from": "From",
    "calendar.open_to": "To",
    "calendar.open_length": "Length of each time",
    "calendar.open_length_value": "{minutes} min",
    "calendar.open_submit": "Open these times",
    "calendar.open_help": (
        f"The span is cut into times of this length (Berlin time), within the next {_HORIZON} days."
    ),
    "calendar.opened": "Free times opened.",
    "calendar.booked": "Booked. Your coach will confirm it.",
    "calendar.confirmed": "Booking confirmed.",
    "calendar.declined": "Booking declined.",
    "calendar.cancelled": "Booking cancelled.",
    "calendar.withdrawn": "Free time removed.",
    "calendar.invalid_span": (
        f"Pick a span in the future, within the next {_HORIZON} days, long enough for one time."
    ),
    "calendar.overlap": "These times overlap times you have opened already.",
    "calendar.too_many_slots": f"You can keep at most {_MAX_SLOTS} free times open.",
    "calendar.slot_booked": "This time holds a booking: cancel or decline it first.",
    "calendar.taken": "This time is no longer free.",
    "calendar.too_late": f"A time must be booked at least {_NOTICE} minutes ahead.",
    "calendar.too_many_bookings": f"You can hold at most {_MAX_ACTIVE} upcoming bookings.",
    "calendar.closed": "This booking can no longer be changed.",
    "calendar.gone": "This time or booking is no longer available.",
    "notifications.booking_requested": "{name} asked to book {when}.",
    "notifications.booking_confirmed": "{name} confirmed your booking of {when}.",
    "notifications.booking_declined": "{name} declined your booking of {when}.",
    "notifications.booking_cancelled": "{name} cancelled the booking of {when}.",
}

DE: dict[str, str] = {
    "page.calendar": "Kalender",
    "calendar.intro_coach": (
        "Geben Sie die Zeiten frei, zu denen Sie können; Ihre Klientinnen und Klienten buchen "
        "eine, und Sie bestätigen oder lehnen sie ab. Ort und Art des Termins vereinbaren Sie "
        "unter Nachrichten."
    ),
    "calendar.intro_gymer": (
        "Buchen Sie eine freie Zeit Ihres Coaches; sie wartet auf die Bestätigung Ihres Coaches. "
        "Ort und Art des Termins vereinbaren Sie unter Nachrichten."
    ),
    "calendar.privacy": (
        "Eine Buchung enthält die Zeit, wer wann gebucht hat und jede Bestätigung, Ablehnung oder "
        "Stornierung mit Person und Zeitpunkt. Sie wird in der Datendatei dieser App auf diesem "
        "Computer gespeichert: Coach und Klient sehen sie, auch nach dem Ende des Coachings. Sie "
        "ist in beiden Exporten und wird mit den Daten einer der beiden Seiten gelöscht. Nichts "
        "hiervon wird an ein KI-Modell gesendet."
    ),
    "calendar.privacy_coach": (
        "Ihre aktuellen Klienten sehen Ihre freien Zeiten, nie, wer eine vergebene Zeit "
        "gebucht hat."
    ),
    "calendar.month.1": "Januar",
    "calendar.month.2": "Februar",
    "calendar.month.3": "März",
    "calendar.month.4": "April",
    "calendar.month.5": "Mai",
    "calendar.month.6": "Juni",
    "calendar.month.7": "Juli",
    "calendar.month.8": "August",
    "calendar.month.9": "September",
    "calendar.month.10": "Oktober",
    "calendar.month.11": "November",
    "calendar.month.12": "Dezember",
    "calendar.title": "{month} {year}",
    "calendar.weekday.0": "Mo",
    "calendar.weekday.1": "Di",
    "calendar.weekday.2": "Mi",
    "calendar.weekday.3": "Do",
    "calendar.weekday.4": "Fr",
    "calendar.weekday.5": "Sa",
    "calendar.weekday.6": "So",
    "calendar.prev": "Vorheriger Monat",
    "calendar.next": "Nächster Monat",
    "calendar.mark.pending": "Wartet auf Bestätigung",
    "calendar.mark.confirmed": "Bestätigt",
    "calendar.mark.free": "Freie Zeit",
    "calendar.day_heading": "{weekday}, {day}. {month}",
    "calendar.today": "heute",
    "calendar.times": "{start}–{end} (Berliner Zeit)",
    "calendar.nothing": "An diesem Tag ist nichts geplant.",
    "calendar.no_coach": "Verbinden Sie sich mit einem Coach, um eine Zeit zu buchen.",
    "calendar.free_coach": "Frei",
    "calendar.free_gymer": "Frei bei {coach}",
    "calendar.status.pending": "wartet auf Bestätigung",
    "calendar.status.confirmed": "bestätigt",
    "calendar.status.declined": "abgelehnt",
    "calendar.status.cancelled": "storniert",
    "calendar.status.expired": "nicht rechtzeitig bestätigt",
    "calendar.status.ended": "geschlossen, das Coaching ist beendet",
    "calendar.booking_line": "{name} · {status}",
    "calendar.unknown_name": "eine frühere Klientin oder ein früherer Klient",
    "calendar.book": "Buchen",
    "calendar.confirm": "Bestätigen",
    "calendar.decline": "Ablehnen",
    "calendar.cancel": "Buchung stornieren",
    "calendar.withdraw": "Entfernen",
    "calendar.open_title": "Freie Zeiten freigeben",
    "calendar.open_day": "Tag",
    "calendar.open_from": "Von",
    "calendar.open_to": "Bis",
    "calendar.open_length": "Dauer jeder Zeit",
    "calendar.open_length_value": "{minutes} Min.",
    "calendar.open_submit": "Diese Zeiten freigeben",
    "calendar.open_help": (
        "Die Spanne wird in Zeiten dieser Dauer geteilt (Berliner Zeit), innerhalb der nächsten "
        f"{_HORIZON} Tage."
    ),
    "calendar.opened": "Freie Zeiten freigegeben.",
    "calendar.booked": "Gebucht. Ihr Coach wird die Buchung bestätigen.",
    "calendar.confirmed": "Buchung bestätigt.",
    "calendar.declined": "Buchung abgelehnt.",
    "calendar.cancelled": "Buchung storniert.",
    "calendar.withdrawn": "Freie Zeit entfernt.",
    "calendar.invalid_span": (
        f"Wählen Sie eine Spanne in der Zukunft, innerhalb der nächsten {_HORIZON} Tage, lang "
        "genug für eine Zeit."
    ),
    "calendar.overlap": "Diese Zeiten überschneiden sich mit bereits freigegebenen Zeiten.",
    "calendar.too_many_slots": f"Sie können höchstens {_MAX_SLOTS} freie Zeiten offen halten.",
    "calendar.slot_booked": (
        "Diese Zeit ist gebucht: Stornieren Sie die Buchung oder lehnen Sie sie zuerst ab."
    ),
    "calendar.taken": "Diese Zeit ist nicht mehr frei.",
    "calendar.too_late": (f"Eine Zeit muss mindestens {_NOTICE} Minuten im Voraus gebucht werden."),
    "calendar.too_many_bookings": (
        f"Sie können höchstens {_MAX_ACTIVE} anstehende Buchungen haben."
    ),
    "calendar.closed": "Diese Buchung kann nicht mehr geändert werden.",
    "calendar.gone": "Diese Zeit oder Buchung ist nicht mehr verfügbar.",
    "notifications.booking_requested": "{name} möchte {when} buchen.",
    "notifications.booking_confirmed": "{name} hat Ihre Buchung für {when} bestätigt.",
    "notifications.booking_declined": "{name} hat Ihre Buchung für {when} abgelehnt.",
    "notifications.booking_cancelled": "{name} hat die Buchung für {when} storniert.",
}
