"""Subscription tiers, entitlements, and immutable credit ledger schemas."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PlanTier = Literal["free", "starter", "pro", "studio"]
LedgerKind = Literal[
    "monthly_allocation",
    "credit_purchase",
    "reservation",
    "reconciliation",
    "refund",
]


class Entitlements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: PlanTier
    monthly_credits: int = Field(ge=0)
    max_preset: Literal["draft", "standard", "production"]
    max_concurrent_jobs: int = Field(ge=1)
    private_assets: bool = True


PLAN_ENTITLEMENTS: dict[PlanTier, Entitlements] = {
    "free": Entitlements(
        tier="free",
        monthly_credits=50,
        max_preset="draft",
        max_concurrent_jobs=1,
        private_assets=False,
    ),
    "starter": Entitlements(
        tier="starter",
        monthly_credits=500,
        max_preset="standard",
        max_concurrent_jobs=2,
    ),
    "pro": Entitlements(
        tier="pro",
        monthly_credits=2500,
        max_preset="production",
        max_concurrent_jobs=4,
    ),
    "studio": Entitlements(
        tier="studio",
        monthly_credits=10000,
        max_preset="production",
        max_concurrent_jobs=10,
    ),
}


class CreditLedgerEntry(BaseModel):
    """Immutable append-only credit transaction record."""

    model_config = ConfigDict(extra="forbid")

    entry_id: str
    tenant_id: str
    kind: LedgerKind
    amount_credits: int
    idempotency_key: str
    session_id: str | None = None
    note: str = ""
    created_at: float = Field(default_factory=time.time)
