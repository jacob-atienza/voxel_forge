"""Offline economics regression tests: no services, invoices, or credit charges."""

import json
from datetime import UTC, datetime

import pytest

from voxel_forge.billing.analytics import Economics, aggregate, session_analytics


def session(tmp_path, name="sample", provider="gemini", model="gemini-3.1-flash-lite"):
    folder = tmp_path / name
    folder.mkdir()
    data = {
        "backend": provider,
        "provider_model": model,
        "usage": {
            "started": datetime(2026, 11, 18, tzinfo=UTC).timestamp(),
            "calls": 1,
            "total_elapsed_seconds": 60,
            "render_seconds": 30,
            "export_seconds": 0,
        },
        "provider_usage": [
            {
                "stage": "submit_modeling_plan",
                "input_tokens": 1000,
                "cached_input_tokens": 200,
                "output_tokens": 100,
                "reasoning_tokens": 40,
            }
        ],
        "iteration": 1,
        "best_score": 8,
        "evaluations": [{"score": 8}],
        "credits": {"consumed": 1},
    }
    (folder / "session.json").write_text(json.dumps(data))
    return folder, data


def test_equivalent_cost_without_double_counting(tmp_path):
    folder, _ = session(tmp_path)
    row = session_analytics(
        folder, Economics(credit_price_usd=1, render_hour_usd=1, compute_hour_usd=1)
    )
    assert row["equivalent_api_cost_usd"] == pytest.approx(
        (800 * 0.25 + 200 * 0.025 + 100 * 1.5) / 1e6
    )
    assert row["tokens"]["total_tokens"] == 1100
    assert row["actual_provider_charge_usd"] is None
    assert row["estimated_profit_usd"] == pytest.approx(1 - row["total_estimated_operating_usd"])


def test_failed_attempts_in_delivery_cost(tmp_path):
    folder, _ = session(tmp_path, "failed")
    failed = session_analytics(folder)
    other, _ = session(tmp_path, "delivered")
    (other / "final").mkdir()
    (other / "final" / "manifest.json").write_text("{}")
    (other / "final" / "asset.glb").write_bytes(b"test")
    good = session_analytics(other)
    group = aggregate([failed, good])[0]
    assert group["success_rate"] == 0.5
    assert group["cost_per_delivered_asset_usd"] == pytest.approx(
        failed["total_estimated_operating_usd"] + good["total_estimated_operating_usd"]
    )


def test_unknown_reservations_not_actual_tokens(tmp_path):
    folder, data = session(tmp_path)
    data["provider_usage"] = []
    data["usage"].update(token_source="none", reserved_tokens=100000, tokens=100000)
    (folder / "session.json").write_text(json.dumps(data))
    row = session_analytics(folder)
    assert row["tokens"]["total_tokens"] is None
    assert row["total_estimated_operating_usd"] is None
    assert row["estimated_profit_usd"] is None


def test_codex_equivalent_not_invoice(tmp_path):
    folder, _ = session(tmp_path, provider="codex", model="gpt-6.1-sol")
    row = session_analytics(folder)
    assert row["actual_provider_charge_usd"] is None
    assert row["actual_charge_source"] == "subscription-not-api"
    assert row["equivalent_api_cost_usd"] > 0


def test_production_analytics_requires_authenticated_admin(tmp_path):
    import threading
    import urllib.error
    import urllib.request

    from voxel_forge.config import AppConfig
    from voxel_forge.web.server import create_server

    server = create_server(
        port=0, outputs_dir=tmp_path, app_config=AppConfig.for_environment("production")
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/analytics")
        assert error.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
