"""The store's tables as versioned migrations (T9.6; docs/ARCHITECTURE.md section 16).

`MIGRATIONS[n]` takes a database from version n to n + 1 and ends by setting `user_version`;
`db.migrate()` runs the ones a file has not had yet, inside one transaction. Never edit a migration
that has shipped: add a new one, so a file made by an older version is brought up to date.

Every table is STRICT (a value of the wrong type is refused) and every user reference is a foreign
key without ON DELETE CASCADE, so `delete_user_data()` must name each table and a forgotten one
fails instead of leaving rows behind. Timestamps are UTC ISO 8601 text ending in `+00:00` and days
are ISO dates (D21), and both must parse as a real day and time; quantities are checked to be
non-negative, and weights, heights and grams to be above zero. The values of `sex`, `activity` and
`goal` match `src/profile.py` (a test checks it).
Stored records are never changed in place: a trigger refuses any UPDATE on them, so an edit is a
deleted row and a new one (snapshots, profile entries and targets stay as they were written), and
a review, once approved or rejected, is never changed again.
"""

# The GLOB patterns check a UTC timestamp as `values.utc_text()` writes it and a day as
# `values.date_text()` writes it. They are repeated in each CHECK, as SQL is never built from pieces
# (tests/test_store_sql_scan.py).
#
# One coach per gymer (T9.12) has no constraint here: `users._open_relationship()` checks it inside
# its write transaction, the only way a relationship starts. A later migration (or the Capstone's
# PostgreSQL schema) could add a partial unique index on coach_clients (client_id) WHERE active.

_V1 = """
CREATE TABLE users (
    id TEXT PRIMARY KEY CHECK (length(id) > 0),
    role TEXT NOT NULL CHECK (role IN ('coach', 'gymer')),
    display_name TEXT NOT NULL CHECK (length(display_name) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;

CREATE TABLE invitations (
    id INTEGER PRIMARY KEY,
    coach_id TEXT NOT NULL REFERENCES users (id),
    code_hash TEXT NOT NULL UNIQUE CHECK (length(code_hash) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    expires_at TEXT NOT NULL
        CHECK (expires_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(expires_at) IS substr(expires_at, 1, 10)),
    used_at TEXT CHECK (
        used_at IS NULL OR used_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(used_at) IS substr(used_at, 1, 10)
    )
) STRICT;

CREATE TABLE coach_clients (
    id INTEGER PRIMARY KEY,
    coach_id TEXT NOT NULL REFERENCES users (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    status TEXT NOT NULL CHECK (status IN ('active', 'ended')),
    accepted_at TEXT NOT NULL
        CHECK (accepted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(accepted_at) IS substr(accepted_at, 1, 10)),
    ended_at TEXT CHECK (
        ended_at IS NULL OR ended_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(ended_at) IS substr(ended_at, 1, 10)
    ),
    CHECK (coach_id <> client_id),
    CHECK ((status = 'active') = (ended_at IS NULL))
) STRICT;
CREATE UNIQUE INDEX coach_clients_one_active ON coach_clients (coach_id, client_id)
    WHERE status = 'active';
CREATE INDEX coach_clients_client ON coach_clients (client_id);

CREATE TABLE consents (
    id INTEGER PRIMARY KEY,
    relationship_id INTEGER NOT NULL REFERENCES coach_clients (id),
    scope TEXT NOT NULL CHECK (scope IN ('nutrition', 'training', 'body')),
    granted_at TEXT NOT NULL
        CHECK (granted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(granted_at) IS substr(granted_at, 1, 10)),
    revoked_at TEXT CHECK (
        revoked_at IS NULL OR revoked_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(revoked_at) IS substr(revoked_at, 1, 10)
    )
) STRICT;
CREATE UNIQUE INDEX consents_one_open ON consents (relationship_id, scope)
    WHERE revoked_at IS NULL;

-- The one place the sharing rule lives (D16): a coach may read a client's scope while their
-- relationship is active and the client's consent for it is open. access.authorise_read() and
-- every query that filters by sharing read this view.
CREATE VIEW open_shares AS
SELECT relationship.coach_id, relationship.client_id, consent.scope
FROM coach_clients AS relationship
JOIN consents AS consent ON consent.relationship_id = relationship.id
WHERE relationship.status = 'active' AND consent.revoked_at IS NULL;

CREATE TABLE profile_entries (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    height_cm REAL NOT NULL CHECK (height_cm > 0),
    age INTEGER NOT NULL CHECK (age >= 0),
    sex TEXT NOT NULL CHECK (sex IN ('male', 'female')),
    activity TEXT NOT NULL
        CHECK (activity IN ('sedentary', 'light', 'moderate', 'very_active', 'extra_active')),
    goal TEXT NOT NULL CHECK (goal IN ('build_muscle', 'lose_fat', 'maintain')),
    recorded_at TEXT NOT NULL
        CHECK (recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(recorded_at) IS substr(recorded_at, 1, 10))
) STRICT;
CREATE INDEX profile_entries_user ON profile_entries (user_id);

CREATE TABLE body_measurements (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    weight_kg REAL NOT NULL CHECK (weight_kg > 0),
    measured_on TEXT NOT NULL CHECK (measured_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(measured_on) IS measured_on),
    recorded_at TEXT NOT NULL
        CHECK (recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(recorded_at) IS substr(recorded_at, 1, 10))
) STRICT;
CREATE INDEX body_measurements_user ON body_measurements (user_id);

CREATE TABLE nutrition_targets (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    kcal REAL NOT NULL CHECK (kcal >= 0),
    protein_g REAL NOT NULL CHECK (protein_g >= 0),
    carbs_g REAL NOT NULL CHECK (carbs_g >= 0),
    fat_g REAL NOT NULL CHECK (fat_g >= 0),
    set_by TEXT NOT NULL CHECK (set_by IN ('system', 'user', 'coach')),
    calc_version TEXT,
    effective_from TEXT NOT NULL
        CHECK (effective_from GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND date(effective_from) IS effective_from),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX nutrition_targets_user ON nutrition_targets (user_id);

CREATE TABLE meal_items (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    consumed_on TEXT NOT NULL CHECK (consumed_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(consumed_on) IS consumed_on),
    meal TEXT NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner', 'snack')),
    fdc_id INTEGER NOT NULL CHECK (fdc_id > 0),
    food_name TEXT NOT NULL CHECK (length(food_name) > 0),
    grams REAL NOT NULL CHECK (grams > 0),
    kcal REAL NOT NULL CHECK (kcal >= 0),
    protein_g REAL NOT NULL CHECK (protein_g >= 0),
    carbohydrate_g REAL NOT NULL CHECK (carbohydrate_g >= 0),
    fat_g REAL NOT NULL CHECK (fat_g >= 0),
    fiber_g REAL CHECK (fiber_g IS NULL OR fiber_g >= 0),
    recorded_at TEXT NOT NULL
        CHECK (recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(recorded_at) IS substr(recorded_at, 1, 10))
) STRICT;
CREATE INDEX meal_items_user_day ON meal_items (user_id, consumed_on);

CREATE TABLE workout_sessions (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    performed_on TEXT NOT NULL
        CHECK (performed_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND date(performed_on) IS performed_on),
    recorded_at TEXT NOT NULL
        CHECK (recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(recorded_at) IS substr(recorded_at, 1, 10))
) STRICT;
CREATE INDEX workout_sessions_user_day ON workout_sessions (user_id, performed_on);

CREATE TABLE exercise_sets (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES workout_sessions (id),
    exercise_id TEXT NOT NULL CHECK (length(exercise_id) > 0),
    set_no INTEGER NOT NULL CHECK (set_no >= 1),
    reps INTEGER NOT NULL CHECK (reps >= 0),
    weight_kg REAL NOT NULL CHECK (weight_kg >= 0),
    rpe REAL CHECK (rpe IS NULL OR rpe >= 0),
    UNIQUE (session_id, set_no)
) STRICT;

CREATE TABLE preferences (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    text TEXT NOT NULL CHECK (length(text) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX preferences_user ON preferences (user_id);

CREATE TABLE ai_reviews (
    id INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES users (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    period_start TEXT NOT NULL
        CHECK (period_start GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
            AND date(period_start) IS period_start),
    metrics TEXT NOT NULL CHECK (json_valid(metrics)),
    data_quality TEXT NOT NULL CHECK (json_valid(data_quality)),
    draft TEXT NOT NULL CHECK (json_valid(draft)),
    final TEXT CHECK (final IS NULL OR json_valid(final)),
    status TEXT NOT NULL CHECK (status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
    edited_by_coach INTEGER NOT NULL DEFAULT 0 CHECK (edited_by_coach IN (0, 1)),
    model_version TEXT NOT NULL CHECK (length(model_version) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    reviewed_by TEXT REFERENCES users (id),
    reviewed_at TEXT CHECK (
        reviewed_at IS NULL OR reviewed_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(reviewed_at) IS substr(reviewed_at, 1, 10)
    ),
    CHECK ((status = 'PENDING_REVIEW') = (reviewed_by IS NULL AND reviewed_at IS NULL)),
    CHECK ((status = 'APPROVED') = (final IS NOT NULL)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX ai_reviews_client ON ai_reviews (client_id);
CREATE INDEX ai_reviews_coach ON ai_reviews (coach_id);

CREATE TABLE ai_evidence_refs (
    id INTEGER PRIMARY KEY,
    review_id INTEGER NOT NULL REFERENCES ai_reviews (id),
    source_id TEXT NOT NULL CHECK (length(source_id) > 0),
    chunk_id TEXT NOT NULL CHECK (length(chunk_id) > 0)
) STRICT;
CREATE INDEX ai_evidence_refs_review ON ai_evidence_refs (review_id);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);

CREATE TABLE invite_attempts (
    user_id TEXT NOT NULL REFERENCES users (id),
    day TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(day) IS day),
    count INTEGER NOT NULL CHECK (count >= 0),
    PRIMARY KEY (user_id, day)
) STRICT;

CREATE TRIGGER profile_entries_never_changed BEFORE UPDATE ON profile_entries
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER body_measurements_never_changed BEFORE UPDATE ON body_measurements
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER nutrition_targets_never_changed BEFORE UPDATE ON nutrition_targets
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER meal_items_never_changed BEFORE UPDATE ON meal_items
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER workout_sessions_never_changed BEFORE UPDATE ON workout_sessions
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER exercise_sets_never_changed BEFORE UPDATE ON exercise_sets
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER preferences_never_changed BEFORE UPDATE ON preferences
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER ai_reviews_decided_once BEFORE UPDATE ON ai_reviews
WHEN OLD.status <> 'PENDING_REVIEW'
BEGIN SELECT RAISE(ABORT, 'a decided review is never changed'); END;

PRAGMA user_version = 1;
"""

# T9.16: the weekly review workflow. A review records every scope its metrics used (nutrition
# always; body when the weight trend is in it, training when the training week is), and a coach
# reads or decides it only while every one of them is shared, as for a read of that data (AC-22).
# A review written before this version used nutrition alone. thread_id names the review's thread in
# the workflow's checkpointer file (src/agent/review_threads.py), so deleting a user's data deletes
# its threads too (AC-34).
_V2 = """
CREATE TABLE ai_review_scopes (
    review_id INTEGER NOT NULL REFERENCES ai_reviews (id),
    scope TEXT NOT NULL CHECK (scope IN ('nutrition', 'training', 'body')),
    PRIMARY KEY (review_id, scope)
) STRICT;

INSERT INTO ai_review_scopes (review_id, scope) SELECT id, 'nutrition' FROM ai_reviews;

ALTER TABLE ai_reviews ADD COLUMN thread_id TEXT
    CHECK (thread_id IS NULL OR length(thread_id) > 0);
CREATE INDEX ai_reviews_week ON ai_reviews (coach_id, client_id, period_start);

PRAGMA user_version = 2;
"""

# T9.29: the in-app notifications are worked out from the rows above (relationships, consents and
# approved reviews), so no event is copied (D23). The only new data is a reader's "read up to" mark:
# the reader's own ID and a time, never another user's ID or the ID of another user's row. Only the
# newest mark is kept: notifications.mark_all_read() adds a row and deletes the reader's earlier
# ones in the same transaction (an exception to keeping every row, so the table is no log of when
# a user read their notifications); no row is changed in place.
_V3 = """
CREATE TABLE notification_reads (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    read_up_to TEXT NOT NULL
        CHECK (read_up_to GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(read_up_to) IS substr(read_up_to, 1, 10))
) STRICT;
CREATE INDEX notification_reads_user ON notification_reads (user_id);
CREATE TRIGGER notification_reads_never_changed BEFORE UPDATE ON notification_reads
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 3;
"""

# T9.25 (migration 4, after T9.29's 3): the questions to the coach under an approved review, and
# the audit action of an answer.
# A thread belongs to its review: the gymer asks and the coach answers by the review's own rule
# (src/store/questions.py). SQLite cannot change a CHECK in place, so audit_log is rebuilt with the
# wider action list: a new table, every row copied with its ID, the old one dropped and the new one
# renamed, then its indexes and trigger made again (they went with the old table). The new table is
# _V1's apart from the action list (tests/test_store_db.py); the next migration that needs a new
# action (T9.17's target_set) rebuilds it the same way.
_V4 = """
CREATE TABLE review_questions (
    id INTEGER PRIMARY KEY,
    review_id INTEGER NOT NULL REFERENCES ai_reviews (id),
    author_id TEXT NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL CHECK (kind IN ('question', 'answer')),
    text TEXT NOT NULL CHECK (length(text) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX review_questions_review ON review_questions (review_id);
CREATE INDEX review_questions_author ON review_questions (author_id);
CREATE TRIGGER review_questions_never_changed BEFORE UPDATE ON review_questions
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE audit_log_v4 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v4 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v4 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 4;
"""

# T9.17 (migration 5, after T9.25's 4): a coach sets a client's targets, and each one leaves an
# audit row with the new action `target_set`. audit_log is rebuilt again as in _V4: the same
# table apart from the action list, every row copied with its ID, then its indexes and trigger
# made again.
_V5 = """
CREATE TABLE audit_log_v5 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered', 'target_set')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v5 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v5 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 5;
"""

# T9.34 (migration 6): the foods a coach suggests to a client. A list names its client and the
# coach who wrote it, and a coach changes the suggestions by saving a new list (the newest is the
# active one; an empty list clears them), so neither table is ever changed in place. A list goes
# when either side deletes their data (my_data.delete_user_data()). meal_items gains a flag for an
# item the gymer logged from the active list: a flag, not the suggestion item's ID, as a list
# deleted with its coach's data would leave such a reference pointing at nothing. audit_log is
# rebuilt again, as in _V4 and _V5, with the new action `suggestions_set`.
_V6 = """
CREATE TABLE food_suggestion_lists (
    id INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES users (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX food_suggestion_lists_client ON food_suggestion_lists (client_id);
CREATE INDEX food_suggestion_lists_coach ON food_suggestion_lists (coach_id);
CREATE TRIGGER food_suggestion_lists_never_changed BEFORE UPDATE ON food_suggestion_lists
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE food_suggestion_items (
    id INTEGER PRIMARY KEY,
    list_id INTEGER NOT NULL REFERENCES food_suggestion_lists (id),
    meal TEXT NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner', 'snack')),
    fdc_id INTEGER NOT NULL CHECK (fdc_id > 0),
    food_name TEXT NOT NULL CHECK (length(food_name) > 0),
    grams REAL NOT NULL CHECK (grams > 0),
    UNIQUE (list_id, meal, fdc_id)
) STRICT;
CREATE INDEX food_suggestion_items_list ON food_suggestion_items (list_id);
CREATE TRIGGER food_suggestion_items_never_changed BEFORE UPDATE ON food_suggestion_items
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

ALTER TABLE meal_items ADD COLUMN from_suggestion INTEGER NOT NULL DEFAULT 0
    CHECK (from_suggestion IN (0, 1));

CREATE TABLE audit_log_v6 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered', 'target_set', 'suggestions_set')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v6 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v6 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 6;
"""

# T10.4 (migration 7): the version of the review prompt that drafted each weekly review, beside its
# model_version, so a stored review says which prompt produced it (the first 12 hex characters of
# the SHA-256 of the prompt's text, `chat.prompt_version()`). A column added, not the table built
# again: other tables refer to ai_reviews. A review written before has no known version and gets
# 'unknown' (config.PROMPT_VERSION_UNKNOWN); a trigger refuses that value for a new row, so every
# review written from now on names its prompt.
_V7 = """
ALTER TABLE ai_reviews ADD COLUMN prompt_version TEXT NOT NULL DEFAULT 'unknown'
    CHECK (prompt_version = 'unknown'
        OR (length(prompt_version) = 12 AND prompt_version NOT GLOB '*[^0-9a-f]*'));
CREATE TRIGGER ai_reviews_prompt_version_known BEFORE INSERT ON ai_reviews
WHEN NEW.prompt_version = 'unknown'
BEGIN SELECT RAISE(ABORT, 'a new review names its prompt version'); END;

PRAGMA user_version = 7;
"""

# T11.3 (migration 8): the messages between a coach and a client. A thread is their relationship
# (a coach_clients row), so a pair that connects again starts a new thread and the earlier one stays
# readable. The sender must be a side of that relationship and, when writing, the relationship must
# be active: `messages.send_message()` checks both inside its write transaction (a status filter
# here would be a second copy of the sharing rule, tests/test_store_access.py). The text's length is
# checked in code against config.MESSAGE_MAX_CHARS. A message is never changed in place; the thread
# goes when either side deletes their data (my_data.delete_user_data()).
_V8 = """
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    relationship_id INTEGER NOT NULL REFERENCES coach_clients (id),
    sender_id TEXT NOT NULL REFERENCES users (id),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX messages_relationship ON messages (relationship_id);
CREATE INDEX messages_sender ON messages (sender_id);
CREATE TRIGGER messages_never_changed BEFORE UPDATE ON messages
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 8;
"""

# T11.7 (migration 9): the coach's meal plan for a client, one template day for every day. A plan
# names its client and the coach who wrote it, and a coach changes it by saving a new one (the
# newest is the active one; an empty plan removes it), so neither table is ever changed in place,
# as T9.34's lists. Each item keeps the nutrients of its grams from the USDA table when the plan
# was saved (as meal_items do), so the store checks the day's total against the calorie floor and a
# later reader (T11.9) works from the same numbers the coach saw. The floor is checked in code
# (meal_plans.add_client_meal_plan()), as a CHECK cannot sum the items. A plan goes when either side
# deletes their data (my_data.delete_user_data()). audit_log is rebuilt again, as in _V4 to _V6,
# with the new action `meal_plan_set`.
_V9 = """
CREATE TABLE meal_plans (
    id INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES users (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX meal_plans_client ON meal_plans (client_id);
CREATE INDEX meal_plans_coach ON meal_plans (coach_id);
CREATE TRIGGER meal_plans_never_changed BEFORE UPDATE ON meal_plans
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE meal_plan_items (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES meal_plans (id),
    meal TEXT NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner', 'snack')),
    fdc_id INTEGER NOT NULL CHECK (fdc_id > 0),
    food_name TEXT NOT NULL CHECK (length(food_name) > 0),
    grams REAL NOT NULL CHECK (grams > 0),
    kcal REAL NOT NULL CHECK (kcal >= 0),
    protein_g REAL NOT NULL CHECK (protein_g >= 0),
    carbohydrate_g REAL NOT NULL CHECK (carbohydrate_g >= 0),
    fat_g REAL NOT NULL CHECK (fat_g >= 0),
    UNIQUE (plan_id, meal, fdc_id)
) STRICT;
CREATE INDEX meal_plan_items_plan ON meal_plan_items (plan_id);
CREATE TRIGGER meal_plan_items_never_changed BEFORE UPDATE ON meal_plan_items
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE audit_log_v9 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered', 'target_set', 'suggestions_set', 'meal_plan_set')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v9 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v9 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 9;
"""

# T11.8 (migration 10): the coach's recipe library and the clients' ratings. A recipe is the coach's
# own content: its ID and owner in `recipes`, keyed with AUTOINCREMENT so a deleted recipe's ID is
# never given to another one (a gymer's meal items keep it), and its text and foods in versions, as
# an edit is a new version (the newest is the recipe), so no row is changed in place and a recipe
# keeps its ID, its ratings and the marks on logged meals through an edit. Each ingredient keeps the
# nutrients of its grams from the USDA table when the version was saved, as meal_plan_items do, so
# the store scales them itself when a gymer logs the recipe. A rating is the gymer's: a new one is a
# new row and the newest per client counts. meal_items gains `from_recipe`, the recipe's ID with no
# foreign key, so a coach's delete leaves the gymer's logged meals as they are; only
# records.add_recipe_items() sets it, after the store checked the recipe is the gymer's current
# coach's. The lengths and counts are checked in code against config (recipes.save_recipe()).
_V10 = """
CREATE TABLE recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    coach_id TEXT NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX recipes_coach ON recipes (coach_id);
CREATE TRIGGER recipes_never_changed BEFORE UPDATE ON recipes
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE recipe_versions (
    id INTEGER PRIMARY KEY,
    recipe_id INTEGER NOT NULL REFERENCES recipes (id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    steps TEXT NOT NULL CHECK (length(trim(steps)) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX recipe_versions_recipe ON recipe_versions (recipe_id);
CREATE TRIGGER recipe_versions_never_changed BEFORE UPDATE ON recipe_versions
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE recipe_ingredients (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES recipe_versions (id),
    fdc_id INTEGER NOT NULL CHECK (fdc_id > 0),
    food_name TEXT NOT NULL CHECK (length(food_name) > 0),
    grams REAL NOT NULL CHECK (grams > 0),
    kcal REAL NOT NULL CHECK (kcal >= 0),
    protein_g REAL NOT NULL CHECK (protein_g >= 0),
    carbohydrate_g REAL NOT NULL CHECK (carbohydrate_g >= 0),
    fat_g REAL NOT NULL CHECK (fat_g >= 0),
    fiber_g REAL CHECK (fiber_g IS NULL OR fiber_g >= 0),
    UNIQUE (version_id, fdc_id)
) STRICT;
CREATE INDEX recipe_ingredients_version ON recipe_ingredients (version_id);
CREATE TRIGGER recipe_ingredients_never_changed BEFORE UPDATE ON recipe_ingredients
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE recipe_ratings (
    id INTEGER PRIMARY KEY,
    recipe_id INTEGER NOT NULL REFERENCES recipes (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX recipe_ratings_recipe ON recipe_ratings (recipe_id);
CREATE INDEX recipe_ratings_client ON recipe_ratings (client_id);
CREATE TRIGGER recipe_ratings_never_changed BEFORE UPDATE ON recipe_ratings
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

ALTER TABLE meal_items ADD COLUMN from_recipe INTEGER
    CHECK (from_recipe IS NULL OR from_recipe > 0);
CREATE INDEX meal_items_from_recipe ON meal_items (user_id, from_recipe);

PRAGMA user_version = 10;
"""

# T11.5 (migration 11, D25): the gymer's Art. 9 consents to send data to a model, one purpose each
# (PRD "Consents (Art. 9)"), apart from the sharing scopes in `consents`, and the mark of a message
# the drafting workflow has finished with.
#
# ai_consents: a row is one consent given, with the version of the text agreed to; it changes once,
# when it is withdrawn (`withdrawn_at` set, as `consents.revoked_at` is), and a trigger refuses any
# other change; giving it again is a new row, so the rows are the consent's history. One open row
# per user and purpose, and per relationship for the purposes given to one coach (b and e); those
# rows name their relationship and go with it, as its ids can be reused once it is deleted (no
# AUTOINCREMENT) and a kept row could then match a later relationship. The purposes are
# 'message_drafts' (a), 'coach_thread' (b), 'media' (c), 'dish_suggestions' (d), 'client_notes' (e).
#
# message_drafts: one row per message the workflow has finished with (its cards decided, no card
# found, or refused by the guard), so it never reaches a model again; it refers to the message and
# goes with it, and no logged entry refers to a message, so neither side's delete is blocked.
_V11 = """
CREATE TABLE ai_consents (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    purpose TEXT NOT NULL
        CHECK (purpose IN ('message_drafts', 'coach_thread', 'media', 'dish_suggestions',
            'client_notes')),
    relationship_id INTEGER REFERENCES coach_clients (id),
    text_version TEXT NOT NULL
        CHECK (length(text_version) = 12 AND text_version NOT GLOB '*[^0-9a-f]*'),
    given_at TEXT NOT NULL
        CHECK (given_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(given_at) IS substr(given_at, 1, 10)),
    withdrawn_at TEXT CHECK (
        withdrawn_at IS NULL
        OR withdrawn_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(withdrawn_at) IS substr(withdrawn_at, 1, 10)
    ),
    CHECK ((purpose IN ('coach_thread', 'client_notes')) = (relationship_id IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX ai_consents_one_open
    ON ai_consents (user_id, purpose, ifnull(relationship_id, 0)) WHERE withdrawn_at IS NULL;
CREATE INDEX ai_consents_relationship ON ai_consents (relationship_id);
CREATE TRIGGER ai_consents_only_withdrawn BEFORE UPDATE ON ai_consents
WHEN OLD.withdrawn_at IS NOT NULL OR NEW.withdrawn_at IS NULL OR NEW.id IS NOT OLD.id
    OR NEW.user_id IS NOT OLD.user_id OR NEW.purpose IS NOT OLD.purpose
    OR NEW.relationship_id IS NOT OLD.relationship_id OR NEW.text_version IS NOT OLD.text_version
    OR NEW.given_at IS NOT OLD.given_at
BEGIN SELECT RAISE(ABORT, 'a consent only changes when it is withdrawn'); END;

CREATE TABLE message_drafts (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id)
) STRICT;
CREATE TRIGGER message_drafts_never_changed BEFORE UPDATE ON message_drafts
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 11;
"""

# T11.6a (migration 12): consent (b) gets a switch per use (PRD "Consents (Art. 9)"): `use` names
# what the gymer turned on ('chat', the coach's AI chat reading the thread; 'reply', reply drafts;
# 'review' and 'foods' for later tickets), so declining one use leaves the others as they are. Each
# use is a row of its own with the version of its text, so a use a later ticket adds changes only
# its own text and the switches already set stay valid. `use` is set for (b) only. The table is
# built again, as SQLite cannot add a table CHECK; every row is kept, and a (b) row from before
# (no screen gave one) becomes the `chat` use with the version it had, which matches no text of
# the use, so it still counts as no consent. Nothing refers to ai_consents, so the drop is safe.
_V12 = """
CREATE TABLE ai_consents_v12 (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    purpose TEXT NOT NULL
        CHECK (purpose IN ('message_drafts', 'coach_thread', 'media', 'dish_suggestions',
            'client_notes')),
    relationship_id INTEGER REFERENCES coach_clients (id),
    use TEXT CHECK (use IS NULL OR use IN ('chat', 'reply', 'review', 'foods')),
    text_version TEXT NOT NULL
        CHECK (length(text_version) = 12 AND text_version NOT GLOB '*[^0-9a-f]*'),
    given_at TEXT NOT NULL
        CHECK (given_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(given_at) IS substr(given_at, 1, 10)),
    withdrawn_at TEXT CHECK (
        withdrawn_at IS NULL
        OR withdrawn_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(withdrawn_at) IS substr(withdrawn_at, 1, 10)
    ),
    CHECK ((purpose IN ('coach_thread', 'client_notes')) = (relationship_id IS NOT NULL)),
    CHECK ((purpose = 'coach_thread') = (use IS NOT NULL))
) STRICT;
INSERT INTO ai_consents_v12
    (id, user_id, purpose, relationship_id, use, text_version, given_at, withdrawn_at)
SELECT id, user_id, purpose, relationship_id,
    CASE WHEN purpose = 'coach_thread' THEN 'chat' END,
    text_version, given_at, withdrawn_at
FROM ai_consents;
DROP TABLE ai_consents;
ALTER TABLE ai_consents_v12 RENAME TO ai_consents;
CREATE UNIQUE INDEX ai_consents_one_open
    ON ai_consents (user_id, purpose, ifnull(relationship_id, 0), ifnull(use, ''))
    WHERE withdrawn_at IS NULL;
CREATE INDEX ai_consents_relationship ON ai_consents (relationship_id);
CREATE TRIGGER ai_consents_only_withdrawn BEFORE UPDATE ON ai_consents
WHEN OLD.withdrawn_at IS NOT NULL OR NEW.withdrawn_at IS NULL OR NEW.id IS NOT OLD.id
    OR NEW.user_id IS NOT OLD.user_id OR NEW.purpose IS NOT OLD.purpose
    OR NEW.relationship_id IS NOT OLD.relationship_id OR NEW.use IS NOT OLD.use
    OR NEW.text_version IS NOT OLD.text_version OR NEW.given_at IS NOT OLD.given_at
BEGIN SELECT RAISE(ABORT, 'a consent only changes when it is withdrawn'); END;

PRAGMA user_version = 12;
"""

# T11.9 (migration 13): the gymer's count of model-backed dish suggestions, one row per suggestion
# holding only the gymer and the Europe/Berlin day, no time. dish_counts.try_count() deletes the
# gymer's rows of other days in the same transaction as it adds one, so only the day of the latest
# suggestion is kept; a row is never changed in place.
_V13 = """
CREATE TABLE dish_suggestion_counts (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id),
    day TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(day) IS day)
) STRICT;
CREATE INDEX dish_suggestion_counts_user_day ON dish_suggestion_counts (user_id, day);
CREATE TRIGGER dish_suggestion_counts_never_changed BEFORE UPDATE ON dish_suggestion_counts
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 13;
"""

# T11.11 (migration 14): the coach's own video link on a recipe and its click count. The link is
# part of a version (an edit that adds, changes or removes it is a new version), checked in code
# against config (values.video_link(): an https video page on an allowed host); the CHECK here is
# a backstop. A
# counted click is one row holding only the recipe: no user, no time, never changed; the count is
# the number of rows. They go with the recipe (recipes.delete_recipe(), my_data).
_V14 = """
ALTER TABLE recipe_versions ADD COLUMN video_url TEXT
    CHECK (video_url IS NULL OR video_url GLOB 'https://*');

CREATE TABLE recipe_video_clicks (
    id INTEGER PRIMARY KEY,
    recipe_id INTEGER NOT NULL REFERENCES recipes (id)
) STRICT;
CREATE INDEX recipe_video_clicks_recipe ON recipe_video_clicks (recipe_id);
CREATE TRIGGER recipe_video_clicks_never_changed BEFORE UPDATE ON recipe_video_clicks
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 14;
"""

# T11.6b (migration 15): a message the coach sent from an AI reply draft they approved carries the
# flag, which shows both sides the "AI draft approved by the coach" label. It is part of the row:
# in both sides' exports (message.*) and deleted with the message. Messages stored before are 0.
# The server sets it only from the page's approval mark (src/realtime/approvals.py), never from a
# frame; messages.send_message() refuses it from anyone but the thread's coach.
_V15 = """
ALTER TABLE messages ADD COLUMN from_ai_draft INTEGER NOT NULL DEFAULT 0
    CHECK (from_ai_draft IN (0, 1));

PRAGMA user_version = 15;
"""

# T11.21 (migration 16): a gymer asks their coach to add a food the USDA table lacks, and the coach
# answers with a recipe of their own or closes the request with a reason from a fixed list. A
# request keeps the gymer's open nutrition consent it was asked under (`consent_id`): it is open
# while that consent is open (the open_shares view, which now names the consent) and it has no
# answer, so a stopped share or an ended relationship closes it for good, also when the gymer shares
# again (a new consent row). The name and the note are the gymer's own text, checked in code against
# config; the coach's answer is a row of its own, so no row is changed in place. The recipe is kept
# by its ID with no foreign key, as meal_items.from_recipe is (recipes uses AUTOINCREMENT, so an ID
# is never given again): the coach's delete leaves the answer, shown without the recipe. Both go
# with either side's data (my_data.delete_user_data()). audit_log is rebuilt again, as in _V9, with
# the new action `food_request_answered`.
_V16 = """
DROP VIEW open_shares;
CREATE VIEW open_shares AS
SELECT relationship.coach_id, relationship.client_id, consent.scope, consent.id AS consent_id
FROM coach_clients AS relationship
JOIN consents AS consent ON consent.relationship_id = relationship.id
WHERE relationship.status = 'active' AND consent.revoked_at IS NULL;

CREATE TABLE food_requests (
    id INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES users (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    consent_id INTEGER NOT NULL REFERENCES consents (id),
    name TEXT NOT NULL CHECK (length(name) > 0),
    note TEXT CHECK (note IS NULL OR length(note) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX food_requests_client ON food_requests (client_id);
CREATE INDEX food_requests_coach ON food_requests (coach_id);
CREATE TRIGGER food_requests_never_changed BEFORE UPDATE ON food_requests
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE food_request_answers (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL UNIQUE REFERENCES food_requests (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    recipe_id INTEGER CHECK (recipe_id IS NULL OR recipe_id > 0),
    reason TEXT CHECK (reason IS NULL OR reason IN ('in_table', 'not_buildable', 'unclear')),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK ((recipe_id IS NULL) <> (reason IS NULL))
) STRICT;
CREATE INDEX food_request_answers_coach ON food_request_answers (coach_id);
CREATE TRIGGER food_request_answers_never_changed BEFORE UPDATE ON food_request_answers
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE audit_log_v16 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered', 'target_set', 'suggestions_set', 'meal_plan_set',
            'food_request_answered')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v16 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v16 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 16;
"""

# T11.25 (migration 17): a gymer's comment beside their stars for a recipe, in their own words. A
# comment needs a rating of the same recipe (src/store/recipe_comments.py checks it) and keeps the
# recipe version it was written about, so the coach's page can mark one written about an earlier
# version by the version, never by comparing times. A row is never changed in place; a new comment
# deletes the gymer's earlier comments of that recipe in the same transaction (a recorded exception
# to keeping every row: the gymer meant to take the old words back). It goes with the recipe and
# with either side's data (my_data.delete_user_data()); it is never sent to a model.
_V17 = """
CREATE TABLE recipe_comments (
    id INTEGER PRIMARY KEY,
    recipe_id INTEGER NOT NULL REFERENCES recipes (id),
    version_id INTEGER NOT NULL REFERENCES recipe_versions (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX recipe_comments_recipe ON recipe_comments (recipe_id);
CREATE INDEX recipe_comments_client ON recipe_comments (client_id);
CREATE TRIGGER recipe_comments_never_changed BEFORE UPDATE ON recipe_comments
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 17;
"""

# T11.39 (migration 18): the booking calendar. A coach's open time is a slot (its UTC start and its
# length); it changes once, when the coach withdraws it (`withdrawn_at`, as ai_consents.withdrawn_at
# is set), and a trigger refuses any other change. A gymer's booking of a slot names the
# relationship it was made in, so its end closes the booking by the status rule with no write
# (src/store/bookings.py). The coach's confirm or decline and either side's cancel are events of
# their own, so no booking row is changed in place; the status is worked out from them. No row holds
# free text. They go with either side's data (my_data.delete_user_data()).
_V18 = """
CREATE TABLE booking_slots (
    id INTEGER PRIMARY KEY,
    coach_id TEXT NOT NULL REFERENCES users (id),
    starts_at TEXT NOT NULL
        CHECK (starts_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(starts_at) IS substr(starts_at, 1, 10)),
    minutes INTEGER NOT NULL CHECK (minutes IN (30, 45, 60)),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    withdrawn_at TEXT CHECK (
        withdrawn_at IS NULL
        OR withdrawn_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(withdrawn_at) IS substr(withdrawn_at, 1, 10)
    )
) STRICT;
CREATE INDEX booking_slots_coach ON booking_slots (coach_id, starts_at);
CREATE TRIGGER booking_slots_only_withdrawn BEFORE UPDATE ON booking_slots
WHEN OLD.withdrawn_at IS NOT NULL OR NEW.withdrawn_at IS NULL OR NEW.id IS NOT OLD.id
    OR NEW.coach_id IS NOT OLD.coach_id OR NEW.starts_at IS NOT OLD.starts_at
    OR NEW.minutes IS NOT OLD.minutes OR NEW.created_at IS NOT OLD.created_at
BEGIN SELECT RAISE(ABORT, 'a slot only changes when it is withdrawn'); END;

CREATE TABLE bookings (
    id INTEGER PRIMARY KEY,
    slot_id INTEGER NOT NULL REFERENCES booking_slots (id),
    relationship_id INTEGER NOT NULL REFERENCES coach_clients (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX bookings_slot ON bookings (slot_id);
CREATE INDEX bookings_client ON bookings (client_id);
CREATE INDEX bookings_coach ON bookings (coach_id);
CREATE INDEX bookings_relationship ON bookings (relationship_id);
CREATE TRIGGER bookings_never_changed BEFORE UPDATE ON bookings
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE booking_events (
    id INTEGER PRIMARY KEY,
    booking_id INTEGER NOT NULL REFERENCES bookings (id),
    actor_id TEXT NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL CHECK (kind IN ('confirmed', 'declined', 'cancelled')),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
CREATE INDEX booking_events_booking ON booking_events (booking_id);
CREATE INDEX booking_events_actor ON booking_events (actor_id);
CREATE TRIGGER booking_events_never_changed BEFORE UPDATE ON booking_events
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 18;
"""

# T11.16 (migration 19): the coach's notes about a client, drafted by the AI from the client's own
# messages and stored only after the coach approved them, with the client's consent (e) for this
# relationship. A note belongs to the relationship (so the end of the relationship and the
# withdrawal of (e) delete it, src/store/notes.py) and is never changed in place: a changed note
# is a new row that replaces the earlier one (`replaces`), and a delete removes the whole chain.
# The audit action note_set is added by building audit_log again, as _V16 did.
_V19 = """
CREATE TABLE client_notes (
    id INTEGER PRIMARY KEY,
    relationship_id INTEGER NOT NULL REFERENCES coach_clients (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL
        CHECK (kind IN ('food_preference', 'food_dislike', 'eating_schedule',
            'training_schedule_equipment', 'goal_context')),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0 AND length(text) <= 200),
    replaces INTEGER REFERENCES client_notes (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    CHECK (client_id <> coach_id)
) STRICT;
CREATE INDEX client_notes_relationship ON client_notes (relationship_id);
CREATE INDEX client_notes_client ON client_notes (client_id);
CREATE INDEX client_notes_coach ON client_notes (coach_id);
CREATE TRIGGER client_notes_never_changed BEFORE UPDATE ON client_notes
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE audit_log_v19 (
    id INTEGER PRIMARY KEY,
    actor_id TEXT NOT NULL REFERENCES users (id),
    subject_id TEXT REFERENCES users (id),
    action TEXT NOT NULL
        CHECK (action IN ('read', 'review_approved', 'review_edited', 'review_rejected',
            'review_answered', 'target_set', 'suggestions_set', 'meal_plan_set',
            'food_request_answered', 'note_set')),
    resource_type TEXT NOT NULL CHECK (length(resource_type) > 0),
    resource_id INTEGER,
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10))
) STRICT;
INSERT INTO audit_log_v19 (id, actor_id, subject_id, action, resource_type, resource_id, created_at)
SELECT id, actor_id, subject_id, action, resource_type, resource_id, created_at FROM audit_log;
DROP TABLE audit_log;
ALTER TABLE audit_log_v19 RENAME TO audit_log;
CREATE INDEX audit_log_actor ON audit_log (actor_id);
CREATE INDEX audit_log_subject ON audit_log (subject_id);
CREATE TRIGGER audit_log_never_changed BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 19;
"""

# T11.15 (migration 20): a list the coach saved from an AI draft they approved carries the flag,
# which shows the gymer the "AI draft approved by the coach" label. It is part of the list's row:
# in the gymer's export (food_suggestion_lists.*) and deleted with the list. Lists stored before
# are 0. Only suggestions.add_client_suggestions() sets it, after checking in its own write
# transaction that the client's consent (b) `foods` use is on under the current text.
_V20 = """
ALTER TABLE food_suggestion_lists ADD COLUMN from_ai_draft INTEGER NOT NULL DEFAULT 0
    CHECK (from_ai_draft IN (0, 1));

PRAGMA user_version = 20;
"""

# T11.63 (migration 21): the version of the prompt that drafted each AI text a coach approved and
# the store keeps, as ai_reviews has had since migration 7: a message sent from a reply draft, a
# suggested foods list saved from a draft and a client note (always drafted by AI). Columns added,
# not the tables built again: other tables refer to all three. A row from an AI draft written before
# has no known version and gets 'unknown' (config.PROMPT_VERSION_UNKNOWN); a row not from an AI
# draft holds none (NULL). The triggers refuse 'unknown' or no version on a new AI row, and any
# version on a row a person wrote alone, so the column always says whether, and which, prompt
# wrote it.
# Marking the older AI rows is the one change in place these tables allow, so the migration lifts
# their never-changed trigger for that one statement and puts it back as it was.
_V21 = """
ALTER TABLE messages ADD COLUMN prompt_version TEXT
    CHECK (prompt_version = 'unknown'
        OR (length(prompt_version) = 12 AND prompt_version NOT GLOB '*[^0-9a-f]*'));
DROP TRIGGER messages_never_changed;
UPDATE messages SET prompt_version = 'unknown' WHERE from_ai_draft = 1;
CREATE TRIGGER messages_never_changed BEFORE UPDATE ON messages
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER messages_prompt_version_known BEFORE INSERT ON messages
WHEN (NEW.from_ai_draft = 1 AND (NEW.prompt_version IS NULL OR NEW.prompt_version = 'unknown'))
    OR (NEW.from_ai_draft = 0 AND NEW.prompt_version IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'a message from an AI draft, and only one, names its prompt version');
END;

ALTER TABLE food_suggestion_lists ADD COLUMN prompt_version TEXT
    CHECK (prompt_version = 'unknown'
        OR (length(prompt_version) = 12 AND prompt_version NOT GLOB '*[^0-9a-f]*'));
DROP TRIGGER food_suggestion_lists_never_changed;
UPDATE food_suggestion_lists SET prompt_version = 'unknown' WHERE from_ai_draft = 1;
CREATE TRIGGER food_suggestion_lists_never_changed BEFORE UPDATE ON food_suggestion_lists
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER food_suggestion_lists_prompt_version_known BEFORE INSERT ON food_suggestion_lists
WHEN (NEW.from_ai_draft = 1 AND (NEW.prompt_version IS NULL OR NEW.prompt_version = 'unknown'))
    OR (NEW.from_ai_draft = 0 AND NEW.prompt_version IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'a list from an AI draft, and only one, names its prompt version');
END;

ALTER TABLE client_notes ADD COLUMN prompt_version TEXT NOT NULL DEFAULT 'unknown'
    CHECK (prompt_version = 'unknown'
        OR (length(prompt_version) = 12 AND prompt_version NOT GLOB '*[^0-9a-f]*'));
CREATE TRIGGER client_notes_prompt_version_known BEFORE INSERT ON client_notes
WHEN NEW.prompt_version = 'unknown'
BEGIN SELECT RAISE(ABORT, 'a new note names its prompt version'); END;

PRAGMA user_version = 21;
"""

# T11.68 (migration 22): the rate limit per signed-in or demo user, and the app's spend per day.
# request_days holds one row per accepted request of the user's latest request day (the
# Europe/Berlin day, no time), request_minutes one row per accepted request of the minute of their
# latest request (in UTC, so a minute never repeats, not even when the clocks go back);
# request_counts.try_acquire() deletes the user's rows of other days and minutes in the same
# transaction as it adds them. Both are WITHOUT ROWID, keyed by the user, the day or minute and the
# request's number within it, so the file keeps them in key order, not in the order they were
# written: within a day or a minute it does not show whose request came first, though the minute
# dates each user's latest request (and the -wal file keeps commit order until a checkpoint).
# SQLite reads an hour of 24 as the day's end, so the minute's CHECK refuses it on its own.
# app_spend holds one row per model or embedding call made with the owner's key: the Berlin day,
# the tokens and the cost in millionths of a dollar, no user; spend.add() deletes earlier days'.
_V22 = """
CREATE TABLE request_days (
    user_id TEXT NOT NULL REFERENCES users (id),
    day TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(day) IS day),
    n INTEGER NOT NULL CHECK (n >= 1),
    PRIMARY KEY (user_id, day, n)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER request_days_never_changed BEFORE UPDATE ON request_days
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE request_minutes (
    user_id TEXT NOT NULL REFERENCES users (id),
    minute TEXT NOT NULL
        CHECK (minute GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'
            AND strftime('%Y-%m-%dT%H:%M', minute) IS minute AND substr(minute, 12, 2) < '24'),
    n INTEGER NOT NULL CHECK (n >= 1),
    PRIMARY KEY (user_id, minute, n)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER request_minutes_never_changed BEFORE UPDATE ON request_minutes
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

CREATE TABLE app_spend (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(day) IS day),
    tokens INTEGER NOT NULL CHECK (tokens >= 0),
    cost_micro_usd INTEGER NOT NULL CHECK (cost_micro_usd >= 0)
) STRICT;
CREATE INDEX app_spend_day ON app_spend (day);
CREATE TRIGGER app_spend_never_changed BEFORE UPDATE ON app_spend
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 22;
"""

# T11.77: a note's text is sealed in code (src/store/crypto.py), and a sealed text is longer
# than the note, so its length limit (config.MAX_NOTE_CHARS) is checked in code only
# (notes.add_client_note()); the table is built again without it, everything else as it was.
# Nothing refers to client_notes but its own `replaces`, so dropping the old table after the copy
# breaks no reference. The rows of the free-text columns are sealed right after this script, in
# the same transaction (src/store/sealing.py, db.migrate()), which also writes the key's check
# value into store_key_check (one row, no personal data): every later connection opens it first.
_V23 = """
CREATE TABLE client_notes_v23 (
    id INTEGER PRIMARY KEY,
    relationship_id INTEGER NOT NULL REFERENCES coach_clients (id),
    coach_id TEXT NOT NULL REFERENCES users (id),
    client_id TEXT NOT NULL REFERENCES users (id),
    kind TEXT NOT NULL
        CHECK (kind IN ('food_preference', 'food_dislike', 'eating_schedule',
            'training_schedule_equipment', 'goal_context')),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    replaces INTEGER REFERENCES client_notes_v23 (id),
    created_at TEXT NOT NULL
        CHECK (created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*+00:00'
            AND date(created_at) IS substr(created_at, 1, 10)),
    prompt_version TEXT NOT NULL DEFAULT 'unknown'
        CHECK (prompt_version = 'unknown'
            OR (length(prompt_version) = 12 AND prompt_version NOT GLOB '*[^0-9a-f]*')),
    CHECK (client_id <> coach_id)
) STRICT;
INSERT INTO client_notes_v23 (
    id, relationship_id, coach_id, client_id, kind, text, replaces, created_at, prompt_version
)
SELECT id, relationship_id, coach_id, client_id, kind, text, replaces, created_at, prompt_version
FROM client_notes ORDER BY id;
DROP TABLE client_notes;
ALTER TABLE client_notes_v23 RENAME TO client_notes;
CREATE INDEX client_notes_relationship ON client_notes (relationship_id);
CREATE INDEX client_notes_client ON client_notes (client_id);
CREATE INDEX client_notes_coach ON client_notes (coach_id);
CREATE TRIGGER client_notes_never_changed BEFORE UPDATE ON client_notes
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;
CREATE TRIGGER client_notes_prompt_version_known BEFORE INSERT ON client_notes
WHEN NEW.prompt_version = 'unknown'
BEGIN SELECT RAISE(ABORT, 'a new note names its prompt version'); END;

CREATE TABLE store_key_check (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    value TEXT NOT NULL
) STRICT;
CREATE TRIGGER store_key_check_never_changed BEFORE UPDATE ON store_key_check
BEGIN SELECT RAISE(ABORT, 'stored records are never changed in place'); END;

PRAGMA user_version = 23;
"""

# The schema version whose migration seals the free-text columns' existing rows (T11.77).
SEALED_SINCE = 23

# In order: MIGRATIONS[0] creates version 1, MIGRATIONS[1] takes it to version 2, and so on.
MIGRATIONS: tuple[str, ...] = (
    _V1,
    _V2,
    _V3,
    _V4,
    _V5,
    _V6,
    _V7,
    _V8,
    _V9,
    _V10,
    _V11,
    _V12,
    _V13,
    _V14,
    _V15,
    _V16,
    _V17,
    _V18,
    _V19,
    _V20,
    _V21,
    _V22,
    _V23,
)
