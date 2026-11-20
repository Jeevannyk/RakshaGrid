"""The what-if comparison: a first-come queue versus RakshaGrid's ranking. Pure computation: no SMS, no database."""
from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import simulation

router = APIRouter()


class CompareIn(BaseModel):
    homes: int = Field(default=200, ge=20, le=500)
    volunteers: int = Field(default=10, ge=1, le=100)
    runs: int = Field(default=20, ge=1, le=50)
    vulnerable_call_gap: float = Field(default=1.0, ge=0, le=1)       # 1 = vulnerable people call less (realistic); 0 = everyone calls equally
    seed: int | None = None


@router.post("/api/simulation/compare")
def compare(body: CompareIn):
    return simulation.run_comparison(body.homes, body.volunteers, body.runs, body.vulnerable_call_gap, body.seed)
