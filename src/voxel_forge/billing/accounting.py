"""SQLite audit receipts and credit holds; no payment collection."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any


def normalize_usage(raw: dict, provider: str) -> dict:
    source = "provider" if raw else "unavailable"
    input_tokens = raw.get("input_tokens", raw.get("prompt_tokens"))
    output = raw.get("output_tokens", raw.get("completion_tokens"))
    cached = raw.get(
        "cached_input_tokens", raw.get("prompt_tokens_details", {}).get("cached_tokens")
    )
    reasoning = raw.get(
        "reasoning_tokens", raw.get("completion_tokens_details", {}).get("reasoning_tokens")
    )
    if provider == "anthropic" and input_tokens is not None:
        # Anthropic input_tokens excludes cache categories.
        input_tokens += raw.get("cache_read_input_tokens", 0) + raw.get(
            "cache_creation_input_tokens", 0
        )
        cached = raw.get("cache_read_input_tokens", 0)
    if any(
        v is not None and (not isinstance(v, int) or v < 0)
        for v in (input_tokens, output, cached, reasoning)
    ):
        raise ValueError("invalid token telemetry")
    if input_tokens is not None and cached is not None and cached > input_tokens:
        raise ValueError("cached tokens exceed input")
    return {
        "source": source,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "uncached_input_tokens": input_tokens - cached
        if input_tokens is not None and cached is not None
        else None,
        "output_tokens": output,
        "reasoning_tokens": reasoning,
        "total_tokens": input_tokens + output
        if input_tokens is not None and output is not None
        else None,
    }


def cost(usage: dict, pricing: dict, provider: str) -> float | None:
    if provider in ("codex", "antigravity"):
        return 0.0  # subscription quota is not an API invoice
    fields = ("uncached_input_tokens", "cached_input_tokens", "output_tokens")
    rates = ("input_per_million", "cached_per_million", "output_per_million")
    if any(usage.get(k) is None for k in fields) or any(pricing.get(k) is None for k in rates):
        return None
    return sum(usage[k] * pricing[r] for k, r in zip(fields, rates, strict=True)) / 1e6


class Accounting:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript(
                """CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                reserved INTEGER NOT NULL, consumed INTEGER, policy TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, operation TEXT NOT NULL,
                kind TEXT NOT NULL, credits INTEGER NOT NULL, receipt TEXT NOT NULL,
                created REAL NOT NULL);"""
            )

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def reserve(self, operation: str, tenant: str, credits: int, policy: dict) -> None:
        if credits < 0:
            raise ValueError("negative reservation")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT tenant,reserved,policy FROM operations WHERE id=?", (operation,)
            ).fetchone()
            encoded = json.dumps(policy, sort_keys=True)
            if previous:
                if previous != (tenant, credits, encoded):
                    raise ValueError("reservation id reused with different terms")
                return
            db.execute(
                "INSERT INTO operations VALUES(?,?,?,?,?)",
                (operation, tenant, credits, None, encoded),
            )
            db.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?)",
                (operation + ":reserve", operation, "reservation", credits, encoded, time.time()),
            )

    def settle(self, operation: str, consumed: int, receipt: dict) -> None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT reserved,consumed FROM operations WHERE id=?", (operation,)
            ).fetchone()
            if not row or consumed < 0 or consumed > row[0]:
                raise ValueError("settlement exceeds reservation or unknown operation")
            if row[1] is not None:
                if row[1] != consumed:
                    raise ValueError("conflicting settlement")
                return
            db.execute("UPDATE operations SET consumed=? WHERE id=?", (consumed, operation))
            for kind, amount in (("consumed", consumed), ("released", row[0] - consumed)):
                db.execute(
                    "INSERT INTO events VALUES(?,?,?,?,?,?)",
                    (
                        operation + ":" + kind,
                        operation,
                        kind,
                        amount,
                        json.dumps(receipt),
                        time.time(),
                    ),
                )

    def receipts(self, operation: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [
                {"kind": k, "credits": c, "receipt": json.loads(r)}
                for k, c, r in db.execute(
                    "SELECT kind,credits,receipt FROM events WHERE operation=? ORDER BY created",
                    (operation,),
                )
            ]


def estimate_credits(
    max_cost: float,
    preset: str,
    concept_mode: str,
    *,
    units_per_dollar: float = 100,
    version: str = "experimental-v1",
) -> dict:
    if not math.isfinite(max_cost) or max_cost < 0 or units_per_dollar <= 0:
        raise ValueError("invalid credit policy")
    return {
        "version": version,
        "preset": preset,
        "concept_mode": concept_mode,
        "units_per_dollar": units_per_dollar,
        "ceiling_usd": max_cost,
        "reserved": math.ceil(max_cost * units_per_dollar),
        "payments_enabled": False,
    }
