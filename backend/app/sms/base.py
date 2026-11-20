"""The one interface the rest of the hub uses to talk to phones.

Every backend implements send(); incoming messages come back through
service.handle_incoming(), whichever backend produced them.
"""
from dataclasses import dataclass
from typing import Protocol

STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "failed": 3}


@dataclass
class SendResult:
    ok: bool
    gw_id: str | None = None
    status: str = "queued"
    error: str | None = None


class SmsBackend(Protocol):
    name: str

    def send(self, to: str, text: str) -> SendResult: ...

    def health(self) -> dict: ...
