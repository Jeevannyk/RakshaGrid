"""Virtual handsets: nothing leaves the laptop. Used for simulated households and as the one-click fallback."""
import itertools

from .base import SendResult

_ids = itertools.count(1)


class SimulatorBackend:
    name = "simulator"

    def send(self, to: str, text: str) -> SendResult:
        # A virtual handset "receives" instantly, so there is no sent -> delivered wait.
        return SendResult(ok=True, gw_id=f"sim-{next(_ids)}", status="delivered")

    def health(self) -> dict:
        return {"ok": True, "detail": "simulator (virtual handsets)"}
