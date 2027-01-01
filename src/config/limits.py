"""Lengths, ranges and counts the app enforces, the calorie floor and the tool loop's limits."""

# Longest user message (after cleaning) the guard lets through to the models.
MAX_INPUT_CHARS = 2000
# Longest raw message the guard reads at all: checked before cleaning, so a huge paste (or one
# padded with invisible characters) is rejected without walking through it. Leaves room for
# characters that cleaning drops.
MAX_RAW_INPUT_CHARS = 4 * MAX_INPUT_CHARS

# Questions allowed per browser session: at most this many in any rolling window, and this many
# in all. One accepted question counts once, however many model calls its turn makes; questions
# the guard rejects do not count, as they make no model call (T1.3). Reloading the page starts a
# new session.
RATE_LIMIT_PER_MINUTE = 10
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_PER_SESSION = 50
# A signed-in or demo user's limit lives in the store instead (T11.68), so a reload keeps it:
# RATE_LIMIT_PER_MINUTE in each UTC minute (a fixed window, so up to twice that may pass across a
# minute's boundary) and this many per Europe/Berlin day. A guest and a public demo visitor keep
# the session's limits above.
RATE_LIMIT_PER_DAY = 100
# What the whole app may spend on the owner's key per Europe/Berlin day, in US dollars (T11.68):
# a call is refused before it starts once the day's spend has reached it, so a day may end above
# it by the calls already under way. A call whose model has no known price is charged at
# SPEND_FALLBACK_PRICE_PER_TOKEN for each input and output token ($10 per million, no lower than
# any allowed model's output price on OpenRouter but those in SPEND_FALLBACK_PRICES_PER_TOKEN,
# openai/gpt-6.1-sol's the dearest of the rest, checked 2026-12-18),
# and a call that reports no tokens as SPEND_UNREPORTED_TOKENS of them, so neither a failed price
# read nor a missing count can lift the ceiling. A dearer model has a fallback of its own: raised
# for every model, it would let a few calls of the others use up the day whenever the price list
# cannot be read. Decimal strings, read with Decimal.
DAILY_SPEND_CEILING_USD = "2.00"
SPEND_FALLBACK_PRICE_PER_TOKEN = "0.00001"
# The voice model's output price on OpenRouter, $40 per million (checked 2027-01-01, T11.81).
SPEND_FALLBACK_PRICES_PER_TOKEN: dict[str, str] = {"openai/gpt-6.3-astra": "0.00004"}
SPEND_UNREPORTED_TOKENS = 20_000

# The store of signed-in users' data (T9.6, D13; the file is STORE_PATH). How long a write waits
# for another connection's write (another session's, or the chat socket's, D24) to finish before
# it fails.
STORE_BUSY_TIMEOUT_SECONDS = 5
# How long the checkpoint after a delete (T11.3) waits for another connection's transaction: long
# enough for a short store call to end, short enough that the write lock it holds while waiting for
# a reader never stalls the other sessions for long.
STORE_CHECKPOINT_WAIT_SECONDS = 0.25
# Longest user ID the store accepts (T9.5's keyed hash is 64 hex characters).
STORE_ID_MAX_CHARS = 128
# Longest text the store accepts in any text field (a display name, a preference, a review's JSON
# is longer and checked by STORE_JSON_MAX_CHARS); T9.5 and T9.7 set tighter limits for their input,
# and a message between a coach and a client has its own, MESSAGE_MAX_CHARS.
STORE_TEXT_MAX_CHARS = 500
STORE_JSON_MAX_CHARS = 100_000
# Longest message between a coach and a client (T11.3): room for a day's meals or a plan in a few
# sentences.
MESSAGE_MAX_CHARS = 1000
# The display name a user picks at the first sign-in: letters, digits, spaces, dots, hyphens and
# apostrophes, starting with a letter or digit, 2 to 40 characters after cleaning. It is shown on
# screen only and never sent to a model (docs/PRD.md, Sprint 3 guardrails).
DISPLAY_NAME_CHARS = (2, 40)
DISPLAY_NAME_PATTERN = r"[^\W_][\w .'\-]*"
# Invitations (T9.12, D15): a coach's single-use code, passed on by hand. It is drawn with the
# secrets module from 32 characters that are hard to mix up (no 0, O, 1 or I), so 12 of them give
# 60 bits; the store keeps only its SHA-256 hash. It is shown in groups of INVITE_CODE_GROUP with a
# hyphen; a gymer may type it with or without the hyphens and spaces, in either case.
INVITE_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_CODE_LENGTH = 12
INVITE_CODE_GROUP = 4
# The longest text the code field takes (the code with its hyphens, and some spaces).
INVITE_CODE_INPUT_MAX_CHARS = 24
INVITE_TTL_DAYS = 7
# Codes a gymer may try per day (Berlin), counted in the store, so a reload does not reset them;
# every try counts, a valid one too.
INVITE_MAX_ATTEMPTS = 5
# The food and weight diary (T9.13): a gymer logs today or up to this many days back, never a
# future day; a food's grams keep FOOD_MIN_GRAMS to FOOD_MAX_GRAMS.
DIARY_MAX_DAYS_BACK = 30
DIARY_DEFAULT_GRAMS = 100.0
DIARY_STEP_GRAMS = 10.0
# The coach assistant (T9.17). A client is flagged for follow-up in the client list (and in
# list_my_clients) with fewer logged days than this in the week, or no workout when they share
# training. The coach's target form: the largest values its fields take (a typing guard for the
# form only; the store keeps the calorie floor, CALORIE_FLOOR_KCAL, whoever sets a target).
FOLLOW_UP_MIN_LOGGED_DAYS = 4
# The client tools' weeks_ago (T11.24): the week that many weeks before this one, so the model
# names a week relative to now ("last week" is 1) and the code counts the dates; at most a year.
CLIENT_WEEKS_AGO_MAX = 52
TARGET_INPUT_MAX_KCAL = 10000
TARGET_INPUT_MAX_GRAMS = 1000
# The foods a coach suggests to a client (T9.34): at most this many items in one list, each with
# grams in the food log's range (FOOD_MIN_GRAMS to FOOD_MAX_GRAMS) and a food at most once per
# meal slot; the store checks them all.
MAX_SUGGESTED_FOODS = 20
# The coach's meal plan for a client (T11.7): one template day of at most this many items, each
# with grams in the food log's range and a food at most once per meal slot; the day's total is
# never below CALORIE_FLOOR_KCAL (an empty plan, which removes the plan, excepted). The store
# checks them all. 30 leaves room for four meal slots of several foods each.
MAX_MEAL_PLAN_FOODS = 30
# The coach's recipe library (T11.8): a recipe's name and steps (the coach's own words, shown as
# Markdown with images and links as plain text) keep these lengths, it has at least one and at most
# MAX_RECIPE_INGREDIENTS foods, each with grams in the food log's range and once per recipe, and a
# coach keeps at most MAX_RECIPES_PER_COACH recipes. A gymer logs one scaled by a factor in
# RECIPE_PORTION_RANGE (the page offers RECIPE_PORTION_STEP steps); every scaled ingredient keeps
# the food log's gram range. The store checks them all.
RECIPE_NAME_MAX_CHARS = 80
RECIPE_STEPS_MAX_CHARS = 3000
MAX_RECIPE_INGREDIENTS = 25
MAX_RECIPES_PER_COACH = 100
RECIPE_PORTION_RANGE = (0.25, 3.0)
RECIPE_PORTION_STEP = 0.25
# A gymer's request that their coach add a food the USDA table lacks (T11.21): the food's name and
# an optional note (the gymer's own plain text) keep these lengths, and a gymer has at most
# FOOD_REQUEST_MAX_OPEN open requests at a time, so the coach's list stays readable. The coach
# answers with a recipe of their own or closes a request with one of FOOD_REQUEST_REASONS (no free
# text). The store checks them all.
FOOD_REQUEST_NAME_MAX_CHARS = 80
FOOD_REQUEST_NOTE_MAX_CHARS = 300
FOOD_REQUEST_MAX_OPEN = 10
FOOD_REQUEST_REASONS = ("in_table", "not_buildable", "unclear")
# The booking calendar (T11.39): a coach opens slots of one of these lengths (minutes), within the
# next BOOKING_HORIZON_DAYS days, at most BOOKING_MAX_OPEN_SLOTS future open ones at a time; a gymer
# books one of their current coach's starting at least BOOKING_MIN_NOTICE_MINUTES from now, with at
# most BOOKING_MAX_ACTIVE future active bookings. The store checks them all.
BOOKING_SLOT_MINUTES = (30, 45, 60)
BOOKING_HORIZON_DAYS = 60
BOOKING_MAX_OPEN_SLOTS = 200
BOOKING_MIN_NOTICE_MINUTES = 60
BOOKING_MAX_ACTIVE = 5
# The coach's free-times form starts from this span (whole hours, Berlin time), or later today
# when its start has passed (T11.55).
BOOKING_DEFAULT_HOURS = (9, 12)
# A recipe's average rating shows to its coach, and to the coach's current clients (T11.29), only
# once at least this many clients who share nutrition with the coach have rated it (T11.8); below
# it no one sees the count either.
RATING_MIN_RATERS = 3
# A gymer's comment beside their stars (T11.25): their own words, trimmed, at most this long;
# between a saved preference (200) and the store's general text limit (500).
RATING_COMMENT_MAX_CHARS = 300
# The coach's own video link on a recipe (T11.11, D28): https only, on exactly one of these hosts
# (lowercase, no other subdomain, no port, no user name or password), at most this long. The value
# is the site's name, which the video button shows ("Watch on YouTube").
VIDEO_LINK_HOSTS = {
    "youtube.com": "YouTube",
    "www.youtube.com": "YouTube",
    # YouTube's mobile site: the link a phone browser's address bar shows.
    "m.youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "vimeo.com": "Vimeo",
}
VIDEO_LINK_MAX_CHARS = 300
# Query parameters dropped from a coach's video link when it is saved: YouTube's share ID
# (`si`, added by its Share button), which would let Google tie a gymer's visit to the
# account that shared the link; it plays no part in which video opens.
VIDEO_LINK_DROPPED_PARAMS = ("si",)
# The video pages a link may open on each host, matched in full against its path and query (the
# fragment, such as Vimeo's "#t=10", is not checked): YouTube's watch page with an 11-character
# video ID in `v`, a Short, a past live stream or premiere (what YouTube's Share button gives for
# one), a youtu.be short link, and a Vimeo video by its number (with an unlisted video's hash); a
# path that names a video may end in a slash. Any other page on those hosts (a channel, a search,
# YouTube's own /redirect) is refused, so the button opens the video it names. Keys: the same
# hosts as VIDEO_LINK_HOSTS.
_YOUTUBE_ID = "[A-Za-z0-9_-]{11}"
_QUERY = r"(?:\?[^#]*)?"
_YOUTUBE_PAGES = (
    rf"/watch\?(?:[^&#]*&)*v={_YOUTUBE_ID}(?:&[^#]*)?"
    rf"|/(?:shorts|live)/{_YOUTUBE_ID}/?{_QUERY}"
)
VIDEO_LINK_PAGES = {
    "youtube.com": _YOUTUBE_PAGES,
    "www.youtube.com": _YOUTUBE_PAGES,
    "m.youtube.com": _YOUTUBE_PAGES,
    "youtu.be": rf"/{_YOUTUBE_ID}/?{_QUERY}",
    "vimeo.com": rf"/[0-9]+(?:/[0-9a-f]+)?/?{_QUERY}",
}
# In-app notifications (T9.29, D23): the Notifications page lists at most this many, newest first,
# and at most NOTIFICATIONS_MAX_TOASTS show as toasts in one run (the rest as one "and N more"
# toast). A scope granted within NOTIFICATIONS_SAME_EVENT_SECONDS after a code was accepted counts
# as shared at the start (the store writes the two times apart, so they can be a second apart).
NOTIFICATIONS_MAX_SHOWN = 50
NOTIFICATIONS_MAX_TOASTS = 3
NOTIFICATIONS_SAME_EVENT_SECONDS = 5
# The agent's knowledge base search (T9.3, D10): the most searches one turn runs (each costs a
# query translation call and an embedding call, and adds up to RETRIEVAL_TOP_K chunks to every later
# model call), and the longest query the model may write (the question's own limit is the guard's).
MAX_SEARCHES_PER_TURN = 2
SEARCH_QUERY_MAX_CHARS = 500

# Accepted profile values, in kg, cm and years (docs/ARCHITECTURE.md section 8). The app is for
# adults: ages under 18 are out of scope (docs/PRD.md). Bounds are inclusive.
PROFILE_WEIGHT_KG_RANGE = (30.0, 300.0)
PROFILE_HEIGHT_CM_RANGE = (120.0, 230.0)
PROFILE_AGE_RANGE = (18, 100)

# The calorie floor (calculate_macro_targets, the store and the weekly review): no target is ever
# below it, whatever the profile and goal (docs/PRD.md guardrails, AC-7). 1200 kcal/day is the top
# of the low-energy diet range (800-1200 kcal/day) defined in [1] and [9], so a target is never
# below the top of that range. The sources define the range; using its top as a floor is the
# project's choice.
CALORIE_FLOOR_KCAL = 1200

# evaluate_meal_plan (T4.5): foods in one day's plan, each looked up like lookup_food_nutrition.
# Bounds the lookups and the tool message's length (each food comes back with its USDA name and
# alternatives); 20 covers a day of meals and snacks.
MEAL_PLAN_MAX_ITEMS = 20

# The tool loop of the answer step (T4.4; docs/ARCHITECTURE.md, D2). A round is one model reply that
# calls tools and the running of those calls. After the last round the model is called once more
# with tool_choice "none", so it writes the answer from the results it has: at most
# MAX_TOOL_ROUNDS + 1 model calls per question, which still counts once in the rate limit.
MAX_TOOL_ROUNDS = 4
# Tool calls run from one reply; the rest are answered with TOO_MANY_TOOL_CALLS_MESSAGE. Each result
# is sent back to the model with every later call, so this bounds the tokens a turn can use.
MAX_TOOL_CALLS_PER_ROUND = 6
# evaluate_meal_plan calls run from one reply (T4.5). A 20-food result is about 7,000 characters,
# against about 500 for a food lookup, so 6 of them in each of 4 rounds could send about 420,000
# characters (about 100k tokens) over a turn's model calls; with 1 a round the worst case with real
# food names is about 95,000 (docs/SECURITY.md, "Runaway cost").
# One day's plan needs one call; the rest get TOO_MANY_MEAL_PLANS_MESSAGE.
MAX_MEAL_PLAN_CALLS_PER_ROUND = 1

# The chat's short-term memory (T9.4, D12): the thread keeps each answered turn's question and
# answer only, in memory for the browser session. The thread holds at most HISTORY_MAX_MESSAGES of
# them (a question and its answer are two), the oldest removed first (what is stored); the model
# gets the latest of them that fit HISTORY_MAX_TOKENS, counted approximately without a network call
# (what the model sees). Both bound the cost: each earlier message is sent again with every model
# call of a turn. In the live check (O13, 2026-10-30), a meal plan exchange, the longest answer
# measured, was an estimated 450-500 tokens of history a call, so 2000 holds the last three or four
# such exchanges, more of shorter ones (docs/TESTING.md, "Conversation memory").
HISTORY_MAX_MESSAGES = 20
HISTORY_MAX_TOKENS = 2000
# The coach's long-term memory (T9.7, D12): `remember_preference`, offered only in a coach's chat,
# proposes one of the coach's own working preferences; it is saved only when the coach approves it
# on the card. The longest text a preference may have, the most proposals per turn, and how many
# of the newest saved preferences reach the model (in <memories>, before the question).
PREFERENCE_MAX_CHARS = 200
MAX_PREFERENCE_PROPOSALS_PER_TURN = 1
MEMORY_PREFERENCES_IN_PROMPT = 20
# Client notes (T11.16): the kinds of note the coach's AI may draft from a client's messages, a
# fixed list (no injury, condition, allergy or intolerance), and the longest note. The store checks
# both, so a model's or a form's value outside them is never kept.
NOTE_KINDS = (
    "food_preference",
    "food_dislike",
    "eating_schedule",
    "training_schedule_equipment",
    "goal_context",
)
MAX_NOTE_CHARS = 200

# The public demo's stores (T11.56): one temporary store per browser session, deleted when the
# session has ended (below) or, at the latest, this long after its last run; at most this many at
# once, so a rush of visitors cannot fill the free host's disk or memory (a visitor above it is
# told to come back later).
PUBLIC_DEMO_SESSION_TTL_SECONDS = 2 * 60 * 60
PUBLIC_DEMO_MAX_SESSIONS = 30
# How long a session Streamlit no longer counts as active keeps its store: a browser that lost its
# connection (a phone switching apps) may come back to the same session within Streamlit's
# server.disconnectedSessionTTL (120 seconds by default), so the store waits well beyond it.
PUBLIC_DEMO_DISCONNECT_GRACE_SECONDS = 10 * 60
# How often a timer deletes the public demo's stores that are due, so none waits for a visitor.
PUBLIC_DEMO_SWEEP_SECONDS = 60

# The longest OpenRouter key the public demo's key box takes (T11.56); a real key is far shorter,
# so a longer text is a paste of something else and is refused before it is kept.
VISITOR_KEY_MAX_CHARS = 200
