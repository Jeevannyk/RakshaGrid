"""The SMS parser. Pure text in, meaning out: no database and no SMS."""
import pytest

from app.parser.parser import (ACCEPT, CANT, CHECKED_SAFE, DONE, HELP, NEED_VOLUNTEER, SAFE, UNKNOWN, WATER, parse_reply)


@pytest.mark.parametrize("text, expected", [
    ("1", SAFE), ("safe", SAFE), ("  SAFE!  ", SAFE), ("1.", SAFE),
    ("2", HELP), ("help", HELP), ("HELP!!!", HELP), ("Help me", HELP),
    ("3", WATER), ("water", WATER), ("Water.", WATER),
    ("ಸುರಕ್ಷಿತ", SAFE), ("ಸಹಾಯ", HELP), ("ನೀರು", WATER),
    ("hello", UNKNOWN), ("", UNKNOWN), ("   ", UNKNOWN), ("5", UNKNOWN), ("22", UNKNOWN),
])
def test_resident_replies(text, expected):
    assert parse_reply(text, "resident").type == expected


def test_free_text_after_help_is_kept_as_a_note():
    p = parse_reply("HELP, stuck on the first floor", "resident")
    assert p.type == HELP and "first floor" in p.note


@pytest.mark.parametrize("text, level", [("WATER 2", 2), ("water2", 2), ("3 1", 1), ("3", None), ("water 3 rising", 3)])
def test_water_level(text, level):
    p = parse_reply(text, "resident")
    assert p.type == WATER and p.level == level


def test_caregiver_and_unregistered_senders_use_the_resident_words():
    assert parse_reply("2", "caregiver").type == HELP
    assert parse_reply("2", None).type == HELP
    assert parse_reply("2", "unknown").type == HELP


@pytest.mark.parametrize("text, expected", [
    ("CHECKED SAFE", CHECKED_SAFE), ("checked-safe", CHECKED_SAFE), ("1", CHECKED_SAFE),
    ("NEED VOLUNTEER", NEED_VOLUNTEER), ("need volunteer!", NEED_VOLUNTEER), ("2", NEED_VOLUNTEER),
    ("maybe", UNKNOWN),
])
def test_buddy_replies(text, expected):
    assert parse_reply(text, "buddy").type == expected


@pytest.mark.parametrize("text, expected", [
    ("DONE", DONE), ("done, visited", DONE), ("CANT", CANT), ("can't", CANT), ("Cannot", CANT),
    ("1", UNKNOWN), ("maybe", UNKNOWN),
])
def test_volunteer_replies(text, expected):
    assert parse_reply(text, "volunteer").type == expected


@pytest.mark.parametrize("text, expected", [
    ("YES", ACCEPT), ("yes!", ACCEPT), ("ok", ACCEPT), ("Okay, on my way", ACCEPT), ("accept", ACCEPT), ("omw", ACCEPT),
    ("ok done", DONE),                                      # the older two-word form still means DONE
    ("ok cant", UNKNOWN), ("yes but cant", UNKNOWN),        # ambiguous: changes nothing rather than guess
    ("no", UNKNOWN),
])
def test_volunteer_accept(text, expected):
    assert parse_reply(text, "volunteer").type == expected


def test_yes_means_nothing_from_a_resident_or_buddy():
    assert parse_reply("yes", "resident").type == UNKNOWN
    assert parse_reply("yes", "buddy").type == UNKNOWN


def test_a_resident_word_means_nothing_from_a_volunteer():
    assert parse_reply("HELP", "volunteer").type == UNKNOWN
