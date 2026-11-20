"""Phone-number helpers. Numbers arrive in many shapes (+91..., 91..., 098..., spaces)."""
import re


def digits(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")


def phone_key(number: str | None) -> str:
    """Last 10 digits: the identity we match on, whatever prefix the sender used."""
    return digits(number)[-10:]


def to_e164(number: str, default_cc: str = "+91") -> str:
    raw = (number or "").strip()
    d = digits(raw)
    if raw.startswith("+"):
        return "+" + d
    if len(d) == 10:
        return default_cc + d
    if len(d) == 11 and d.startswith("0"):
        return default_cc + d[1:]
    if len(d) == 12 and d.startswith(default_cc.lstrip("+")):
        return "+" + d
    return "+" + d
