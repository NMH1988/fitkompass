"""The energy and macro calculations, the USDA foods table and the FoodData Central API."""

# Written with every target the app computes (set_by = "system"), so a later change to
# calculate_macro_targets can tell old targets apart; bump it when that calculation changes.
TARGET_CALC_VERSION = "macro-targets-1"

# calculate_tdee (docs/ARCHITECTURE.md section 6). Values approved by the owner (O3);
# the numbers in brackets are source IDs in docs/SOURCES.md.
# Mifflin-St Jeor resting energy in kcal/day: 10 x kg + 6.25 x cm - 5 x years, plus 5 for men or
# minus 161 for women [22].
MSJ_KCAL_PER_KG = 10.0
MSJ_KCAL_PER_CM = 6.25
MSJ_KCAL_PER_YEAR = 5.0
MSJ_SEX_CONSTANT_KCAL: dict[str, float] = {"male": 5.0, "female": -161.0}
# Physical activity level that multiplies the resting energy, by how often the user exercises:
# under once a week, 1-3, 4-5, 6-7, and more than 7 times a week with extra heavy workouts [23].
# Keys are src.profile.ActivityLevel.
ACTIVITY_FACTORS: dict[str, float] = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "very_active": 1.725,
    "extra_active": 1.9,
}

# calculate_macro_targets; no target is below CALORIE_FLOOR_KCAL (src/config/limits.py).
# Lose fat: a weekly weight loss of 0.5-1.0% of body weight [1], [12]; the target uses the lower,
# slower end, as slower loss better keeps lean mass [9].
FAT_LOSS_PCT_PER_WEEK_RANGE = (0.5, 1.0)
FAT_LOSS_PCT_PER_WEEK = 0.5
# Energy in a pound of pure body fat: approximately 3500 kcal [12]. [12] adds that a deficit gives
# the matching loss only in theory, if all the weight lost is fat, so it is a rough estimate.
KCAL_PER_LB_BODY_FAT = 3500
# Build muscle: about 10-20% above maintenance [11]; the target uses 10%, the lower end, which [11]
# advises advanced lifters to aim for, to limit fat gain.
MUSCLE_GAIN_SURPLUS_PCT_RANGE = (10.0, 20.0)
MUSCLE_GAIN_SURPLUS_PCT = 10.0
# Protein in g per kg of body weight per day: 1.6-2.2 [1], [11]. The top for fat loss, as [1] finds
# that 1.6-2.2 g/kg, or more in lean, resistance-trained people, can best keep lean mass in a
# lasting energy deficit; the middle for the other goals.
PROTEIN_G_PER_KG_RANGE = (1.6, 2.2)
PROTEIN_G_PER_KG: dict[str, float] = {"lose_fat": 2.2, "build_muscle": 1.9, "maintain": 1.9}
# Fat as a share of the kcal target: inside both 20-35% [11] and 15-30% for contest dieting [12],
# i.e. their overlap below.
FAT_PCT_OF_KCAL_RANGE = (20.0, 30.0)
FAT_PCT_OF_KCAL = 25.0
# Carbohydrate gets the kcal left after protein and fat [11]. Energy per gram uses the general
# Atwater factors, the same ones USDA uses for its general-factor energy (docs/ARCHITECTURE.md
# section 6): 4 kcal per g of protein and carbohydrate, 9 per g of fat.
KCAL_PER_G_PROTEIN = 4
KCAL_PER_G_CARBOHYDRATE = 4
KCAL_PER_G_FAT = 9
# The TDEE calculate_macro_targets accepts, in kcal/day. Covers every profile within the ranges
# above (about 467 to 8270 kcal/day; tests/test_energy.py checks it), with room either side.
MACRO_TDEE_KCAL_RANGE = (400, 9000)

# USDA FoodData Central (docs/SOURCES.md #21; docs/ARCHITECTURE.md section 6), read from
# USDA_FOODS_PATH: USDA's own data types, keyed by their `data_type` in USDA's food.csv, most
# preferred first. A name in two of them is kept from the first (Foundation's values are the newest
# analyses; FNDDS is built from the other two), and of two names that match a query equally well,
# the first one's comes first (T11.20). Branded and Experimental foods are never read (copyright
# policy rule 10).
USDA_DATA_TYPES: dict[str, str] = {
    "foundation_food": "Foundation Foods",
    "sr_legacy_food": "SR Legacy",
    "survey_fndds_food": "Survey (FNDDS)",
}
# The largest CSV member scripts/prepare_usda.py reads from each data type's zip, unpacked; anything
# bigger is refused (a guard against a zip bomb). The largest member read, measured on 2026-11-28:
# Foundation 2026-04-30 food_nutrient.csv 10.1 MB, SR Legacy 2018-04 food_nutrient.csv 36.4 MB,
# FNDDS 2024-10-31 food_nutrient.csv 19.0 MB (USDA's download page gives FNDDS as 1.6 GB
# unpacked, but the zip held 25 MB in all); each limit leaves room for a few times that.
USDA_MAX_MEMBER_BYTES: dict[str, int] = {
    "foundation_food": 100_000_000,
    "sr_legacy_food": 200_000_000,
    "survey_fndds_food": 100_000_000,
}
# Foods for babies, toddlers and people with diabetes are left out of the table, as the app serves
# adults who train (an age limit, PROFILE_AGE_RANGE) and gives no advice for a condition: a name
# that starts with one of these, in any case.
USDA_OUT_OF_SCOPE_STARTS = (
    "Babyfood",
    "Baby food",
    "Baby Toddler",
    "Infant formula",
    "Toddler formula",
    "Toddler meal",
    "Nutritional supplement for people with diabetes",
)
# Foods named with a brand are left out of SR Legacy and FNDDS, like the Branded data type, so the
# app shows no brand names and suggests no tie with a company (T11.20). Foundation Foods names no
# brands. A name is left out when it is in one of SR Legacy's restaurant categories, when it has an
# all-capitals word of two or more letters (SR Legacy writes brands so: "Candies, NESTLE, ...")
# other than the generic ones below, when FNDDS puts a capitalised name in brackets ("Cheeseburger
# (McDonalds)"), or when it names one of the brands below, which both data types also write in
# mixed case. The list was made by reading every capitalised word of both releases on 2026-11-28.
USDA_BRAND_FILTERED_TYPES = ("sr_legacy_food", "survey_fndds_food")
USDA_BRAND_CATEGORIES = frozenset({"Fast Foods", "Restaurant Foods"})
# Capitals that are not a brand: USDA's programmes and grades, barbecue, and "not (further)
# specified".
USDA_GENERIC_CAPITALS = frozenset({"USDA", "US", "USA", "BBQ", "NFS", "NS"})
# USDA's portion names are lower case but for these words; a portion whose name has any other
# capitalised word ("cookie, Little Debbie", "jar Gerber Second Food", "large McDonald's shake") is
# left out, as a brand's product, like a food named with a brand. Words that are not brands but
# are written with a capital: units, FNDDS's notes ("Quantity not specified", "Guideline amount"),
# places and dishes, each found in a kept portion's name on 2026-11-30 (a word only a product's
# name uses, as "Toaster" in "Toaster Strudel", is not here). A portion named by a word missing
# here is only left out, never shown.
USDA_PORTION_GENERIC_CAPITALS = frozenset(
    {
        "Arrowroot",
        "Bag",
        "Banana",
        "Belgian",
        "Edible",
        "English",
        "FO",
        "French",
        "From",
        "Gherkin",
        "Guideline",
        "Hawaiian",
        "Italian",
        "Jigger",
        "Kaiser",
        "NFS",
        "NLEA",
        "NS",
        "Naan",
        "Napoleon",
        "Norwegian",
        "Onion",
        "Peeled",
        "Potato",
        "Quantity",
        "Roll",
        "S'mores",
        "Serving",
        "Skin",
        "Spanish",
        "TBSP",
        "Tbsp",
        "Texas",
        "Toast",
        "Topping",
        "Vienna",
        "Yield",
    }
)
USDA_BRAND_NAMES = (
    "Alimentum",
    "Andrea's",
    "Archway",
    "Azumaya",
    "Bagel Bite",
    "Bagel Thin",
    "Bimbo",
    "Brownberry",
    "Clif",
    "Creamsicle",
    "Crispy Crowns",
    "Crunchmaster",
    "Cytosport",
    "Easy Mac",
    "Enfagrow",
    "Enfamil",
    "Fig Newton",
    "Frescavena",
    "Gamesa",
    "Gentlease",
    "George Weston",
    "Gerber",
    "Glutino",
    "Goldfish",
    "Goya",
    "Hamburger Helper",
    "Heinz",
    "Hormel",
    "Incaparina",
    "Interstate Brands",
    "Isomil",
    "Kraft",
    "Krusteaz",
    "La Moderna",
    "La Ricura",
    "Lean Pockets",
    "Little Debbie",
    "Martha White",
    "Mary's Gone Crackers",
    "Mckee",
    "Mission Foods",
    "Monster",
    "Muscle Milk",
    "Nabisco",
    "Nasoya",
    "Natreon",
    "Nesquik",
    "Nido",
    "Nutella",
    "Nutramigen",
    "Oreo",
    "Oscar Mayer",
    "PediaSure",
    "Pepperidge Farm",
    "Pillsbury",
    "Pocky",
    "Post",
    "Powerade",
    "Pregestimil",
    "Propel",
    "Ready Crust",
    "Reddi Wip",
    "Ritz",
    "Rudi's",
    "Sage Valley",
    "Schar",
    "Shake N Bake",
    "Similac",
    "Snackwell's",
    "Spam",
    "Stove Top",
    "Thomas",
    "Toaster Strudel",
    "Udi's",
    "Van's",
    "Vienna finger",
    "Vitasoy",
    "Weight Watcher",
    "Wonder",
)
# The credit for the table, used in its "#" lines, in ATTRIBUTION.md and in the summary PDF: the
# citation USDA suggests on its home page (https://fdc.nal.usda.gov/, read 2026-11-28), cited on
# the day the zips were downloaded, then each data type with its release ({releases}, written by
# USDA_RELEASE_CREDIT and joined with "; ").
USDA_CITATION = (
    "U.S. Department of Agriculture, Agricultural Research Service, Beltsville Human Nutrition "
    "Research Center. FoodData Central. [Internet]. [cited 2026-11-28]. Available from "
    "https://fdc.nal.usda.gov/. Data types: {releases}"
)
# One data type and its release (a date, or a year and month for SR Legacy's April 2018).
USDA_RELEASE_CREDIT = "{label}, release {release}"
USDA_LICENSE = "CC0 1.0 Universal (public domain)"
USDA_LICENSE_URL = "https://creativecommons.org/publicdomain/zero/1.0/"
USDA_CHANGES = (
    "Foundation Foods, SR Legacy and Survey (FNDDS) foods; values per 100 g: energy (kcal; "
    "Atwater specific factors where reported, else general factors, else the reported energy), "
    "protein, carbohydrate (by difference), total fat and total dietary fiber. Foods named with "
    "a brand or from SR Legacy's fast food and restaurant categories, foods for babies, toddlers "
    "or people with diabetes, and foods without energy or a macronutrient, are left out; a name "
    "repeated within a data type is kept once "
    "(latest publication), and a name in two data types from the first of Foundation Foods, "
    "SR Legacy and Survey (FNDDS); negative values are set to 0; an empty fiber value means not "
    "reported."
)
# The changes made to USDA's portion weights (data/usda_portions.csv, T11.20), in its "#" lines and
# in ATTRIBUTION.md.
USDA_PORTIONS_CHANGES = (
    "The food portions of the three data types for the foods in data/usda_foods.csv: a portion's "
    "name (Foundation Foods' unit and modifier, SR Legacy's modifier, FNDDS's portion description "
    "without its leading number) and its grams for one portion (USDA's gram weight divided by "
    "its amount). Portions of 0 g or more than 2000 g, and portions named with a brand, are left "
    "out."
)
# The line under a food lookup's values, in the app and the summary PDF. {source} names FoodData
# Central and the data types of the values shown (USDA_SOURCE, USDA_SOURCE_TYPES), so each value
# is credited to the data type it came from (T11.20).
USDA_SOURCE_LINE = "Source: {source} (CC0). Values per 100 g, scaled."
# The source of values from the table: FoodData Central, then its data types; FoodData Central
# alone where a stored food is no longer in the table, so its data type is not known.
USDA_SOURCE = "USDA FoodData Central"
USDA_SOURCE_TYPES = "USDA FoodData Central: {data_types}"
# The line under a meal plan check (T4.5), in the app and the summary PDF.
MEAL_PLAN_SOURCE_LINE = USDA_SOURCE_LINE + " Targets: the daily targets from your details."

# lookup_food_nutrition: argument limits and fuzzy name matching (rapidfuzz scores, 0-100).
# A one-letter name matches by chance ("a" scores 100 on "Eggs, Grade A, ..."), so the name, and
# its longest word once punctuation is dropped, must have at least this many characters.
FOOD_MIN_NAME_CHARS = 2
# How a food picker filters the table's names as the user types (Streamlit's selectbox): by
# substring. Its default, "fuzzy", scores and sorts every name in the browser on each key, which
# made typing slow with the ~11,600 names of the table since T11.20.
FOOD_PICKER_FILTER_MODE = "contains"
# Long enough for every name in the table (the longest is 184 characters since T11.20), so the model
# can look up an alternative by its exact name, as the tool's description asks.
FOOD_MAX_NAME_CHARS = 200
# Grams per lookup; below 0.1 g every value rounds to zero.
FOOD_MIN_GRAMS = 0.1
FOOD_MAX_GRAMS = 2000
# The grams bound the structured output schemas of the dishes and the suggested foods give the
# provider (T11.70): an outer bound no real portion reaches, so the provider stops nonsense while
# the code's checks against the limits above still drop a single dish or food and keep the rest of
# the reply (a value outside it fails the whole reply). Only numbers the model proposes itself get
# one: the drafts copy a person's amounts, which a bound would rewrite (T11.87).
SCHEMA_GRAMS_RANGE = (0.0, 10000.0)
# A food scoring at least this is taken as the match if it also passes the word check below;
# tried on the real table in T4.3.
FOOD_MATCH_MIN_SCORE = 80
# A name that scores enough is a match only if it also shares a word with the query that names the
# food: one shared cooking word gave "boiled eggs" a frozen boiled kale, as the score counts every
# shared word alike (T11.22). These words say how a food is prepared, its state or a part, never
# which food, so a query word among them is not counted ("meat" alone matched a chicken wing).
FOOD_PREPARATION_WORDS = frozenset(
    {
        "boiled",
        "cooked",
        "raw",
        "fried",
        "grilled",
        "baked",
        "roasted",
        "steamed",
        "frozen",
        "drained",
        "fresh",
        "dried",
        "meat",
        "skin",
    }
)
# USDA names give the food before these words and an ingredient, a note or a use after them
# ("Anchovies, canned in olive oil, with salt"; "Salad dressing, NFS, for sandwiches", which
# "sandwiches" matched on the larger table), so only the words before the first of them name the
# food.
FOOD_QUALIFIER_WORDS = frozenset({"with", "in", "without", "and", "for"})
# A food named by count with no portion word ("two boiled eggs", T11.20): the portion taken is, in
# turn, one piece of the food (a portion named by a word of the food's name, "1 banana", or by one
# of these words), a medium one (PORTION_MEDIUM_WORDS), the food's only size (PORTION_SIZE_WORDS)
# and FNDDS's usual amount eaten (PORTION_USUAL_AMOUNT); none of them, no grams. A count means
# pieces, so a piece comes first: FNDDS gives an avocado's usual amount as 30 g and the fruit as
# 150 g. FNDDS's usual amount then comes before its sizes (PORTION_USUAL_FIRST_TYPES).
# A portion word the message names ("slice") prefers its medium one too: FNDDS's bread has
# "medium or regular slice" (28 g) beside "slice, crust not eaten" (13 g). Normalised, as names are.
PORTION_PIECE_WORDS = frozenset({"piece", "fruit", "unit", "whole"})
PORTION_MEDIUM_WORDS = frozenset({"medium", "regular"})
PORTION_SIZE_WORDS = ("extra small", "small", "large", "extra large", "jumbo")
PORTION_USUAL_AMOUNT = "quantity not specified"
# The data types whose usual amount comes right after a piece, before the sizes: FNDDS's "medium"
# is often a container (a smoothie's 864 g, an ice cream cup's 320 g, a can's 425 g) where its
# usual amount is 324 g, 175 g and 165 g. SR Legacy's sizes are pieces
# ("medium" banana, 118 g) and keep the order above.
PORTION_USUAL_FIRST_TYPES = frozenset({"survey_fndds_food"})
# One spelling for each measure USDA writes two ways (SR Legacy "tbsp", FNDDS "tablespoon"), applied
# to both the message's word and the portions' names. Normalised, as names are ("ounces" is
# "ounce").
PORTION_SPELLINGS: dict[str, str] = {
    "tablespoon": "tbsp",
    "tbs": "tbsp",
    "teaspoon": "tsp",
    "ounce": "oz",
    "fluid": "fl",
}
# Foods scoring at least this are offered as alternatives or "did you mean" suggestions.
FOOD_SUGGESTION_MIN_SCORE = 60
FOOD_MAX_ALTERNATIVES = 3
# Decimal places of the scaled values (grams of nutrients); kcal are rounded to whole numbers.
FOOD_DECIMALS = 1

# The USDA FoodData Central API (T9.9; docs/SOURCES.md #21; copyright policy rule 10): the chat's
# food tool asks it only when the USDA table has no close match, and only when the
# owner's api.data.gov key is set. One search per lookup, with only the food name and the fixed
# fields below in the request body; the key goes in a header, never in the URL; redirects are
# refused, so the key never reaches another host.
FOOD_API_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
# The data types USDA makes itself, which its pages say are public domain (CC0 1.0). Branded and
# Experimental foods are left out: USDA's pages do not confirm CC0 for them (copyright policy rule
# 2; checked 2026-11-06).
FOOD_API_DATA_TYPES = ("Foundation", "SR Legacy", "Survey (FNDDS)")
# Foods asked for per search; enough for the fuzzy match to find the plain food among variants.
FOOD_API_PAGE_SIZE = 25
# Each attempt's timeout; a timeout, a connection error or a 5xx answer is tried once more.
FOOD_API_TIMEOUT_SECONDS = 5
FOOD_API_MAX_ATTEMPTS = 2
FOOD_API_RETRY_PAUSE_SECONDS = 0.5
# A 25-food answer is far below this; anything bigger is not a search result.
FOOD_API_MAX_BYTES = 5_000_000
# API searches in one chat turn; the rest use the local table only. Bounds the time a turn waits and
# the key's hourly quota (1,000 requests an hour on api.data.gov).
FOOD_API_MAX_CALLS_PER_TURN = 6
# A food name sent to the API: plain English words (ASCII letters, digits, spaces and , ' % ( ) / -,
# a "." only between digits), at most this many words and digits in all ("85% lean ground beef"
# and "1.5% milk" pass; a phone or card number, spaced or not, does not).
FOOD_API_MAX_WORDS = 10
FOOD_API_MAX_DIGITS = 4
# The longest name sent to the API, shorter than the lookup's own limit: a name sent to USDA stays
# short.
FOOD_API_MAX_QUERY_CHARS = 100
# Longer USDA names from the API are left out (the longest name in the table is 184 characters).
FOOD_API_MAX_DESCRIPTION_CHARS = 200
# Per-100 g values above these are not a food's and are left out.
FOOD_API_MAX_KCAL = 1000
FOOD_API_MAX_GRAMS_PER_100G = 100.5
# What a food found through the API names as its source, in the tool result the model reads.
FOOD_API_SOURCE = "USDA FoodData Central API, {data_type} (CC0 1.0), https://fdc.nal.usda.gov/"
# What a "not found" names as its source once both the table and the API were searched.
FOOD_API_NO_MATCH_SOURCE = (
    "USDA FoodData Central table and the FoodData Central API (CC0 1.0), https://fdc.nal.usda.gov/"
)
# The line under a food lookup's values when they came from the API, in the app and the summary PDF.
FOOD_API_SOURCE_LINE = (
    "Source: USDA FoodData Central API, {data_type} (CC0). Values per 100 g, scaled."
)
# The credit for the API's data, as USDA's API guide suggests it (read 2026-11-06), in
# ATTRIBUTION.md and the summary PDF.
FOOD_API_CITATION = (
    "U.S. Department of Agriculture, Agricultural Research Service. FoodData Central, 2019. "
    "fdc.nal.usda.gov."
)
FOOD_API_CHANGES = (
    "Foundation, SR Legacy and Survey (FNDDS) foods, searched by name at the time of a lookup and "
    "not stored; values per 100 g: energy (kcal; Atwater specific factors where reported, else "
    "general factors, else the reported energy), protein, carbohydrate (by difference), total fat "
    "and total dietary fiber, scaled to the amount asked for; negative values are set to 0."
)
