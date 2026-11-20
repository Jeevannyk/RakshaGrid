"""Turns an SMS body into a meaning.

Residents and caregivers:  1 / SAFE   2 / HELP (free text after it is kept)   3 / WATER [1-3]
Buddies:                   CHECKED SAFE (or 1)   NEED VOLUNTEER (or 2)
Volunteers:                YES (accept an automatic task)   DONE   CANT

Matching ignores case, spaces and punctuation. Kannada keywords are included but still need to be
checked with a Kannada speaker. Anything else is UNKNOWN: it is kept in the log and changes nothing.
"""
from dataclasses import dataclass
import string
import unicodedata

SAFE, HELP, WATER = "SAFE", "HELP", "WATER"
CHECKED_SAFE, NEED_VOLUNTEER = "CHECKED_SAFE", "NEED_VOLUNTEER"
DONE, CANT, ACCEPT, UNKNOWN = "DONE", "CANT", "ACCEPT", "UNKNOWN"

# [VERIFY] with a Kannada speaker.
_KANNADA = {"ಸುರಕ್ಷಿತ": SAFE, "ಸಹಾಯ": HELP, "ನೀರು": WATER}

# Punctuation becomes a space. Kannada letters and vowel signs are not in this set, so they survive.
_PUNCT = str.maketrans({c: " " for c in string.punctuation + "“”‘’…।॥"})


@dataclass(frozen=True)
class Parsed:
    type: str
    level: int | None = None        # WATER only: 1 ankle, 2 knee, 3 waist or more
    note: str = ""                  # free text that followed the keyword


def _tokens(text: str) -> list[str]:
    cleaned = unicodedata.normalize("NFKC", text or "").lower().translate(_PUNCT)
    return cleaned.split()


def _resident(tokens: list[str]) -> Parsed:
    first, rest = tokens[0], tokens[1:]
    kind = {"1": SAFE, "safe": SAFE, "2": HELP, "help": HELP, "3": WATER, "water": WATER}.get(first) \
        or _KANNADA.get(first)
    if kind is None and first.startswith("water") and first[5:] in ("1", "2", "3"):
        return Parsed(WATER, level=int(first[5:]), note=" ".join(rest))      # "water2"
    if kind == WATER:
        if rest and rest[0] in ("1", "2", "3"):
            return Parsed(WATER, level=int(rest[0]), note=" ".join(rest[1:]))
        return Parsed(WATER, note=" ".join(rest))
    if kind is None:
        return Parsed(UNKNOWN)
    return Parsed(kind, note=" ".join(rest))


def _buddy(tokens: list[str]) -> Parsed:
    joined = "".join(tokens[:2])
    if tokens[0] in ("1", "safe", "checkedsafe") or joined == "checkedsafe":
        return Parsed(CHECKED_SAFE)
    if tokens[0] in ("2", "help", "needvolunteer") or joined == "needvolunteer":
        return Parsed(NEED_VOLUNTEER)
    return Parsed(UNKNOWN)


_DONE_WORDS = {"done", "visited", "completed", "finished", "reached"}
_CANT_WORDS = {"cant", "cannot", "unable", "busy", "couldnt"}
_ACCEPT_WORDS = {"yes", "y", "ok", "okay", "accept", "accepted", "omw"}


def _volunteer(tokens: list[str]) -> Parsed:
    joined = "".join(tokens[:2])                       # "can't" arrives as "can t", "can not" as "can not"
    # Only the FIRST word decides, so "not done" is never read as DONE. "ok done" is the one two-word form allowed.
    if tokens[0] in _DONE_WORDS or tokens[:2] == ["ok", "done"]:
        return Parsed(DONE, note=" ".join(tokens[1:]))
    if tokens[0] in _CANT_WORDS or joined in _CANT_WORDS:
        return Parsed(CANT, note=" ".join(tokens[1:]))
    # A YES that also says done/cant ("ok cant") is ambiguous, so it is left UNKNOWN rather than guessed.
    if tokens[0] in _ACCEPT_WORDS and not any(t in _DONE_WORDS or t in _CANT_WORDS for t in tokens[1:]):
        return Parsed(ACCEPT, note=" ".join(tokens[1:]))
    return Parsed(UNKNOWN)


def parse_reply(text: str, role: str | None) -> Parsed:
    """Interpret `text` using the vocabulary of the sender's role (resident, caregiver, buddy, volunteer)."""
    tokens = _tokens(text)
    if not tokens:
        return Parsed(UNKNOWN)
    if role == "buddy":
        return _buddy(tokens)
    if role == "volunteer":
        return _volunteer(tokens)
    return _resident(tokens)                            # resident, caregiver, and unregistered senders
