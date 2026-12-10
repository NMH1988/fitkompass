"""What the presentation videos' approved scripts must and must not say (T9.28, T11.49)."""

import json
import re

from scripts import make_video

SCENES = make_video.load_script()
NARRATION = [text for scene in SCENES for text in scene.narration]
SPOKEN = " ".join(NARRATION)
CARDS = {scene.id: scene.card for scene in SCENES if scene.card}
DESCRIPTION = make_video.ROOT / "docs" / "video" / "description.md"
ATTRIBUTION_URL = "https://github.com/NMH1988/fitcoach-ai-assistant/blob/main/ATTRIBUTION.md"
# Medical claims and implied endorsement (copyright rule 6; the ticket's criterion 5).
FORBIDDEN = re.compile(
    r"\b(diagnos\w*|treat\w*|prevent\w*|monitor\w*|cure\w*|endors\w*|affiliat\w*|partner\w*|"
    r"recommended by|approved by (?!the coach))",
    re.IGNORECASE,
)


def _scene(scene_id: str) -> str:
    """Return one scene's narration as one text."""
    return " ".join(next(scene for scene in SCENES if scene.id == scene_id).narration)


def test_the_video_says_its_voice_is_synthetic():
    """The opening says the narration is a synthetic voice, and the first card shows it too."""
    assert "synthetic voice" in _scene("opening")
    # The owner's own project: the video names no course (owner's choice, 2026-11-09).
    shown = " ".join(line for card in CARDS.values() for line in card)
    assert "Turing" not in SPOKEN + shown + DESCRIPTION.read_text(encoding="utf-8")
    assert any("Synthetic voice" in line for line in CARDS["opening"])


def test_the_video_says_the_answers_and_drafts_are_made_by_an_ai_model():
    """The chat's answer and the weekly review's draft are each said to be made by an AI model."""
    assert "written by an AI model" in _scene("chat")
    assert "made by an AI model" in _scene("review")


def test_the_video_says_the_coach_approves_a_draft_before_the_client_sees_it():
    """AC-41: the draft goes nowhere until the coach decides, and the client sees only approved."""
    review = _scene("review")
    assert "until the coach approves, edits or rejects it" in review
    assert "only after the coach has approved it" in review
    assert "approved by the coach" in _scene("client-side")


def test_the_video_says_not_medical_advice_exactly_once():
    """The narration says once that the app is not medical advice."""
    assert len(re.findall(r"not medical advice", SPOKEN, re.IGNORECASE)) == 1


def test_no_line_claims_a_medical_use_or_an_endorsement():
    """No narration or card line names a medical use or implies an endorsement or affiliation."""
    credits = CARDS["credits"]
    # The credits' last line is the one that says no one named is affiliated or endorses it.
    lines = [*NARRATION, *(line for card in CARDS.values() for line in card if card is not credits)]
    lines += list(credits[:-1])
    assert [line for line in lines if FORBIDDEN.search(line)] == []
    assert "No author, journal, organisation or service" in credits[-1]
    assert "is affiliated with or endorses it" in credits[-1]


def test_the_credits_name_the_voice_its_licence_and_the_sources():
    """The last scene is the credits: the voice and its licence, and ATTRIBUTION.md's full URL."""
    assert SCENES[-1].id == "credits" and not SCENES[-1].narration
    text = " ".join(CARDS["credits"])
    for words in ("Piper", "GPL-3.0-or-later", "en_US-ljspeech", "LJ Speech", "public domain"):
        assert words in text
    assert ATTRIBUTION_URL in text
    # The client scene shows foods from USDA's table (compliance run 1, Low 2).
    assert "USDA FoodData Central" in text
    assert "DejaVu Sans" in text


def test_the_draft_description_carries_the_same_credits_and_statements():
    """The upload's description repeats each credits line and the AI, approval and advice notes."""
    description = DESCRIPTION.read_text(encoding="utf-8")
    for line in CARDS["credits"][1:]:
        assert line in description
    assert "made by an AI model" in description
    assert "the coach approves, edits or rejects before the client sees it" in description
    assert "not medical advice" in description


def test_the_narration_lasts_two_to_four_minutes():
    """At about the voice's pace, the words and pauses fit the ticket's 2 to 4 minutes."""
    words = len(SPOKEN.split())
    pauses = (len(NARRATION) - len(SCENES)) * make_video.SENTENCE_PAUSE
    pauses += len(SCENES) * make_video.SCENE_PAUSE + sum(scene.seconds for scene in SCENES)
    seconds = words / make_video.WORDS_PER_MINUTE * 60 + pauses
    assert make_video.MIN_SECONDS <= seconds <= make_video.MAX_SECONDS


# The Capstone's video (T11.49): its own script, checked on its own, as T9.28's checks name
# T9.28's scenes, its repository and only an approval by the coach.
CAPSTONE = make_video.VIDEOS["capstone"]
CAPSTONE_SCENES = make_video.load_script(CAPSTONE.script, CAPSTONE.shots)
CAPSTONE_NARRATION = [text for scene in CAPSTONE_SCENES for text in scene.narration]
CAPSTONE_SPOKEN = " ".join(CAPSTONE_NARRATION)
CAPSTONE_CARDS = {scene.id: scene.card for scene in CAPSTONE_SCENES if scene.card}
CAPSTONE_DESCRIPTION = make_video.ROOT / "docs" / "video" / "description_capstone.md"
CAPSTONE_ATTRIBUTION_URL = "https://github.com/NMH1988/fitkompass/blob/main/ATTRIBUTION.md"
CAPSTONE_SCENE_IDS = [
    "opening",
    "problem",
    "messages",
    "drafts",
    "voice",
    "reply",
    "notes",
    "review",
    "consents",
    "evaluation",
    "under-the-hood",
    "closing",
    "credits",
]
# As FORBIDDEN, but an approval by the gymer or by the coach may be named, as both approve drafts.
CAPSTONE_FORBIDDEN = re.compile(
    r"\b(diagnos\w*|treat\w*|prevent\w*|monitor\w*|cure\w*|endors\w*|affiliat\w*|partner\w*|"
    r"recommended by|approved by (?!the coach|the gymer))",
    re.IGNORECASE,
)
RATE = re.compile(r"\b\d\.\d\d\b")


def _capstone_scene(scene_id: str) -> str:
    """Return one Capstone scene's narration as one text."""
    return " ".join(next(s for s in CAPSTONE_SCENES if s.id == scene_id).narration)


def _numbers(value) -> list[float]:
    """Return every number in a parsed JSON value, however deep."""
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        return [number for item in value.values() for number in _numbers(item)]
    if isinstance(value, list):
        return [number for item in value for number in _numbers(item)]
    return []


def test_the_capstone_script_has_its_scenes_in_order():
    """The approved script's scenes, from the opening to the credits, each with its own id."""
    assert [scene.id for scene in CAPSTONE_SCENES] == CAPSTONE_SCENE_IDS


def test_the_capstone_video_says_its_voice_is_synthetic_and_names_no_course():
    """The opening says the voice is synthetic; the voice note is synthetic; no course is named."""
    assert "synthetic voice" in _capstone_scene("opening")
    assert any("Synthetic voice" in line for line in CAPSTONE_CARDS["opening"])
    assert "synthetic recording" in _capstone_scene("voice")
    shown = " ".join(line for card in CAPSTONE_CARDS.values() for line in card)
    description = CAPSTONE_DESCRIPTION.read_text(encoding="utf-8")
    # The owner's own project: no course is named, as in T9.28's video (owner's choice, 2026-11-09).
    assert "Turing" not in CAPSTONE_SPOKEN + shown + description


def test_the_capstone_video_says_who_approves_each_draft():
    """The gymer approves their entries; the coach a reply, each note and the weekly review."""
    assert "made by an AI model" in _capstone_scene("reply")
    drafts = _capstone_scene("drafts")
    assert "Sam edits a card, approves the right ones and rejects the rest" in drafts
    assert "nothing is logged before that" in drafts
    reply = _capstone_scene("reply")
    assert "Alex can edit it or send it as it is" in reply
    assert "labelled as an AI draft approved by the coach" in reply
    assert "Alex decides each note" in _capstone_scene("notes")
    review = _capstone_scene("review")
    assert "until the coach approves, edits or rejects it" in review
    assert "Sam sees it only after that" in review


def test_the_capstone_video_says_each_flow_needs_a_consent_that_can_be_withdrawn():
    """The flows that read what Sam wrote or said need a consent; the review's figures a share."""
    consents = _capstone_scene("consents")
    assert "voice notes or notes each need Sam's consent for that purpose" in consents
    assert "the weekly review's figures go only while Sam shares them" in consents
    assert "switched off at any time" in consents
    # Not every AI flow: the review's figures go under the sharing scopes (compliance run 1).
    assert "Each of these AI flows" not in CAPSTONE_SPOKEN


def test_the_capstone_video_says_what_reaches_the_model_as_the_consents_do():
    """The whole message reaches the model; only the app keeps no recording, as (a) and (c) say."""
    drafts = _capstone_scene("drafts")
    assert "The model reads the whole message" in drafts
    assert "only reads" not in CAPSTONE_SPOKEN
    voice = _capstone_scene("voice")
    assert "The app never stores the recording or its transcript" in voice
    assert "OpenRouter and OpenAI handle them under their own terms" in voice
    assert "are never stored" not in CAPSTONE_SPOKEN


def test_the_capstone_video_says_not_medical_advice_exactly_once():
    """The narration says once that the app is not medical advice."""
    assert len(re.findall(r"not medical advice", CAPSTONE_SPOKEN, re.IGNORECASE)) == 1


def test_no_capstone_line_claims_a_medical_use_or_an_endorsement():
    """No narration or card line names a medical use or implies an endorsement or affiliation."""
    credits = CAPSTONE_CARDS["credits"]
    lines = [*CAPSTONE_NARRATION]
    lines += [line for card in CAPSTONE_CARDS.values() if card is not credits for line in card]
    lines += list(credits[:-1])
    assert [line for line in lines if CAPSTONE_FORBIDDEN.search(line)] == []
    assert "No author, journal, organisation or service" in credits[-1]
    # The video names tools too (Piper, LJ Speech, DejaVu Sans), not only what the app names.
    assert "named in this video or in the app" in credits[-1]
    assert "is affiliated with or endorses it" in credits[-1]


def test_the_baselines_card_shows_only_committed_rates():
    """Every rate on the evaluation card is a committed baseline's value, rounded to two places."""
    values = set()
    for path in sorted((make_video.ROOT / "data").glob("eval_baseline*.json")):
        values |= {round(n, 2) for n in _numbers(json.loads(path.read_text(encoding="utf-8")))}
    rates = [float(rate) for line in CAPSTONE_CARDS["evaluation"] for rate in RATE.findall(line)]
    assert len(rates) >= 5
    assert [rate for rate in rates if rate not in values] == []


def test_the_capstone_credits_name_the_voice_its_licence_and_this_repositorys_sources():
    """The credits: the voice and its licence, and this repository's ATTRIBUTION.md URL."""
    assert CAPSTONE_SCENES[-1].id == "credits" and not CAPSTONE_SCENES[-1].narration
    text = " ".join(CAPSTONE_CARDS["credits"])
    for words in ("Piper", "GPL-3.0-or-later", "en_US-ljspeech", "LJ Speech", "public domain"):
        assert words in text
    assert CAPSTONE_ATTRIBUTION_URL in text
    assert "fitcoach-ai-assistant" not in text
    assert "USDA FoodData Central" in text and "DejaVu Sans" in text


def test_the_capstone_description_carries_the_same_credits_and_statements():
    """The upload's description repeats each credits line and the AI, approval and advice notes."""
    description = CAPSTONE_DESCRIPTION.read_text(encoding="utf-8")
    for line in CAPSTONE_CARDS["credits"][1:]:
        assert line in description
    assert "made by an AI model" in description
    assert "waits until the coach approves, edits or rejects it" in description
    assert "synthetic recording" in description
    # As the narration: the app keeps no recording, but the providers handle it (compliance run 1).
    assert "OpenRouter and OpenAI handle them under their own terms" in description
    assert "switched off at any time" in description
    assert "not medical advice" in description


def test_the_capstone_narration_lasts_three_to_four_minutes():
    """At about the voice's pace, the words and pauses fit the owner's 3 to 4 minutes."""
    words = len(CAPSTONE_SPOKEN.split())
    pauses = (len(CAPSTONE_NARRATION) - len(CAPSTONE_SCENES)) * make_video.SENTENCE_PAUSE
    pauses += len(CAPSTONE_SCENES) * make_video.SCENE_PAUSE
    pauses += sum(scene.seconds for scene in CAPSTONE_SCENES)
    seconds = words / make_video.WORDS_PER_MINUTE * 60 + pauses
    assert CAPSTONE.min_seconds <= seconds <= CAPSTONE.max_seconds
