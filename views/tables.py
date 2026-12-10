"""Table rows, cells and text lines the views show, built from results in a given language.

Imports no streamlit (T8.1): each function takes the language as a parameter, so it is unit-tested
without AppTest.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from src import chat, config, dashboard, exercises, i18n, metrics, units, usage
from src.i18n import Language
from src.profile import Goal
from src.store.notifications import Notification
from src.tools import client_thread, coach_clients, registry
from src.tools.energy import Macro, MacroTargetsResult, TdeeResult
from src.tools.food import FoodLookupResult

# The start of a line Markdown would read as a block: "#", "-", "+", "=" or "1." / "1)". A ">"
# (quote) is not here: chat.escape_markdown() escapes it first, so keep both in step.
LINE_START = re.compile(r"^(\d*)([#+=.)-])")
# Where Streamlit's Markdown (remark-gfm) starts a link of its own in plain text: "www." (any
# case), a scheme's colon ("https:", "http:") and an e-mail address's "@". It finds them in the
# text after the Markdown is parsed, so a backslash escape does not stop it; a word joiner (U+2060,
# invisible) does, as its patterns need "www" right before the dot, the colon right after the
# scheme and a letter right before the "@" (checked in a browser, 2026-11-06). No word
# boundary: remark-gfm links after any punctuation, "_" included ("x_www."), and a joiner
# too many ("wwww.") does no harm.
_AUTOLINK_STARTS = re.compile(r"(?:www(?=\.)|https?(?=:)|mailto(?=:))|(?=@)", re.I)
WORD_JOINER = "\u2060"
# The columns of the Details tab's table of a turn's calls (T5.1), as keys in src/i18n/.
USAGE_COLUMNS = ("step", "model", "input", "cached", "output", "reasoning", "cost")


def dollars(text: str) -> str:
    """Escape the dollar signs of a cost line, so Markdown never reads two as LaTeX."""
    return text.replace("$", r"\$")


def bold_label(line: str) -> str:
    """Return "Label: value" with the label in bold: "**This answer:** 1,234 tokens"."""
    label, value = line.split(": ", 1)
    return f"**{label}:** {value}"


def one_line(text: str) -> str:
    """Return text on one line, escaped, so it adds no formatting, image or link to a list."""
    # No link either: a model's text could otherwise offer one that carries a client's figure to
    # another host.
    unlinked = _AUTOLINK_STARTS.sub(lambda found: found.group() + WORD_JOINER, text)
    # An escaped "&" keeps Markdown from decoding a character reference ("&#58;", "&commat;")
    # into the colon, dot or "@" of a link after the joiners are placed.
    line = chat.escape_markdown(" ".join(unlinked.split())).replace("&", r"\&")
    # A line start Markdown reads as a heading, quote, list or rule ("# Big", "> x", "1. x").
    return LINE_START.sub(r"\1\\\2", line)


def columns(names: tuple[str, ...], rows: list[list[str]]) -> dict[str, list[str]]:
    """Return rows of cells as columns by name, for st.dataframe."""
    return {name: [row[i] for row in rows] for i, name in enumerate(names)}


def distinct_filters(
    searches: Sequence[chat.SearchDetails],
) -> tuple[tuple[str, ...], tuple[int, ...], tuple[int, ...]]:
    """Return the topics, years and tiers the searches filtered by, each once, in order (T9.3)."""
    topics = dict.fromkeys(topic for details in searches for topic in details.topics)
    years = dict.fromkeys(d.min_year for d in searches if d.min_year is not None)
    tiers = dict.fromkeys(d.evidence_tier for d in searches if d.evidence_tier is not None)
    return tuple(topics), tuple(years), tuple(tiers)


def tier_label(tier: int, lang: Language) -> str:
    """Return the name of an evidence tier, or "Review" for a tier the app does not know."""
    return (
        i18n.t(f"tier.{tier}", lang)
        if tier in config.EVIDENCE_TIERS
        else i18n.t("tier.unknown", lang)
    )


def topic_label(topic: str, lang: Language) -> str:
    """Return a topic filter's name, or the topic itself if the app does not know it."""
    return i18n.t(f"topic.{topic}", lang) if topic in config.TOPICS else topic


def fiber_text(fiber_g: float | None, lang: Language) -> str:
    """Return a food's fiber in grams, or "not reported" when USDA gives no value."""
    if fiber_g is None:
        return i18n.t("food.not_reported", lang)
    return f"{i18n.plain(fiber_g, lang)} g"


def macro_label(name: str, lang: Language) -> str:
    """Return a macro's name ("Protein", "Carbohydrate", "Fat") in the given language."""
    return i18n.t(f"macro.{name.lower()}", lang)


def macro_parts(targets: MacroTargetsResult) -> dict[str, tuple[Macro, int]]:
    """Return each macro's target and its kcal per gram, by name, in the macro colours' order."""
    parts = {
        "Protein": (targets.protein, config.KCAL_PER_G_PROTEIN),
        "Carbohydrate": (targets.carbohydrate, config.KCAL_PER_G_CARBOHYDRATE),
        "Fat": (targets.fat, config.KCAL_PER_G_FAT),
    }
    return {name: (macro, kcal) for name, (macro, kcal) in parts.items() if macro is not None}


def macro_kcal(targets: MacroTargetsResult) -> dict[str, int]:
    """Return the kcal a day each macro's target gives, by name."""
    return {name: macro.grams * kcal for name, (macro, kcal) in macro_parts(targets).items()}


def has_targets(result: object) -> bool:
    """Return whether a result holds complete daily targets to show."""
    return (
        isinstance(result, registry.MacroToolResult)
        and result.status == "ok"
        and result.targets.kcal_target is not None
        and bool(result.targets.weight_kg)
        and result.energy_needs.tdee_kcal is not None
        and len(macro_parts(result.targets)) == len(config.MACRO_COLORS)
    )


def per_body_weight(
    macro: Macro, targets: MacroTargetsResult, system: units.UnitSystem, lang: Language
) -> str:
    """Show a macro's grams per body weight in the user's units, rounded once."""
    # From the grams and the weight, not Macro.g_per_kg, which is already rounded to 0.1: rounding
    # it again would show 1.1 g/kg for 42 g at 40.1 kg (1.047).
    return units.format_grams_per_body_weight(macro.grams, targets.weight_kg or 0, system, lang)


def macro_cells(
    macro: Macro, targets: MacroTargetsResult, system: units.UnitSystem, lang: Language
) -> list[str]:
    """Return one macro's grams, share of the kcal and grams per body weight, as table cells."""
    return [
        f"{i18n.number(macro.grams, lang)} g",
        i18n.percent(macro.percent, lang),
        per_body_weight(macro, targets, system, lang),
    ]


def protein_range(targets: MacroTargetsResult, system: units.UnitSystem, lang: Language) -> str:
    """Return the sources' protein range for this body weight, in grams and per body weight."""
    # Always set with status "ok"; the fallback only satisfies the type.
    low, high = targets.protein_g_range or (0, 0)
    per_low, per_high = (
        units.format_per_body_weight(value, system, lang) for value in config.PROTEIN_G_PER_KG_RANGE
    )
    return i18n.t(
        "targets.protein_range",
        lang,
        low=i18n.number(low, lang),
        high=i18n.number(high, lang),
        per_low=per_low,
        per_high=per_high,
    )


def kcal_delta(difference: int, lang: Language) -> str | None:
    """Return the daily target's surplus or deficit against daily energy needs, or None."""
    # Short, as a longer delta is cut off in a quarter of the tab; the caption below says more.
    if difference == 0:
        return None
    return f"{'+' if difference > 0 else '-'}{i18n.number(abs(difference), lang)} kcal"


def goal_line(goal: Goal, difference: int, lang: Language) -> str:
    """Say the goal and how far the daily target is from daily energy needs."""
    name = i18n.t(f"goal.{goal}", lang)
    if difference == 0:
        return i18n.t("targets.at_maintenance", lang, goal=name)
    key = "targets.above_maintenance" if difference > 0 else "targets.below_maintenance"
    return i18n.t(key, lang, goal=name, kcal=i18n.number(abs(difference), lang))


def tdee_rows(result: TdeeResult, lang: Language) -> dict[str, str]:
    """Return calculate_tdee's result as label and value pairs: resting energy, factor, needs."""
    per_day = i18n.t("unit.kcal_per_day", lang)
    return {
        i18n.t("tdee.bmr", lang): f"{i18n.number(result.bmr_kcal, lang)} {per_day}",
        i18n.t("tdee.factor", lang): i18n.plain(result.activity_factor, lang),
        i18n.t("tdee.tdee", lang): f"{i18n.number(result.tdee_kcal, lang)} {per_day}",
    }


def macro_summary_rows(result: registry.MacroToolResult, lang: Language) -> dict[str, str]:
    """Return the daily target, its range, energy needs and protein range as label/value pairs."""
    targets = result.targets
    low, high = targets.kcal_range or (targets.kcal_target, targets.kcal_target)
    protein_low, protein_high = targets.protein_g_range or (0, 0)
    return {
        i18n.t("targets.daily_target", lang): f"{i18n.number(targets.kcal_target, lang)} kcal",
        i18n.t("macros.range", lang): f"{i18n.number(low, lang)}-{i18n.number(high, lang)} kcal",
        i18n.t("macros.needs", lang): f"{i18n.number(result.energy_needs.tdee_kcal, lang)} kcal",
        i18n.t("macros.protein_range", lang): (
            f"{i18n.number(protein_low, lang)}-{i18n.number(protein_high, lang)} g"
        ),
    }


def macro_table(
    targets: MacroTargetsResult, system: units.UnitSystem, lang: Language
) -> dict[str, list[str]]:
    """Return each macro's grams a day, share and grams per body weight, as table columns."""
    macros = macro_parts(targets)
    # Per body weight in the units the user chose now (g/kg or g/lb; AC-8).
    cells = [macro_cells(macro, targets, system, lang) for macro, _ in macros.values()]
    return {
        i18n.t("macros.macro", lang): [macro_label(name, lang) for name in macros],
        i18n.t("macros.per_day", lang): [row[0] for row in cells],
        i18n.t("macros.share", lang): [row[1] for row in cells],
        i18n.t("macros.per_weight", lang, unit=units.weight_unit(system)): [
            row[2] for row in cells
        ],
    }


def food_rows(result: FoodLookupResult, lang: Language) -> dict[str, str]:
    """Return a found food as label and value pairs: the USDA food, amount and nutrients."""
    nutrients = result.nutrients
    rows = {
        i18n.t("food.usda_food", lang): result.matched_name or "",
        i18n.t("food.amount", lang): f"{i18n.plain(result.grams, lang)} g",
        i18n.t("nutrient.energy", lang): f"{i18n.number(nutrients.kcal, lang)} kcal",
        i18n.t("nutrient.protein", lang): f"{i18n.plain(nutrients.protein_g, lang)} g",
        i18n.t("nutrient.carbohydrate", lang): f"{i18n.plain(nutrients.carbohydrate_g, lang)} g",
        i18n.t("nutrient.fat", lang): f"{i18n.plain(nutrients.fat_g, lang)} g",
        i18n.t("nutrient.fiber", lang): fiber_text(nutrients.fiber_g, lang),
    }
    if result.alternatives:
        rows[i18n.t("food.close_alternatives", lang)] = "; ".join(result.alternatives)
    return rows


def usage_step(step: str, lang: Language) -> str:
    """Return the name of a call's step in the given language."""
    if step == config.USAGE_STEP_REWRITE:
        return i18n.t("usage.step.rewrite", lang)
    if step == config.USAGE_STEP_SEARCH:
        return i18n.t("usage.step.search", lang)
    answer = usage.ANSWER_STEP.fullmatch(step)
    return i18n.t("usage.step.answer", lang, round=int(answer[1])) if answer else step


def usage_rows(turn_usage: usage.TurnUsage, lang: Language) -> dict[str, list]:
    """Return a turn's calls as table columns: step, model, the token counts and the cost."""
    rows = [
        [
            usage_step(call.step, lang),
            call.model,
            call.input_tokens,
            call.cached_tokens,
            call.output_tokens,
            call.reasoning_tokens,
            usage.format_cost(cost, lang),
        ]
        for call, cost in zip(turn_usage.calls, turn_usage.costs, strict=True)
    ]
    names = [i18n.t(f"usage.col.{column}", lang) for column in USAGE_COLUMNS]
    return {name: [row[i] for row in rows] for i, name in enumerate(names)}


def cache_line(turn_usage: usage.TurnUsage, lang: Language) -> str:
    """Return the turn's cached share of its input and what it saved, or that none was cached."""
    cached, total = turn_usage.cached_tokens, turn_usage.input_tokens
    if cached == 0:
        return i18n.t("usage.cached_none", lang)
    numbers = {
        "cached": i18n.number(cached, lang),
        "total": i18n.number(total, lang),
        "percent": i18n.percent(usage.cached_percent(cached, total), lang),
    }
    if turn_usage.saved is None:
        return i18n.t("usage.cached_unpriced", lang, **numbers)
    saved = dollars(usage.format_cost(turn_usage.saved, lang))
    return i18n.t("usage.cached", lang, saved=saved, **numbers)


# The kinds of records a gymer's My data page lists (T9.5), in the store's names, and the columns
# each table shows, as keys under "my_data.col." in src/i18n/.
STORED_KINDS = (
    "profile_entries",
    "body_measurements",
    "nutrition_targets",
    "meal_items",
    "workout_sessions",
    "preferences",
)
# The kinds each role keeps: a gymer's records, a coach's own working preferences (T9.7).
STORED_KINDS_BY_ROLE: dict[str, tuple[str, ...]] = {
    "gymer": tuple(kind for kind in STORED_KINDS if kind != "preferences"),
    "coach": ("preferences",),
}
STORED_COLUMNS: dict[str, tuple[str, ...]] = {
    "profile_entries": ("saved", "height", "age", "sex", "activity", "goal"),
    "body_measurements": ("day", "weight"),
    "nutrition_targets": ("from", "kcal", "protein", "carbohydrate", "fat", "set_by"),
    "meal_items": ("day", "meal", "food", "grams", "kcal"),
    "workout_sessions": ("day", "sets", "volume"),
    "preferences": ("saved", "text"),
}


def _day(stamp: str) -> str:
    """Return the day of a stored ISO date or UTC timestamp ("2026-11-02")."""
    return stamp[:10]


def set_by_coach(kind: str, row: dict) -> bool:
    """Return True for a target the gymer's coach set: read-only for the gymer (T9.17)."""
    return kind == "nutrition_targets" and row.get("set_by") == "coach"


def stored_cells(kind: str, row: dict, system: units.UnitSystem, lang: Language) -> list[str]:
    """Return one stored record as the cells of its My data table, in the user's units."""
    cells = {
        "profile_entries": lambda: [
            _day(row["recorded_at"]),
            units.format_height(row["height_cm"], system),
            str(row["age"]),
            i18n.t(f"sex.{row['sex']}", lang),
            i18n.t(f"activity_short.{row['activity']}", lang),
            i18n.t(f"goal.{row['goal']}", lang),
        ],
        "body_measurements": lambda: [
            row["measured_on"],
            units.format_weight(row["weight_kg"], system, lang),
        ],
        "nutrition_targets": lambda: [
            row["effective_from"],
            i18n.number(row["kcal"], lang),
            i18n.number(row["protein_g"], lang),
            i18n.number(row["carbs_g"], lang),
            i18n.number(row["fat_g"], lang),
            i18n.t(f"my_data.set_by.{row['set_by']}", lang),
        ],
        "meal_items": lambda: [
            row["consumed_on"],
            i18n.t(f"my_data.meal.{row['meal']}", lang),
            row["food_name"],
            i18n.t("my_data.grams", lang, value=i18n.plain(row["grams"], lang)),
            i18n.number(row["kcal"], lang),
        ],
        "workout_sessions": lambda: [
            row["performed_on"],
            str(len(row["sets"])),
            volume_text(metrics.session_volume(row), system, lang),
        ],
        "preferences": lambda: [_day(row["created_at"]), row["text"]],
    }
    return cells[kind]()


def stored_table(
    kind: str, rows: list[dict], system: units.UnitSystem, lang: Language
) -> dict[str, list[str]]:
    """Return a kind's stored records as columns by translated name, for st.dataframe."""
    names = tuple(i18n.t(f"my_data.col.{name}", lang) for name in STORED_COLUMNS[kind])
    return columns(names, [stored_cells(kind, row, system, lang) for row in rows])


def volume_text(volume_kg: float, system: units.UnitSystem, lang: Language) -> str:
    """Return a volume (reps x weight) in the user's units, as a whole number: "1,480 kg"."""
    value = volume_kg if system == "metric" else units.kg_to_lb(volume_kg)
    return f"{i18n.number(round(value), lang)} {units.weight_unit(system)}"


def exercise_label(exercise_id: str, lang: Language) -> str:
    """Return an exercise's name with its muscle group: "Squat · Legs"."""
    exercise = exercises.by_id().get(exercise_id)
    if exercise is None:
        return exercise_id  # an ID no longer on the list is shown as it is
    group = i18n.t(f"muscle.{exercise.muscle_group}", lang)
    return f"{exercise.name[lang]} · {group}"


def rpe_text(rpe: float | None, lang: Language) -> str:
    """Return a set's RPE, or a dash when none was given."""
    return "–" if rpe is None else i18n.plain(rpe, lang)


# The columns of the Workouts page's tables (T9.14), as keys under "workouts.col." in src/i18n/.
SET_COLUMNS = ("set", "exercise", "reps", "weight", "rpe")
WEEK_COLUMNS = ("exercise", "sets", "reps", "volume", "top_weight")


def sets_table(sets: Sequence[dict], system: units.UnitSystem, lang: Language) -> dict:
    """Return a workout's sets as table columns: set number, exercise, reps, weight and RPE."""
    rows = [
        [
            str(number),
            exercise_label(item["exercise_id"], lang),
            str(item["reps"]),
            units.format_weight(item["weight_kg"], system, lang),
            rpe_text(item["rpe"], lang),
        ]
        for number, item in enumerate(sets, start=1)
    ]
    return columns(tuple(i18n.t(f"workouts.col.{name}", lang) for name in SET_COLUMNS), rows)


def training_week_table(
    week: metrics.TrainingWeek, system: units.UnitSystem, lang: Language
) -> dict[str, list[str]]:
    """Return a week's exercises as columns: sets, reps, volume and top weight (facts only)."""
    rows = [
        [
            exercise_label(exercise.exercise_id, lang),
            str(exercise.sets),
            str(exercise.reps),
            volume_text(exercise.volume_kg, system, lang),
            units.format_weight(exercise.top_weight_kg, system, lang),
        ]
        for exercise in week.exercises
    ]
    return columns(tuple(i18n.t(f"workouts.col.{name}", lang) for name in WEEK_COLUMNS), rows)


def training_week_line(week: metrics.TrainingWeek, system: units.UnitSystem, lang: Language) -> str:
    """Say the week's days and its sessions, sets and volume on one line."""
    return i18n.t(
        "workouts.week_line",
        lang,
        start=week.start.isoformat(),
        end=week.end.isoformat(),
        sessions=str(week.sessions),
        sets=str(week.sets),
        volume=volume_text(week.volume_kg, system, lang),
    )


def session_line(session: dict, system: units.UnitSystem, lang: Language) -> str:
    """Say a workout's day, its number of sets and its volume on one line."""
    return i18n.t(
        "workouts.session_line",
        lang,
        day=session["performed_on"],
        sets=str(len(session["sets"])),
        volume=volume_text(metrics.session_volume(session), system, lang),
    )


def entry_label(kind: str, row: dict, system: units.UnitSystem, lang: Language) -> str:
    """Return one record on one line for the "delete one entry" picker: its kind and its cells."""
    return " · ".join(
        (i18n.t(f"my_data.kind.{kind}", lang), *stored_cells(kind, row, system, lang))
    )


# The columns of the coach's client list (T9.12; the week's values since T9.15), as keys under
# "clients.col." in src/i18n/; the former clients keep only their name and days, as they no longer
# share their data (T9.15).
CLIENT_COLUMNS = ("name", "since", "follow_up", "logged", "kcal", "sessions", "weight", "review")
FORMER_COLUMNS = ("name", "since", "ended")
INVITATION_COLUMNS = ("created", "expires", "state")


def logged_days_line(week: metrics.WeekMetrics, lang: Language) -> str:
    """Say how many days of the whole week were logged: "3 of 7 days logged" (AC-26)."""
    # Out of seven, also for the week in progress.
    return i18n.t("week.logged_days", lang, logged=week.logged_days, days=week.days_in_week)


def kcal_vs_target(week: metrics.WeekMetrics, lang: Language) -> str:
    """Return the average kcal over the logged days against the target: "2,150 / 2,400 kcal"."""
    if week.average is None:
        return i18n.t("week.nothing_logged", lang)
    average = i18n.number(round(week.average.kcal), lang)
    if week.target is None:
        return i18n.t("week.kcal_no_target", lang, average=average)
    target = i18n.number(round(week.target.kcal), lang)
    return i18n.t("week.kcal_vs_target", lang, average=average, target=target)


def average_line(average: metrics.Intake, lang: Language) -> str:
    """Return the averages over the logged days on one line: kcal and the three macros in g."""
    return i18n.t(
        "week.average_line",
        lang,
        kcal=i18n.number(round(average.kcal), lang),
        protein=i18n.number(round(average.protein_g), lang),
        carbohydrate=i18n.number(round(average.carbohydrate_g), lang),
        fat=i18n.number(round(average.fat_g), lang),
    )


def target_line(target: metrics.Target | None, lang: Language) -> str:
    """Return the week's daily target, who set it and from when; or that there is none."""
    if target is None:
        return i18n.t("week.no_target", lang)
    return i18n.t(
        "week.target_line",
        lang,
        kcal=i18n.number(round(target.kcal), lang),
        source=i18n.t(f"week.target_by.{target.set_by}", lang),
        day=target.effective_from.isoformat(),
    )


def weight_change_text(change_kg: float, system: units.UnitSystem, lang: Language) -> str:
    """Return a weight change with its sign, in the user's units: "+0.5 kg", "-0.6 kg"."""
    # "+ 0.0" turns a change that rounds to -0.0 into 0.0, so it is never shown as "-0 kg".
    value = round(change_kg if system == "metric" else units.kg_to_lb(change_kg), 1) + 0.0
    sign = "+" if value > 0 else ""
    return f"{sign}{i18n.plain(value, lang)} {units.weight_unit(system)}"


def body_lines(
    week: dashboard.DashboardWeek, system: units.UnitSystem, lang: Language
) -> list[str]:
    """Return the latest weight up to the week's Sunday and the week's change, as lines."""
    latest = dashboard.latest_weight(week)
    if latest is None:
        return [i18n.t("week.no_weight", lang)]
    lines = [i18n.t("week.weight_latest", lang, weight=weight_on(latest, system, lang))]
    found = week.nutrition
    if found.weight_change_kg is not None:
        lines.append(
            i18n.t(
                "week.weight_change",
                lang,
                day=found.previous_weight_on.isoformat(),
                change=weight_change_text(found.weight_change_kg, system, lang),
            )
        )
    return lines


def weight_on(found: tuple | None, system: units.UnitSystem, lang: Language) -> str:
    """Return a (day, kg) weight as "78.4 kg (2026-11-02)", or a dash when there is none."""
    if found is None:
        return "–"
    day, kg = found
    return i18n.t(
        "week.weight_on", lang, weight=units.format_weight(kg, system, lang), day=day.isoformat()
    )


def review_status(review: dict | None, lang: Language) -> str:
    """Return a review's status and week ("Approved · week of 2026-10-26"), or "None"."""
    if review is None:
        return i18n.t("review.none", lang)
    return i18n.t(
        "review.status_line",
        lang,
        status=i18n.t(f"review.status.{review['status']}", lang),
        week=review["period_start"],
    )


def _review_texts(value: object) -> list[str]:
    """Return every text in a review's field: a text, a list of them, or mappings holding them."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [text for item in value.values() for text in _review_texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _review_texts(item)]
    return []


def review_markdown(final: dict) -> str:
    """Return a review's texts as a Markdown list, each escaped (T9.15's plain view)."""
    # The fallback for a review that does not have T9.16's fields: every text it holds is listed in
    # order, each on one escaped line, so a model's or a coach's text adds no link, image or
    # formatting.
    return "\n".join(f"- {one_line(text)}" for text in _review_texts(final))


_REVIEW_SECTIONS = ("observations", "hypotheses", "recommendations")


def has_review_fields(review: object) -> bool:
    """Return True if a stored review text has T9.16's sections (each a list of items)."""
    return isinstance(review, dict) and all(
        isinstance(review.get(name), list)
        and all(
            isinstance(item, dict) and isinstance(item.get("text"), str) for item in review[name]
        )
        for name in _REVIEW_SECTIONS
    )


def _recommendation_lines(item: dict, lang: Language) -> list[str]:
    """Return a recommendation as escaped lines: its kind and text, its label, training fields."""
    kind = (
        i18n.t(f"review.kind.{item.get('kind')}", lang)
        if item.get("kind")
        in (
            "nutrition",
            "training",
        )
        else ""
    )
    line = f"**{one_line(kind)}:** {one_line(item['text'])}" if kind else one_line(item["text"])
    if item.get("model_suggestion"):
        line += f" *({one_line(i18n.t('review.suggestion', lang))})*"
    lines = [f"- {line}"]
    kcal = review_kcal_line(item, lang)
    if kcal is not None:
        label, value = kcal
        lines.append(f"    - {one_line(label)}: {one_line(value)}")
    for field in ("direction", "source_range", "population"):
        value = item.get(field)
        if isinstance(value, str) and value.strip():
            label = one_line(i18n.t(f"review.{field}", lang))
            lines.append(f"    - {label}: {one_line(value)}")
    return lines


def review_kcal_value(item: dict, field: str) -> int | None:
    """Return a recommendation's stored kcal field as a whole number, or None (absent or null)."""
    # A whole float (1800.0) is accepted by the schema and the checks, so it is shown as 1800 too.
    value = item.get(field)
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value if isinstance(value, int) else None


def _signed(value: int, lang: Language) -> str:
    """Show a kcal change with its sign: +300, -300 or 0, in the language's style."""
    sign = "+" if value > 0 else "-" if value < 0 else ""
    return f"{sign}{i18n.number(abs(value), lang)}"


def review_kcal_line(item: dict, lang: Language) -> tuple[str, str] | None:
    """Return a recommendation's kcal fields as a (label, value) pair, or None when it has none."""
    # A draft stored before T10.2 has neither field, and shows no line.
    target = review_kcal_value(item, "target_kcal")
    change = review_kcal_value(item, "kcal_change")
    if target is not None:
        value = f"{i18n.number(target, lang)} kcal"
        if change is not None:
            value += f" ({_signed(change, lang)})"
        return i18n.t("review.target_kcal", lang), value
    if change is not None:
        value = i18n.t("review.kcal_per_day", lang, value=_signed(change, lang))
        return i18n.t("review.kcal_change", lang), value
    return None


# The order a review's sections are shown in: what the client reported in their messages (T11.14)
# right after the observations from the logged week, under a heading of its own, so neither the
# coach nor the gymer reads it as logged data.
_SHOWN_SECTIONS = ("observations", "client_reported", "hypotheses", "recommendations")


def review_sections(review: dict, lang: Language) -> list[tuple[str, str]]:
    """Return each non-empty section of a review as (heading, escaped Markdown list)."""
    # Every text is escaped onto one line (one_line), so neither the model nor a coach adds a
    # link, image, heading or HTML; the headings and labels are the app's own.
    found = []
    for name in _SHOWN_SECTIONS:
        items = review.get(name) or []
        if name == "client_reported":
            # has_review_fields() checks the three sections every review has; this one only some.
            items = [
                item
                for item in items
                if isinstance(item, dict) and isinstance(item.get("text"), str)
            ]
        if not items:
            continue
        if name == "recommendations":
            lines = [line for item in items for line in _recommendation_lines(item, lang)]
        else:
            lines = [f"- {one_line(item['text'])}" for item in items]
        found.append((i18n.t(f"review.{name}", lang), "\n".join(lines)))
    return found


def _label_number(label: object) -> int | None:
    """Return the number of an [S#] label ("S2" is 2), or None for anything else."""
    if isinstance(label, str) and label[:1] == "S" and label[1:].isdigit():
        return int(label[1:])
    return None


def review_source_lines(review: dict, manifest: dict, lang: Language) -> list[str]:
    """Return each source the review cites as a Markdown line with its credit, in label order."""
    # The review text keeps what each of its [S#] labels cited (weekly_review.cited_sources()), so
    # a label in the text names the same source here; the manifest gives the title, the link, the
    # authors and the licence (approved sources only, docs/SOURCES.md), credited as the chat's
    # source card does, as a review may quote a source's range (copyright policy rule 6). A label
    # or source the app does not know is left out.
    cited = review.get("sources")
    if not isinstance(cited, dict):
        return []
    found = []
    for label in sorted(cited, key=lambda key: _label_number(key) or 0):
        number = _label_number(label)
        ref = cited[label]
        source = manifest.get(ref.get("source_id")) if isinstance(ref, dict) else None
        if number is None or source is None:
            continue
        line = i18n.t(
            "review.source_line", lang, number=number, title=source.title, year=source.year
        )
        found.append(
            f"[{one_line(line)}]({chat.markdown_url(source.url)})"
            f" · {one_line(chat.format_authors(source.authors))}"
            f" · [{one_line(source.license)}]({chat.markdown_url(source.license_url)})"
        )
    return found


def review_heading(review: dict, lang: Language) -> str:
    """Return an approved review's week and the day the coach approved it."""
    return i18n.t(
        "review.heading", lang, week=review["period_start"], day=_day(review["reviewed_at"])
    )


def review_label(review: dict, lang: Language) -> str:
    """Return the label that says a review is an AI draft the coach approved (AC-41)."""
    return i18n.t(
        "review.ai_label_edited" if review["edited_by_coach"] else "review.ai_label", lang
    )


# The label of a thread row by its kind and who reads it (T9.25): the coach's answer is set apart
# from the AI draft above it (AC-41) and is never called "your coach's", as a former coach's
# threads stay on the gymer's page.
_THREAD_LABELS = {
    ("question", "gymer"): "questions.label.my_question",
    ("question", "coach"): "questions.label.client_question",
    ("answer", "gymer"): "questions.label.coach_answer",
    ("answer", "coach"): "questions.label.my_answer",
}


def thread_label(row: dict, viewer: str, lang: Language) -> str:
    """Return a thread row's label (who wrote it, and when in Berlin) for the gymer or the coach."""
    return i18n.t(_THREAD_LABELS[(row["kind"], viewer)], lang, time=berlin_time(row["created_at"]))


def waiting_weeks(reviews: Sequence[dict], rows: Sequence[dict]) -> list[str]:
    """Return the weeks (Mondays, oldest first) of the reviews whose thread waits for an answer."""
    last: dict[int, str] = {}
    for row in rows:
        last[row["review_id"]] = row["kind"]
    weeks = {review["period_start"] for review in reviews if last.get(review["id"]) == "question"}
    return sorted(weeks)


def client_cells(
    relationship: dict, week: dashboard.DashboardWeek, system: units.UnitSystem, lang: Language
) -> dict[str, str]:
    """Return one active client's row by column key; a scope not shared says so (T9.15)."""
    not_shared = i18n.t("clients.not_shared", lang)

    def shared(scope: str, value) -> str:
        """Return the value when the scope is shared, else "Not shared"."""
        return value() if scope in week.shared else not_shared

    return {
        "name": relationship["other_name"],
        "since": _day(relationship["accepted_at"]),
        "logged": shared("nutrition", lambda: logged_days_line(week.nutrition, lang)),
        "kcal": shared("nutrition", lambda: kcal_vs_target(week.nutrition, lang)),
        "sessions": shared("training", lambda: str(week.training.sessions)),
        "weight": shared("body", lambda: weight_on(dashboard.latest_weight(week), system, lang)),
        "review": shared("nutrition", lambda: review_status(dashboard.latest_review(week), lang)),
        "follow_up": follow_up_text(dashboard.follow_up_reasons(week), lang),
    }


def _client_name(reference: str, names: dict[str, str]) -> str:
    """Return the display name a reference stands for in this chat, or the reference itself."""
    return names.get(reference, reference)


CLIENT_TOOL_COLUMNS = ("name", "logged", "sessions", "follow_up")


def client_list_tool_table(
    result: coach_clients.ClientListResult, names: dict[str, str], lang: Language
) -> dict[str, list[str]]:
    """Return list_my_clients' result as the client list's columns, names in place (T9.17)."""
    not_shared = i18n.t("clients.not_shared", lang)
    rows = [
        [
            _client_name(item.client, names),
            not_shared
            if item.logged_days is None
            else i18n.t("week.logged_days", lang, logged=item.logged_days, days=item.days_in_week),
            not_shared if item.workouts is None else str(item.workouts),
            follow_up_text(tuple(item.follow_up_reasons), lang),
        ]
        for item in result.clients
    ]
    return columns(column_names(CLIENT_TOOL_COLUMNS, lang), rows)


def client_thread_tool_table(
    result: client_thread.ThreadResult, lang: Language
) -> dict[str, list[str]]:
    """Return get_client_thread's messages as a table of plain text, oldest first (T11.6a)."""
    sides = {
        "client": i18n.t("coach_ai.from_client", lang),
        "coach": i18n.t("coach_ai.from_coach", lang),
    }
    names = tuple(i18n.t(f"coach_ai.col_{name}", lang) for name in ("from", "day", "time", "text"))
    rows = [
        [sides[item.side], item.day.isoformat(), item.time_of_day, item.text]
        for item in result.messages
    ]
    return columns(names, rows)


def client_week_tool_rows(
    result: coach_clients.ClientWeekResult,
    names: dict[str, str],
    system: units.UnitSystem,
    lang: Language,
) -> dict[str, str]:
    """Return get_client_week's result as label and value pairs, the name in place (T9.17)."""
    not_shared = i18n.t("clients.not_shared", lang)
    nutrition, body, training = result.nutrition, result.body, result.training
    rows = {
        i18n.t("clients.col.name", lang): _client_name(result.client, names),
        i18n.t("tool.client_week.week", lang): i18n.t(
            "tool.client_week.range",
            lang,
            start=result.week_start.isoformat(),
            end=result.week_end.isoformat(),
        ),
        i18n.t("clients.col.logged", lang): not_shared
        if nutrition is None
        else i18n.t(
            "week.logged_days", lang, logged=nutrition.logged_days, days=nutrition.days_in_week
        ),
    }
    if nutrition is not None and nutrition.average_over_logged_days is not None:
        target = nutrition.target
        rows[i18n.t("clients.col.kcal", lang)] = i18n.t(
            "tool.client_week.kcal",
            lang,
            average=i18n.number(round(nutrition.average_over_logged_days.kcal), lang),
            target="–" if target is None else i18n.number(round(target.nutrients.kcal), lang),
        )
    latest = None if body is None else body.latest_weight_kg
    rows[i18n.t("clients.col.weight", lang)] = (
        not_shared
        if body is None
        else "–"
        if latest is None
        else units.format_weight(latest, system, lang)
    )
    rows[i18n.t("clients.col.sessions", lang)] = (
        not_shared if training is None else str(training.sessions)
    )
    rows[i18n.t("clients.col.follow_up", lang)] = follow_up_text(
        tuple(result.follow_up_reasons), lang
    )
    return rows


def follow_up_text(reasons: tuple[str, ...], lang: Language) -> str:
    """Return the client list's follow-up cell: why the client is flagged, or "No" (T9.17)."""
    if not reasons:
        return i18n.t("clients.follow_up.none", lang)
    named = "; ".join(i18n.t(f"clients.follow_up.{reason}", lang) for reason in reasons)
    return i18n.t("clients.follow_up.flagged", lang, reasons=named)


def column_names(keys: tuple[str, ...], lang: Language) -> tuple[str, ...]:
    """Return the translated headers of the client list's columns."""
    return tuple(i18n.t(f"clients.col.{key}", lang) for key in keys)


def client_table(rows: list[dict[str, str]], lang: Language) -> dict[str, list[str]]:
    """Return the active clients' rows (client_cells) as columns, for st.dataframe."""
    return columns(
        column_names(CLIENT_COLUMNS, lang), [[row[key] for key in CLIENT_COLUMNS] for row in rows]
    )


def client_card(row: dict[str, str], lang: Language) -> str:
    """Return one active client's row as a phone card in Markdown: the name, then each value."""
    # The same cells as the table's row (criterion 2), escaped: a display name is the user's text.
    names = column_names(CLIENT_COLUMNS, lang)
    lines = [f"**{one_line(row['name'])}**"]
    lines += [
        f"**{one_line(name)}:** {one_line(row[key])}"
        for key, name in zip(CLIENT_COLUMNS, names, strict=True)
        if key != "name"
    ]
    return "  \n".join(lines)


def former_client_table(rows: list[dict], lang: Language) -> dict[str, list[str]]:
    """Return the ended relationships as columns: the name and the days only (T9.15)."""
    cells = [
        [row["other_name"], _day(row["accepted_at"]), _day(row["ended_at"] or "")] for row in rows
    ]
    return columns(column_names(FORMER_COLUMNS, lang), cells)


def invitation_table(rows: list[dict], lang: Language) -> dict[str, list[str]]:
    """Return a coach's unused codes as columns: created, expires, open or expired (no code)."""
    names = tuple(i18n.t(f"clients.col.{name}", lang) for name in INVITATION_COLUMNS)
    cells = [
        [
            _day(row["created_at"]),
            _day(row["expires_at"]),
            i18n.t("clients.code_expired" if row["expired"] else "clients.code_open", lang),
        ]
        for row in rows
    ]
    return columns(names, cells)


def invitation_label(row: dict, lang: Language) -> str:
    """Return one unused code on one line for the cancel picker: when it was made and expires."""
    return i18n.t(
        "clients.code_label", lang, created=_day(row["created_at"]), expires=_day(row["expires_at"])
    )


# The Today page (T9.13): the meals in the order of a day, and the columns of a meal's table, as
# keys under "today.col." in src/i18n/.
MEALS = ("breakfast", "lunch", "dinner", "snack")
DIARY_COLUMNS = ("food", "grams", "kcal", "protein", "carbohydrate", "fat", "fiber", "source")


@dataclass(frozen=True)
class EntrySources:
    """What the gymer can still read about where an entry came from (T11.25, part B)."""

    # Their current coach's recipes by ID, each at its newest name (recipes.list_recipes()).
    recipe_names: Mapping[int, str]
    # The current relationship's start (UTC text), or None with no coach now.
    since: str | None


NO_SOURCES = EntrySources({}, None)


def _source_key(item: dict, sources: EntrySources) -> tuple:
    """Return where an entry came from as a key that needs no language: () for no mark."""
    recipe_id = item.get("from_recipe")
    if recipe_id is not None:
        # A recipe the gymer can no longer read (deleted, or another coach's) is named by no one.
        if recipe_id in sources.recipe_names:
            return ("recipe", recipe_id)
        return ("recipe_gone",)
    if item.get("from_suggestion"):
        # The flag names no coach: "your coach" only for food logged since the current
        # relationship started, as metrics.suggested_share(since=...) counts it.
        if sources.since is not None and item["recorded_at"] >= sources.since:
            return ("suggested",)
        return ("suggestions",)
    return ()


def _source_text(key: tuple, sources: EntrySources, lang: Language) -> str:
    """Return a source key as plain text in the language, "" for no mark."""
    match key:
        case ("recipe", recipe_id):
            # The coach's own text: plain in a table cell, escaped wherever Markdown reads it.
            return i18n.t("today.from_recipe", lang, name=sources.recipe_names[recipe_id])
        case ("recipe_gone",):
            return i18n.t("today.from_recipe_gone", lang)
        case ("suggested",):
            return i18n.t("today.from_coach_suggestion", lang)
        case ("suggestions",):
            return i18n.t("today.from_suggestions", lang)
    return ""


def entry_source(item: dict, sources: EntrySources, lang: Language) -> str:
    """Return where an entry came from as plain text, or "" for an entry with no mark."""
    return _source_text(_source_key(item, sources), sources, lang)


def _grams(value: float, lang: Language) -> str:
    """Return grams rounded as the food lookup shows them, in the language's decimal style."""
    return i18n.plain(round(value, config.FOOD_DECIMALS), lang)


def meal_groups(items: Sequence[dict]) -> list[tuple[str, list[dict]]]:
    """Return a day's food entries by meal, breakfast first, leaving out meals with none."""
    return [
        (meal, [item for item in items if item["meal"] == meal])
        for meal in MEALS
        if any(item["meal"] == meal for item in items)
    ]


def in_meal_order(rows: Sequence[dict]) -> list[int]:
    """Return the rows' positions by meal, breakfast first, keeping the order within a meal."""
    return sorted(range(len(rows)), key=lambda index: MEALS.index(rows[index]["meal"]))


def food_groups(items: Sequence[dict], sources: EntrySources = NO_SOURCES) -> list[list[dict]]:
    """Return a meal's entries grouped by USDA food and source, in the order first logged."""
    # The ID and the name together: a later USDA release may rename a food, and a line shows one
    # name, so entries stored under two names stay two lines. The source too: a line shows one
    # source, so the same food from a recipe and logged by hand stays two lines.
    groups: dict[tuple, list[dict]] = {}
    for item in items:
        key = (item["fdc_id"], item["food_name"], _source_key(item, sources))
        groups.setdefault(key, []).append(item)
    return list(groups.values())


def _sum(group: Sequence[dict], field: str) -> float:
    """Return the sum of one stored value over a group's entries."""
    return sum(item[field] for item in group)


def _group_fiber(group: Sequence[dict], lang: Language) -> str:
    """Return a group's fiber: a dash when no entry has one, "or more" when only some do."""
    known = [item["fiber_g"] for item in group if item["fiber_g"] is not None]
    if not known:
        return "–"
    if len(known) < len(group):
        return i18n.t("today.fiber_at_least", lang, value=_grams(sum(known), lang))
    return _grams(sum(known), lang)


def _diary_row(
    food: str, group: Sequence[dict], sources: EntrySources, lang: Language
) -> list[str]:
    """Return one table row: the food, the summed grams and nutrients, then the source."""
    return [
        food,
        _grams(_sum(group, "grams"), lang),
        i18n.number(round(_sum(group, "kcal")), lang),
        _grams(_sum(group, "protein_g"), lang),
        _grams(_sum(group, "carbohydrate_g"), lang),
        _grams(_sum(group, "fat_g"), lang),
        _group_fiber(group, lang),
        # Every entry of a group has the same source (food_groups()).
        entry_source(group[0], sources, lang),
    ]


def _diary_columns(rows: list[list[str]], lang: Language) -> dict[str, list[str]]:
    """Return diary rows as columns by translated name, for st.dataframe."""
    names = tuple(i18n.t(f"today.col.{name}", lang) for name in DIARY_COLUMNS)
    return columns(names, rows)


def diary_table(
    items: Sequence[dict], lang: Language, sources: EntrySources = NO_SOURCES
) -> dict[str, list[str]]:
    """Return food entries one row each, as columns by translated name, for st.dataframe."""
    rows = [_diary_row(item["food_name"], [item], sources, lang) for item in items]
    return _diary_columns(rows, lang)


def grouped_diary_table(
    items: Sequence[dict], lang: Language, sources: EntrySources = NO_SOURCES
) -> dict[str, list[str]]:
    """Return a meal's table with one row per food and source, entries summed, for st.dataframe."""
    rows = []
    for group in food_groups(items, sources):
        food = group[0]["food_name"]
        if len(group) > 1:
            food = i18n.t("today.grouped_food", lang, food=food, count=len(group))
        rows.append(_diary_row(food, group, sources, lang))
    return _diary_columns(rows, lang)


def food_group_label(
    group: Sequence[dict], lang: Language, sources: EntrySources = NO_SOURCES
) -> str:
    """Return a grouped food's label on one line: the name, grams, entry count and source."""
    parts = [
        # A USDA name read as Markdown by the expander's label: escaped, with no link.
        one_line(group[0]["food_name"]),
        i18n.t("my_data.grams", lang, value=_grams(_sum(group, "grams"), lang)),
        i18n.t("today.entries", lang, count=len(group)),
    ]
    source = entry_source(group[0], sources, lang)
    if source:
        # A recipe's name is the coach's own text: escaped too, with no link.
        parts.append(one_line(source))
    return " · ".join(parts)


def intake_fiber(fiber_g: float, complete: bool, lang: Language) -> str:
    """Return a total's fiber in grams, marked "or more" when some foods had no fiber value."""
    if complete:
        return f"{_grams(fiber_g, lang)} g"
    return i18n.t("today.fiber_partial", lang, value=_grams(fiber_g, lang))


def day_total_line(totals: metrics.Intake, lang: Language) -> str:
    """Return a day's totals on one line: kcal, the macros and fiber."""
    return i18n.t(
        "today.day_total",
        lang,
        kcal=i18n.number(round(totals.kcal), lang),
        protein=_grams(totals.protein_g, lang),
        carbohydrate=_grams(totals.carbohydrate_g, lang),
        fat=_grams(totals.fat_g, lang),
        fiber=intake_fiber(totals.fiber_g, totals.fiber_complete, lang),
    )


def meal_total_line(meal: str, items: Sequence[dict], lang: Language) -> str:
    """Return a meal's heading with its kcal total."""
    kcal = sum(item["kcal"] for item in items)
    return i18n.t(
        "today.meal_total",
        lang,
        meal=i18n.t(f"my_data.meal.{meal}", lang),
        kcal=i18n.number(round(kcal), lang),
    )


def diary_entry_label(item: dict, lang: Language) -> str:
    """Return one food entry on one line for the edit picker: meal, food, grams and kcal."""
    return " · ".join(
        (
            i18n.t(f"my_data.meal.{item['meal']}", lang),
            item["food_name"],
            i18n.t("my_data.grams", lang, value=_grams(item["grams"], lang)),
            f"{i18n.number(round(item['kcal']), lang)} kcal",
        )
    )


def weights_line(weights: Sequence[dict], system: units.UnitSystem, lang: Language) -> str:
    """Return a day's logged weights in the user's units, oldest first."""
    shown = ", ".join(units.format_weight(row["weight_kg"], system, lang) for row in weights)
    return i18n.t("today.weights_logged", lang, weights=shown)


def berlin_time(stamp: str) -> str:
    """Return a stored UTC time as "YYYY-MM-DD HH:MM" in Berlin time (D21)."""
    moment = datetime.fromisoformat(stamp).astimezone(ZoneInfo(config.TIME_ZONE))
    return moment.strftime("%Y-%m-%d %H:%M")


def notification_text(notification: Notification, role: str, lang: Language) -> str:
    """Return a notification's sentence: the other side's name, the scope and the week (T9.29)."""
    kind = notification.kind
    if kind == "connected" and role == "coach":
        key = "connected_coach" if notification.scopes else "connected_coach_none"
    elif kind == "connected":
        key = "connected_gymer"
    else:
        key = kind
    scopes = ", ".join(i18n.t(f"scope.{scope}", lang) for scope in notification.scopes)
    return i18n.t(
        f"notifications.{key}",
        lang,
        # A display name is checked when it is chosen; escaped all the same (the other side's).
        name=chat.escape_markdown(notification.other_name),
        scopes=scopes,
        week=notification.week or "",
        # A booking's slot (T11.39), in Berlin time.
        when=berlin_time(notification.slot_at) if notification.slot_at else "",
    )


def notification_line(notification: Notification, role: str, lang: Language) -> str:
    """Return a notification as one Markdown line: "New" when unread, the time, the sentence."""
    text = f"{berlin_time(notification.at)} · {notification_text(notification, role, lang)}"
    if notification.unread:
        # A word, not a colour only, so the unread ones read as such in any theme.
        return f":material/fiber_new: **{i18n.t('notifications.new', lang)}** · {text}"
    return text
