"""How many SMS a text will be billed as.

Plain English (GSM-7) fits 160 characters in one SMS, 153 per part when split.
Anything else (Kannada and other Unicode) fits only 70, or 67 per part when split.
ASCII is used as the test for "plain"; a few ASCII symbols cost double in real GSM-7, so
this is an estimate, but it errs on the right side for the common cases.
"""
import math


def count_segments(text: str) -> int:
    if not text:
        return 1
    single, multi = (160, 153) if text.isascii() else (70, 67)
    return 1 if len(text) <= single else math.ceil(len(text) / multi)
