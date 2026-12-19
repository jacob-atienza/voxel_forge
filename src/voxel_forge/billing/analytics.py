"""Offline session analytics: estimates are never represented as provider invoices."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from voxel_forge.billing.accounting import cost, normalize_usage


class Economics(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    concept_image_usd: float | None = Field(default=None, ge=0)
    credit_price_usd: float = Field(default=0, ge=0)
    subscription_allocation_usd: float = Field(default=0, ge=0)
    render_hour_usd: float = Field(default=0, ge=0)
    compute_hour_usd: float = Field(default=0, ge=0)
    storage_gb_month_usd: float = Field(default=0, ge=0)
    retained_months: float = Field(default=1, ge=0)
    infrastructure_per_generation_usd: float = Field(default=0, ge=0)


def price_for(model: str, timestamp: float) -> dict | None:
    from datetime import UTC, datetime

    date = datetime.fromtimestamp(timestamp, UTC).date().isoformat() if timestamp else ""
    path = Path(__file__).with_name("pricing.json")
    matches = [
        p
        for p in json.loads(path.read_text())["prices"]
        if p["model"] == model
        and p["effective_from"] <= date
        and (not p.get("effective_until") or date <= p["effective_until"])
    ]
    return matches[-1] if matches else None


def session_analytics(folder: Path, economics: Economics | None = None) -> dict[str, Any]:
    policy = economics or Economics()
    data = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    usage = data.get("usage", {})
    provider, model = data.get("backend", "unknown"), data.get("provider_model", "unknown")
    pricing = data.get("pricing_snapshot") or price_for(model, usage.get("started", 0))
    source = (
        "session-snapshot"
        if data.get("pricing_snapshot")
        else "documented-historical-estimate"
        if pricing
        else "unavailable"
    )
    receipts = data.get("call_telemetry", data.get("provider_usage", []))
    stage_costs: dict[str, float | None] = {
        "concept": None,
        "modeling": None,
        "evaluation": None,
        "refinement": None,
    }
    stage_tokens: dict[str, int] = defaultdict(int)
    totals: dict[str, int | None] = {
        k: None
        for k in (
            "input_tokens",
            "cached_input_tokens",
            "uncached_input_tokens",
            "output_tokens",
            "reasoning_tokens",
            "total_tokens",
        )
    }
    counted = 0
    for row in receipts:
        normalized = normalize_usage(row, provider)
        stage = {
            "submit_modeling_plan": "modeling",
            "evaluate_actual_geometry": "evaluation",
            "apply_targeted_refinement": "refinement",
        }.get(row.get("stage"), "modeling")
        for key in totals:
            if normalized.get(key) is not None:
                totals[key] = (totals[key] or 0) + normalized[key]
        amount = cost(normalized, pricing or {}, "api")
        if amount is not None:
            stage_costs[stage] = (stage_costs[stage] or 0) + amount
            counted += 1
        stage_tokens[stage] += normalized.get("total_tokens") or 0
    if not receipts and usage.get("token_source") in ("provider", "mixed"):
        totals.update({k: usage.get(k) for k in totals})
    equivalent = (
        sum(v for v in stage_costs.values() if v is not None)
        if counted
        else cost(totals, pricing or {}, "api")
    )
    concept = folder / "references" / "concept.json"
    concept_usage = None
    concept_generated = False
    if concept.is_file():
        meta = json.loads(concept.read_text(encoding="utf-8"))
        concept_usage = meta.get("provider_usage")
        concept_generated = meta.get("mode") == "generated"
        # Image-service model/rate is independent; never price it as text modeling.
        stage_costs["concept"] = meta.get("actual_cost_usd")
    if (
        concept_generated
        and stage_costs["concept"] is None
        and policy.concept_image_usd is not None
    ):
        stage_costs["concept"] = policy.concept_image_usd
    calls = usage.get("calls")
    incomplete = bool(calls and calls > len(receipts) + int(concept_generated)) or bool(
        concept_generated and stage_costs["concept"] is None
    )
    incomplete = incomplete or (bool(receipts) and counted != len(receipts))
    actual = data.get("provider_charge_usd")
    reported_charges = [r.get("cost") for r in receipts]
    if (
        actual is None
        and reported_charges
        and not incomplete
        and all(
            isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for v in reported_charges
        )
    ):
        actual = sum(reported_charges) + (stage_costs["concept"] or 0)
    if provider in ("codex", "antigravity"):
        actual = None
    duration = usage.get("total_elapsed_seconds", usage.get("active_seconds"))
    render_seconds = usage.get("render_seconds", 0) + usage.get("export_seconds", 0)
    compute_seconds = max(0, (duration or 0) - render_seconds)
    storage_bytes = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    infra = {
        "rendering": render_seconds / 3600 * policy.render_hour_usd,
        "compute": compute_seconds / 3600 * policy.compute_hour_usd,
        "storage": storage_bytes / 1e9 * policy.retained_months * policy.storage_gb_month_usd,
        "fixed_infrastructure": policy.infrastructure_per_generation_usd,
    }
    known = (
        sum(infra.values())
        + (actual if actual is not None else equivalent or 0)
        + ((stage_costs["concept"] or 0) if actual is None else 0)
    )
    complete = actual is not None or (equivalent is not None and not incomplete)
    total = known if complete else None
    credits = data.get("credits", {}).get("consumed")
    revenue = (
        None
        if credits is None and policy.credit_price_usd > 0
        else (credits or 0) * policy.credit_price_usd + policy.subscription_allocation_usd
    )
    evaluations = data.get("evaluations", [])
    scores = [e.get("weighted_score", e.get("score")) for e in evaluations]
    scores = [v for v in scores if isinstance(v, (int, float)) and math.isfinite(v)]
    delivered = (folder / "final" / "manifest.json").is_file() and any(
        (folder / "final").glob("*.glb")
    )
    return {
        "id": folder.name,
        "provider": provider,
        "model": model,
        "status": data.get("status"),
        "delivered": bool(delivered),
        "quality_approved": data.get("review_status") == "approved",
        "tokens": totals,
        "token_source": "provider" if receipts else usage.get("token_source", "unavailable"),
        "provider_invocations": calls,
        "modeling_passes": len({e.get("iteration", i) for i, e in enumerate(evaluations)})
        or len(list(folder.glob("iteration-*/source.voxel.json"))),
        "duration_seconds": duration,
        "phase_seconds": usage.get("phase_timings", {}),
        "quality": {
            "first": scores[0] if scores else None,
            "final": data.get("best_score")
            if delivered and data.get("best_score", -1) >= 0
            else scores[-1]
            if scores
            else None,
            "best": data.get("best_score") if data.get("best_score", -1) >= 0 else None,
        },
        "termination_reason": data.get("termination_reason", data.get("last_error")),
        "actual_provider_charge_usd": actual,
        "actual_charge_source": "provider-reported"
        if actual is not None
        else "subscription-not-api"
        if provider in ("codex", "antigravity")
        else "unavailable",
        "equivalent_api_cost_usd": equivalent,
        "pricing": pricing,
        "pricing_source": source,
        "stage_inference_cost_usd": stage_costs,
        "concept_usage": concept_usage,
        "infrastructure_estimates_usd": infra,
        "storage_bytes": storage_bytes,
        "known_cost_subtotal_usd": known,
        "total_estimated_operating_usd": total,
        "incomplete_cost": not complete,
        "credits_consumed": credits,
        "revenue_estimate_usd": revenue,
        "estimated_profit_usd": revenue - total
        if total is not None and revenue is not None
        else None,
        "economics": policy.model_dump(),
    }


def aggregate(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list] = defaultdict(list)
    for row in rows:
        groups[(row["provider"], row["model"])].append(row)

    def average(values):
        known = [v for v in values if v is not None]
        return mean(known) if known else None

    result = []
    for (provider, model), items in groups.items():
        delivered = sum(r["delivered"] for r in items)
        known = sum(r["known_cost_subtotal_usd"] for r in items)
        missing = sum(r["incomplete_cost"] for r in items)
        result.append(
            {
                "provider": provider,
                "model": model,
                "generations": len(items),
                "delivered": delivered,
                "success_rate": delivered / len(items),
                "average_latency_seconds": average([r["duration_seconds"] for r in items]),
                "average_passes": average([r["modeling_passes"] for r in items]),
                "average_visual_quality": average([r["quality"]["best"] for r in items]),
                "average_known_cost_usd": known / len(items),
                "known_cost_all_attempts_usd": known,
                "incomplete_cost_sessions": missing,
                "cost_per_delivered_asset_usd": known / delivered
                if delivered and not missing
                else None,
                "known_cost_per_delivered_lower_bound_usd": known / delivered
                if delivered
                else None,
            }
        )
    return result
