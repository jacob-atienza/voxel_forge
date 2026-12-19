"""Persistent per-model health; no credential or provider payload retention."""

import os
import sqlite3
import time
from pathlib import Path


def record(model: str, status: str, elapsed: float) -> None:
    path = Path(os.environ.get("VOXEL_FORGE_HEALTH_DB", "outputs/.provider-health.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path, timeout=5) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS health (model TEXT PRIMARY KEY, status TEXT, "
            "updated REAL, elapsed REAL, failures INTEGER)"
        )
        db.execute(
            "INSERT INTO health VALUES(?,?,?,?,?) ON CONFLICT(model) DO UPDATE SET "
            "status=excluded.status,updated=excluded.updated,elapsed=excluded.elapsed,"
            'failures=CASE WHEN excluded.status="healthy" THEN 0 ELSE health.failures+1 END',
            (model, status, time.time(), elapsed, 0 if status == "healthy" else 1),
        )


def read(model: str) -> dict:
    path = Path(os.environ.get("VOXEL_FORGE_HEALTH_DB", "outputs/.provider-health.sqlite"))
    if not path.exists():
        return {"status": "unknown"}
    with sqlite3.connect(path, timeout=5) as db:
        row = db.execute(
            "SELECT status,updated,elapsed,failures FROM health WHERE model=?", (model,)
        ).fetchone()
    return (
        dict(zip(("status", "updated", "elapsed_seconds", "failures"), row, strict=True))
        if row
        else {"status": "unknown"}
    )
