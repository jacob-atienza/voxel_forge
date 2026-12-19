"""Conservative persisted reservations and accurate provider usage accounting."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import Field

from voxel_forge.core.grid import Schema


class Limits(Schema):
    iterations: int = Field(default=3, ge=1)
    calls: int = Field(default=7, ge=1)
    tool_calls: int = Field(default=10000, ge=1)
    tokens: int = Field(default=2_000_000, ge=1)
    dollars: float = Field(default=0, ge=0)
    seconds: float = Field(default=600, gt=0)
    max_grid_axis: int = Field(default=128, ge=1)
    max_output_bytes: int = Field(default=250_000_000, ge=1)
    input_price: float = Field(default=0, ge=0)
    output_price: float = Field(default=0, ge=0)
    completion_tokens: int = Field(default=16384, ge=1)
    quality_threshold: float = Field(default=8.5, ge=0, le=10)
    min_improvement: float = Field(default=0.2, ge=0)
    plateau_patience: int = Field(default=2, ge=1)


class CostBreakdown(Schema):
    """Per-generation operating cost telemetry for commercial pricing analysis."""

    image_generation_usd: float = Field(default=0.0, ge=0)
    ai_reasoning_usd: float = Field(default=0.0, ge=0)
    visual_evaluation_usd: float = Field(default=0.0, ge=0)
    rendering_compute_usd: float = Field(default=0.0, ge=0)
    export_processing_usd: float = Field(default=0.0, ge=0)
    storage_usd: float = Field(default=0.0, ge=0)
    total_usd: float = Field(default=0.0, ge=0)


class Usage(Schema):
    calls: int = 0
    model_turns: int = 0
    tool_calls: int = 0
    tokens: int = 0
    reserved_tokens: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    uncached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    token_source: Literal["none", "provider", "estimated", "mixed"] = "none"
    dollars: float = 0
    cost_breakdown: CostBreakdown = Field(default_factory=CostBreakdown)
    started: float = Field(default_factory=time.time)
    active_seconds: float = Field(default=0, ge=0)
    provider_seconds: float = Field(default=0, ge=0)
    render_seconds: float = Field(default=0, ge=0)
    export_seconds: float = Field(default=0, ge=0)
    total_elapsed_seconds: float = Field(default=0, ge=0)
    phase_timings: dict[str, float] = Field(default_factory=dict)

    def record_phase_time(self, phase: str, seconds: float) -> None:
        duration = max(0.0, float(seconds))
        self.phase_timings[phase] = round(self.phase_timings.get(phase, 0.0) + duration, 3)

    def reserve(
        self,
        limits: Limits,
        estimated_input: int,
        *,
        billable: bool = True,
        elapsed_seconds: float | None = None,
    ) -> float:
        if estimated_input < 0:
            raise ValueError("token estimate must be nonnegative")
        if billable and (
            limits.dollars <= 0 or limits.input_price <= 0 or limits.output_price <= 0
        ):
            raise ValueError("paid calls require positive max-cost, input-price and output-price")
        elapsed = time.time() - self.started if elapsed_seconds is None else elapsed_seconds
        if elapsed > limits.seconds:
            raise ValueError("execution time budget exhausted")
        count = estimated_input + limits.completion_tokens
        amount = (
            (estimated_input * limits.input_price + limits.completion_tokens * limits.output_price)
            / 1e6
            if billable
            else 0
        )
        if (
            self.calls + 1 > limits.calls
            or self.tokens + count > limits.tokens
            or self.dollars + amount > limits.dollars
        ):
            raise ValueError("resource budget would be exceeded; no provider call made")
        self.calls += 1
        self.tokens += count
        self.reserved_tokens += count
        self.dollars += amount
        return amount

    def record_actual(
        self,
        telemetry: dict[str, Any],
        *,
        reserved_count: int = 0,
        tool_calls_used: int = 0,
        stage: str = "",
        limits: Limits | None = None,
        billable: bool = False,
    ) -> None:
        """Reconcile conservative pre-call reservations with authoritative provider telemetry.

        Never adds cached_input_tokens to input_tokens or reasoning_tokens to output_tokens.
        """
        self.tool_calls += max(0, tool_calls_used)
        has_input = "input_tokens" in telemetry or "prompt_tokens" in telemetry
        has_output = "output_tokens" in telemetry or "completion_tokens" in telemetry
        has_total = "total_tokens" in telemetry

        turns = int(telemetry.get("turns", 1) or 1)
        self.model_turns += max(1, turns)

        if not (has_input or has_output or has_total):
            # Provider supplied no token telemetry; retain the conservative reservation.
            if reserved_count > 0:
                self.token_source = "mixed" if self.token_source == "provider" else "estimated"
            return

        inp = int(telemetry.get("input_tokens", telemetry.get("prompt_tokens", 0)) or 0)
        out = int(telemetry.get("output_tokens", telemetry.get("completion_tokens", 0)) or 0)
        cached = int(
            telemetry.get(
                "cached_input_tokens",
                telemetry.get("prompt_tokens_details", {}).get("cached_tokens", 0)
                if isinstance(telemetry.get("prompt_tokens_details"), dict)
                else 0,
            )
            or 0
        )
        reasoning = int(
            telemetry.get(
                "reasoning_tokens",
                telemetry.get(
                    "reasoning_output_tokens",
                    telemetry.get("completion_tokens_details", {}).get("reasoning_tokens", 0)
                    if isinstance(telemetry.get("completion_tokens_details"), dict)
                    else 0,
                ),
            )
            or 0
        )
        # Cached input is a subset of input; reasoning output is a subset of output.
        cached = min(max(0, cached), max(0, inp))
        uncached = max(0, inp - cached)
        reasoning = min(max(0, reasoning), max(0, out))
        call_total = (
            inp + out if (has_input or has_output) else int(telemetry.get("total_tokens", 0) or 0)
        )

        self.input_tokens += inp
        self.cached_input_tokens += cached
        self.uncached_input_tokens += uncached
        self.output_tokens += out
        self.reasoning_tokens += reasoning
        self.total_tokens += call_total

        # Replace pre-call byte/image reservation for this call with actual reported tokens.
        if reserved_count > 0:
            self.tokens = max(self.total_tokens, self.tokens - reserved_count + call_total)
        else:
            self.tokens += call_total

        if self.token_source in ("none", "provider"):
            self.token_source = "provider"
        else:
            self.token_source = "mixed"

        if billable and limits is not None and (has_input or has_output):
            call_usd = (inp * limits.input_price + out * limits.output_price) / 1e6
            if stage == "evaluate_actual_geometry":
                self.cost_breakdown.visual_evaluation_usd += call_usd
            elif stage == "concept":
                self.cost_breakdown.image_generation_usd += call_usd
            else:
                self.cost_breakdown.ai_reasoning_usd += call_usd
            self.cost_breakdown.total_usd = (
                self.cost_breakdown.image_generation_usd
                + self.cost_breakdown.ai_reasoning_usd
                + self.cost_breakdown.visual_evaluation_usd
                + self.cost_breakdown.rendering_compute_usd
                + self.cost_breakdown.export_processing_usd
                + self.cost_breakdown.storage_usd
            )

    def record_compute_cost(
        self,
        *,
        render_usd: float = 0.0,
        export_usd: float = 0.0,
        storage_usd: float = 0.0,
        image_usd: float = 0.0,
    ) -> None:
        self.cost_breakdown.rendering_compute_usd += max(0.0, render_usd)
        self.cost_breakdown.export_processing_usd += max(0.0, export_usd)
        self.cost_breakdown.storage_usd += max(0.0, storage_usd)
        self.cost_breakdown.image_generation_usd += max(0.0, image_usd)
        self.cost_breakdown.total_usd = (
            self.cost_breakdown.image_generation_usd
            + self.cost_breakdown.ai_reasoning_usd
            + self.cost_breakdown.visual_evaluation_usd
            + self.cost_breakdown.rendering_compute_usd
            + self.cost_breakdown.export_processing_usd
            + self.cost_breakdown.storage_usd
        )
