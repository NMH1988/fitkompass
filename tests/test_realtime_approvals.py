"""Tests for the approved reply draft marks the chat socket reads (T11.6b, D30)."""

import threading

import pytest

from src import config
from src.realtime import approvals

COACH = "coach-1"
TEXT = "CANARY-approved reply"
# The version of the prompt that drafted the text (T11.63).
VERSION = "0123456789ab"


def test_a_mark_matches_its_user_thread_and_exact_text_once():
    """take() gives the prompt's version for the exact text, once; the mark is then gone."""
    approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    assert approvals.pending(COACH, 7, now=101.0)
    assert approvals.take(COACH, 7, TEXT, now=101.0) == VERSION
    assert approvals.take(COACH, 7, TEXT, now=101.0) is None
    assert not approvals.pending(COACH, 7, now=101.0)


@pytest.mark.parametrize(
    ("user", "thread", "text"),
    [
        ("coach-2", 7, TEXT),
        (COACH, 8, TEXT),
        (COACH, 7, TEXT + "."),
        (COACH, 7, TEXT.upper()),
        (COACH, 7, None),
        (None, 7, TEXT),
        (COACH, "7", TEXT),
        (COACH, True, TEXT),
    ],
)
def test_anything_else_does_not_match_and_leaves_the_mark(user, thread, text):
    """Another user, thread or text (or a malformed one) is no match; the mark stays."""
    approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    assert approvals.take(user, thread, text, now=101.0) is None
    assert approvals.pending(COACH, 7, now=101.0)


def test_a_mark_expires():
    """At its expiry the mark is gone and the text no longer matches."""
    approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    later = 100.0 + config.REPLY_APPROVAL_TTL_SECONDS
    assert approvals.take(COACH, 7, TEXT, now=later) is None
    assert not approvals.pending(COACH, 7, now=later)


def test_a_new_approval_replaces_the_earlier_one_in_its_thread():
    """Only the latest approved text of a thread counts."""
    approvals.record(COACH, 7, "first", VERSION, now=100.0)
    approvals.record(COACH, 7, "second", VERSION, now=100.0)
    assert approvals.take(COACH, 7, "first", now=101.0) is None
    assert approvals.take(COACH, 7, "second", now=101.0) == VERSION


def test_drop_removes_only_its_thread_s_mark():
    """A discarded draft or a thread left drops that mark; another thread's stays."""
    approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    approvals.record(COACH, 8, TEXT, VERSION, now=100.0)
    approvals.drop(COACH, 7)
    assert not approvals.pending(COACH, 7, now=101.0)
    assert approvals.pending(COACH, 8, now=101.0)


def test_record_returns_the_expiry_and_seconds_left_keeps_a_margin():
    """The page learns when the mark expires; the component is told less, never more."""
    expires_at = approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    assert expires_at == 100.0 + config.REPLY_APPROVAL_TTL_SECONDS
    left = approvals.seconds_left(expires_at, now=100.0)
    assert left == config.REPLY_APPROVAL_TTL_SECONDS - config.REPLY_SEND_MARGIN_SECONDS
    assert approvals.seconds_left(expires_at, now=expires_at - 1) == 0.0
    for bad in (None, "1", True):
        assert approvals.seconds_left(bad, now=100.0) == 0.0
    assert approvals.record(None, 7, TEXT, VERSION) is None


def test_a_mark_holds_the_text_s_hash_never_the_text():
    """Nothing about a draft is kept but its hash: the text is in no mark."""
    approvals.record(COACH, 7, TEXT, VERSION)
    kept = repr(approvals._marks)
    assert "CANARY" not in kept


def test_two_sends_at_once_take_one_mark_once():
    """Under the lock, two sockets sending the approved text at once flag one message only."""
    approvals.record(COACH, 7, TEXT, VERSION, now=100.0)
    results: list[str | None] = []
    start = threading.Barrier(8)

    def send() -> None:
        """Take the mark as one socket's send does."""
        start.wait()
        results.append(approvals.take(COACH, 7, TEXT, now=101.0))

    threads = [threading.Thread(target=send) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(VERSION) == 1


@pytest.mark.parametrize("version", [None, "", "unknown", "0123456789AB", "0123456789a", 12])
def test_an_approval_without_a_prompt_version_makes_no_mark(version):
    """No mark without a version, so the page hands over no text and nothing goes out unlabelled."""
    assert approvals.record(COACH, 7, TEXT, version, now=100.0) is None
    assert not approvals.pending(COACH, 7, now=101.0)
    assert approvals.take(COACH, 7, TEXT, now=101.0) is None


def test_each_mark_gives_back_its_own_version():
    """Two threads' marks keep the versions they were recorded with (T11.63)."""
    approvals.record(COACH, 7, TEXT, "0123456789ab", now=100.0)
    approvals.record(COACH, 8, TEXT, "ba9876543210", now=100.0)
    assert approvals.take(COACH, 8, TEXT, now=101.0) == "ba9876543210"
    assert approvals.take(COACH, 7, TEXT, now=101.0) == "0123456789ab"
