"""Store tests for the coach's own video link and its click count (T11.11, AC-52).

A coach's recipe holds an optional video link, an https video page on one of config's hosts only
(`config.VIDEO_LINK_PAGES`), checked by the store (`values.video_link()`) and kept per version.
`video_clicks.open_video()` returns the newest version's link and adds a row that holds only the
recipe when the redirect counts the request; `click_counts()` gives the coach their recipes'
counts. The rows go with the recipe and with the coach's data, and the coach's export holds a
count per recipe, never a click's time or user.
"""

import json

import pytest

from src import config
from src.i18n import recipes as i18n_recipes
from src.store import my_data, recipes, users, values, video_clicks
from src.store.access import NotFound
from tests.store_world import no_threads

COACH = "coach-v"
OTHER_COACH = "coach-w"
CLIENT = "gym-v1"
OATS = recipes.Ingredient(1001, "Oats, rolled", 80.0, 304.8, 10.6, 54.1, 5.2, 8.0)
# A made-up 11-character video ID, in YouTube's form.
VIDEO_ID = "abcDEF12345"
LINK = f"https://www.youtube.com/watch?v={VIDEO_ID}"


@pytest.fixture
def world(store_conn):
    """Create a coach with one client and another coach."""
    users.create_user(store_conn, COACH, "coach", "Coach V")
    users.create_user(store_conn, OTHER_COACH, "coach", "Coach W")
    users.create_user(store_conn, CLIENT, "gymer", "Client V")
    users.start_relationship(store_conn, COACH, CLIENT)


def _save(conn, recipe_id=None, *, video_url=LINK, coach=COACH):
    """Save a recipe (or a new version of one) with a video link; return its ID."""
    return recipes.save_recipe(
        conn,
        coach,
        recipe_id,
        name="Overnight oats",
        steps="Mix and soak overnight.",
        ingredients=(OATS,),
        video_url=video_url,
    )


def _count(conn, table):
    """Return how many rows a table holds (test-only SQL with the test's own table names)."""
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# --- The link check ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "link",
    [
        f"https://youtube.com/watch?v={VIDEO_ID}",
        f"https://www.youtube.com/watch?v={VIDEO_ID}&t=30s",
        f"https://www.youtube.com/watch?feature=shared&v={VIDEO_ID}",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/shorts/{VIDEO_ID}/",  # a trailing slash
        f"https://www.youtube.com/live/{VIDEO_ID}?si=share",  # a past live stream or premiere
        f"https://m.youtube.com/watch?v={VIDEO_ID}",  # the mobile site
        f"https://m.youtube.com/shorts/{VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}?t=5",
        f"https://youtu.be/{VIDEO_ID}/",
        "https://vimeo.com/123456",
        "https://vimeo.com/123456#t=10",
        "https://vimeo.com/123456/0abc9def",  # an unlisted video's hash
        "https://vimeo.com/123456/",
        "https://vimeo.com/123456/0abc9def/?share=copy",
    ],
)
def test_an_https_video_page_on_an_allowed_host_is_kept(link):
    """A video page on one of config's allowed hosts, https, passes as it was given."""
    assert values.video_link(link) == link


@pytest.mark.parametrize(
    "link",
    [
        f"http://www.youtube.com/watch?v={VIDEO_ID}",  # not https
        f"HTTPS://www.youtube.com/watch?v={VIDEO_ID}",  # the scheme as typed, not lowercased
        f"https://music.youtube.com/watch?v={VIDEO_ID}",  # another subdomain
        "https://www.vimeo.com/1",  # not on the list
        "https://player.vimeo.com/video/1",
        # On an allowed host, but not a video page: the button would not open the video it names.
        "https://www.youtube.com/redirect?q=https://example.org",
        "https://www.youtube.com/",
        "https://www.youtube.com/@somechannel",
        "https://www.youtube.com/results?search_query=oats",
        "https://www.youtube.com/watch?v=abc",  # an ID that is not 11 characters
        f"https://www.youtube.com/watch?v={VIDEO_ID}x",
        f"https://www.youtube.com/watch?av={VIDEO_ID}",  # not the `v` parameter
        f"https://www.youtube.com/watch/{VIDEO_ID}",
        "https://youtu.be/",
        f"https://youtu.be/{VIDEO_ID}/more",
        f"https://youtu.be/{VIDEO_ID}//",  # one trailing slash only
        f"https://www.youtube.com/watch/?v={VIDEO_ID}",
        "https://www.youtube.com/live/",
        f"https://www.youtube.com/live/{VIDEO_ID}x",
        "https://m.youtube.com/@somechannel",
        "https://vimeo.com/",
        "https://vimeo.com/channels/staff",
        "https://youtube.com.example.org/watch",  # the allowed name as a prefix
        "https://example.org/youtube.com",
        "https://youtube.com@example.org/",  # a user name: the host is example.org
        "https://user:pass@youtube.com/",
        "https://youtube.com:8443/",  # a port
        "https://YouTube.com/",  # the host as typed, not lowercased
        "https://youtube.com\\@example.org/",  # a backslash a browser reads as a slash
        "https://youtube.com/watch?v=a b",  # a space
        "https://youtube.com/\r\nSet-Cookie: x=1",  # a header split
        "https://youtube.com/\tx",
        "https://youtube.com/ü",  # not ASCII
        "https://[youtube.com/",  # urlsplit refuses it
        "javascript:alert(1)",
        "//youtube.com/watch",
        "/realtime/r/1",
        "",
        "https://youtube.com/" + "a" * config.VIDEO_LINK_MAX_CHARS,  # too long
        None,
        42,
        b"https://youtube.com/",
    ],
)
def test_a_link_not_an_https_video_page_on_an_allowed_host_is_refused(link):
    """Every other link is refused by field name, never quoting the link."""
    with pytest.raises(values.StoreValueError) as caught:
        values.video_link(link)
    assert caught.value.field == "video_url"
    assert "example" not in str(caught.value)


# --- Saving a link ------------------------------------------------------------------------------


def test_a_saved_link_lists_with_the_recipe_and_an_edit_without_it_removes_it(store_conn, world):
    """The link is part of the newest version; a version without it shows none."""
    recipe_id = _save(store_conn)
    assert recipes.list_recipes(store_conn, CLIENT)[0]["video_url"] == LINK
    _save(store_conn, recipe_id, video_url=None)
    assert recipes.list_recipes(store_conn, COACH)[0]["video_url"] is None
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) is None


def test_the_video_pages_cover_exactly_the_allowed_hosts():
    """Every allowed host has its video pages in config, and no other host has any."""
    assert set(config.VIDEO_LINK_PAGES) == set(config.VIDEO_LINK_HOSTS)


def test_the_texts_name_every_youtube_host_s_pages():
    """The field's help and error name each YouTube host, in English and German."""
    for host, site in config.VIDEO_LINK_HOSTS.items():
        if site == "YouTube":
            name = host.removeprefix("www.")
            assert name in i18n_recipes._PAGES and name in i18n_recipes._PAGES_DE, host


def test_a_recipe_with_a_bad_link_writes_nothing(store_conn, world):
    """A refused link fails the whole save: no recipe, no version."""
    with pytest.raises(values.StoreValueError):
        _save(store_conn, video_url="https://example.org/video")
    assert _count(store_conn, "recipes") == _count(store_conn, "recipe_versions") == 0


# --- Opening and counting -----------------------------------------------------------------------


def test_a_counted_open_adds_a_row_with_the_recipe_only(store_conn, world):
    """Each counted open is one row holding the recipe and nothing about who or when."""
    recipe_id = _save(store_conn)
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) == LINK
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) == LINK
    columns = [row["name"] for row in store_conn.execute("PRAGMA table_info(recipe_video_clicks)")]
    assert columns == ["id", "recipe_id"]
    assert video_clicks.click_counts(store_conn, COACH) == {recipe_id: 2}


def test_an_uncounted_open_returns_the_link_and_adds_nothing(store_conn, world):
    """A request the redirect does not count still gets the stored link."""
    recipe_id = _save(store_conn)
    assert video_clicks.open_video(store_conn, recipe_id, counted=False) == LINK
    assert video_clicks.click_counts(store_conn, COACH) == {recipe_id: 0}


def test_the_newest_version_s_link_is_opened(store_conn, world):
    """An edit that changes the link sends the next click to the new one; the count stays."""
    recipe_id = _save(store_conn)
    video_clicks.open_video(store_conn, recipe_id, counted=True)
    _save(store_conn, recipe_id, video_url="https://vimeo.com/42")
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) == "https://vimeo.com/42"
    assert video_clicks.click_counts(store_conn, COACH) == {recipe_id: 2}


@pytest.mark.parametrize("recipe_id", [999, 0, -1, "1", 1.0, True, None, 2**63])
def test_an_unknown_recipe_opens_nothing_and_counts_nothing(store_conn, world, recipe_id):
    """A recipe that does not exist, or an ID that is not one, gives None and writes no row."""
    _save(store_conn)
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) is None
    assert _count(store_conn, "recipe_video_clicks") == 0


def test_a_stored_link_that_no_longer_passes_the_check_opens_nothing(
    store_conn, world, monkeypatch
):
    """A host taken off config's list sends no one to a link stored before."""
    recipe_id = _save(store_conn)
    monkeypatch.setattr(config, "VIDEO_LINK_HOSTS", {"vimeo.com": "Vimeo"})
    assert video_clicks.open_video(store_conn, recipe_id, counted=True) is None
    assert _count(store_conn, "recipe_video_clicks") == 0


def test_the_counts_are_the_coach_s_own_recipes_only(store_conn, world):
    """Each coach sees their own recipes' counts; a gymer or a stranger gets NotFound."""
    mine = _save(store_conn)
    theirs = _save(store_conn, coach=OTHER_COACH)
    video_clicks.open_video(store_conn, theirs, counted=True)
    assert video_clicks.click_counts(store_conn, COACH) == {mine: 0}
    assert video_clicks.click_counts(store_conn, OTHER_COACH) == {theirs: 1}
    for actor in (CLIENT, "nobody", "", None):
        with pytest.raises(NotFound):
            video_clicks.click_counts(store_conn, actor)


def test_opening_and_counting_leave_no_audit_row(store_conn, world):
    """The count holds no single person's data, so neither the click nor the read is audited."""
    recipe_id = _save(store_conn)
    video_clicks.open_video(store_conn, recipe_id, counted=True)
    video_clicks.click_counts(store_conn, COACH)
    assert _count(store_conn, "audit_log") == 0


def test_a_click_row_is_never_changed_in_place(store_conn, world):
    """The table's trigger refuses an update, as every other record table's does."""
    recipe_id = _save(store_conn)
    video_clicks.open_video(store_conn, recipe_id, counted=True)
    with pytest.raises(Exception, match="never changed"):
        store_conn.execute("UPDATE recipe_video_clicks SET recipe_id = recipe_id")


# --- Delete and export --------------------------------------------------------------------------


def test_deleting_a_recipe_deletes_its_clicks(store_conn, world):
    """The clicks go with their recipe; another recipe's stay."""
    gone, kept = _save(store_conn), _save(store_conn)
    for recipe_id in (gone, kept):
        video_clicks.open_video(store_conn, recipe_id, counted=True)
    recipes.delete_recipe(store_conn, COACH, gone)
    assert video_clicks.click_counts(store_conn, COACH) == {kept: 1}


def test_the_coach_s_delete_removes_their_recipes_clicks(store_conn, world):
    """A coach's delete takes their recipes' clicks; another coach's stay."""
    mine, theirs = _save(store_conn), _save(store_conn, coach=OTHER_COACH)
    for recipe_id in (mine, theirs):
        video_clicks.open_video(store_conn, recipe_id, counted=True)
    my_data.delete_user_data(store_conn, COACH, no_threads)
    assert _count(store_conn, "recipe_video_clicks") == 1
    assert video_clicks.click_counts(store_conn, OTHER_COACH) == {theirs: 1}


def test_the_coach_s_export_holds_a_count_per_recipe_and_no_click_time(store_conn, world):
    """The export lists each recipe's count and the version's link; nothing about a click's time."""
    recipe_id = _save(store_conn)
    for _ in range(3):
        video_clicks.open_video(store_conn, recipe_id, counted=True)
    exported = json.loads(my_data.export_user_data(store_conn, COACH))
    assert exported["recipe_video_clicks"] == [{"recipe_id": recipe_id, "clicks": 3}]
    assert exported["recipe_versions"][0]["video_url"] == LINK


def test_the_gymer_s_export_holds_no_clicks(store_conn, world):
    """A click holds no user, so the client's export has none, even after clicking."""
    recipe_id = _save(store_conn)
    video_clicks.open_video(store_conn, recipe_id, counted=True)
    exported = json.loads(my_data.export_user_data(store_conn, CLIENT))
    assert exported["recipe_video_clicks"] == []
