"""Auditable credit ledger and payment provider boundary (inactive until enabled)."""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Protocol

from voxel_forge.billing.models import PLAN_ENTITLEMENTS, CreditLedgerEntry, Entitlements, PlanTier


class BillingProvider(Protocol):
    def get_balance(self, tenant_id: str) -> int: ...

    def get_entitlements(self, tenant_id: str) -> Entitlements: ...

    def reserve_credits(
        self, tenant_id: str, credits: int, idempotency_key: str, *, session_id: str | None = None
    ) -> CreditLedgerEntry: ...

    def reconcile_credits(
        self,
        tenant_id: str,
        reserved_credits: int,
        actual_credits: int,
        idempotency_key: str,
        *,
        session_id: str | None = None,
    ) -> CreditLedgerEntry | None: ...

    def refund_credits(
        self, tenant_id: str, credits: int, idempotency_key: str, *, session_id: str | None = None
    ) -> CreditLedgerEntry: ...


class LocalLedgerBillingProvider:
    """Append-only file-backed credit ledger with idempotent reservations and refunds."""

    def __init__(self, ledger_path: Path, default_tier: PlanTier = "free"):
        self.ledger_path = ledger_path
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.default_tier: PlanTier = default_tier
        self._lock = threading.Lock()
        self._tiers: dict[str, PlanTier] = {}

    def _read_entries(self) -> list[CreditLedgerEntry]:
        if not self.ledger_path.is_file():
            return []
        entries: list[CreditLedgerEntry] = []
        for line in self.ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(CreditLedgerEntry.model_validate_json(line))
        return entries

    def _append_idempotent(self, entry: CreditLedgerEntry) -> CreditLedgerEntry:
        with self._lock:
            existing = self._read_entries()
            for item in existing:
                if item.idempotency_key == entry.idempotency_key:
                    return item
            with self.ledger_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry.model_dump(mode="json")) + "\n")
            return entry

    def set_tier(self, tenant_id: str, tier: PlanTier) -> None:
        self._tiers[tenant_id] = tier

    def get_entitlements(self, tenant_id: str) -> Entitlements:
        tier = self._tiers.get(tenant_id, self.default_tier)
        return PLAN_ENTITLEMENTS[tier]

    def get_balance(self, tenant_id: str) -> int:
        with self._lock:
            return sum(e.amount_credits for e in self._read_entries() if e.tenant_id == tenant_id)

    def list_ledger(self, tenant_id: str) -> list[CreditLedgerEntry]:
        with self._lock:
            return [e for e in self._read_entries() if e.tenant_id == tenant_id]

    def grant_credits(
        self,
        tenant_id: str,
        credits: int,
        idempotency_key: str,
        *,
        kind: str = "monthly_allocation",
        note: str = "",
    ) -> CreditLedgerEntry:
        if credits <= 0:
            raise ValueError("credit grant must be positive")
        entry = CreditLedgerEntry(
            entry_id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            kind=kind,  # type: ignore[arg-type]
            amount_credits=credits,
            idempotency_key=idempotency_key,
            note=note,
        )
        return self._append_idempotent(entry)

    def reserve_credits(
        self,
        tenant_id: str,
        credits: int,
        idempotency_key: str,
        *,
        session_id: str | None = None,
    ) -> CreditLedgerEntry:
        if credits <= 0:
            raise ValueError("reservation credits must be positive")
        with self._lock:
            entries = self._read_entries()
            for item in entries:
                if item.idempotency_key == idempotency_key:
                    return item
            balance = sum(e.amount_credits for e in entries if e.tenant_id == tenant_id)
            if balance < credits:
                raise ValueError(f"insufficient credits ({balance} available, {credits} required)")
            entry = CreditLedgerEntry(
                entry_id=uuid.uuid4().hex[:12],
                tenant_id=tenant_id,
                kind="reservation",
                amount_credits=-credits,
                idempotency_key=idempotency_key,
                session_id=session_id,
            )
            with self.ledger_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry.model_dump(mode="json")) + "\n")
            return entry

    def reconcile_credits(
        self,
        tenant_id: str,
        reserved_credits: int,
        actual_credits: int,
        idempotency_key: str,
        *,
        session_id: str | None = None,
    ) -> CreditLedgerEntry | None:
        delta = reserved_credits - actual_credits
        if delta == 0:
            return None
        entry = CreditLedgerEntry(
            entry_id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            kind="reconciliation",
            amount_credits=delta,
            idempotency_key=idempotency_key,
            session_id=session_id,
            note=f"reconciled reserved={reserved_credits} actual={actual_credits}",
        )
        return self._append_idempotent(entry)

    def refund_credits(
        self,
        tenant_id: str,
        credits: int,
        idempotency_key: str,
        *,
        session_id: str | None = None,
    ) -> CreditLedgerEntry:
        if credits <= 0:
            raise ValueError("refund credits must be positive")
        entry = CreditLedgerEntry(
            entry_id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            kind="refund",
            amount_credits=credits,
            idempotency_key=idempotency_key,
            session_id=session_id,
            note="failed generation refund",
        )
        return self._append_idempotent(entry)


class StripeBillingAdapter:
    """Future Stripe checkout/webhook adapter; inactive until explicitly configured."""

    def __init__(self, *, enabled: bool = False) -> None:
        self.enabled = enabled

    def create_checkout_session(self, tenant_id: str, price_id: str) -> dict[str, str]:
        if not self.enabled:
            raise RuntimeError("live billing is disabled in this environment")
        raise NotImplementedError("Stripe checkout integration requires live API configuration")
