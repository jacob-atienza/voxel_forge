"""Unit tests for production-readiness and SaaS architecture components."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from voxel_forge.agent.budgets import CostBreakdown, Limits, Usage
from voxel_forge.agent.orchestrator import Session
from voxel_forge.agent.providers import MockProvider, create_provider
from voxel_forge.agent.tools import create_model, execute
from voxel_forge.billing import (
    LocalLedgerBillingProvider,
    StripeBillingAdapter,
)
from voxel_forge.config import AppConfig
from voxel_forge.security import (
    RateLimiter,
    SignedTokenAuthProvider,
    check_tenant_access,
    sanitize_error,
    validate_image_upload,
)
from voxel_forge.storage import JobConflictError, JobManager, LocalJsonSessionStore
from voxel_forge.web.server import ServerState, VoxelForgeHandler


class _DummySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._in = io.BytesIO(raw_request)
        self._out = io.BytesIO()

    def makefile(self, mode: str, *args: object, **kwargs: object):
        return self._in if "r" in mode else self._out

    def sendall(self, data: bytes) -> None:
        self._out.write(data)

    def raw_response(self) -> bytes:
        return self._out.getvalue()


def _dispatch(
    state: ServerState,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
    client_ip: str = "127.0.0.1",
) -> tuple[int, dict | bytes]:
    req_headers = {"Host": "localhost"}
    if body:
        req_headers["Content-Length"] = str(len(body))
        req_headers.setdefault("Content-Type", "application/json")
    if headers:
        req_headers.update(headers)
    header_lines = "".join(f"{k}: {v}\r\n" for k, v in req_headers.items())
    raw = f"{method} {path} HTTP/1.1\r\n{header_lines}\r\n".encode() + body
    sock = _DummySocket(raw)
    server = SimpleNamespace(state=state)
    VoxelForgeHandler(sock, (client_ip, 12345), server)  # type: ignore[arg-type]
    resp = sock.raw_response()
    head, _, resp_body = resp.partition(b"\r\n\r\n")
    status = int(head.decode("utf-8", errors="replace").splitlines()[0].split()[1])
    try:
        return status, json.loads(resp_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, resp_body


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (8, 8), (120, 180, 220, 255)).save(buf, format="PNG")
    return buf.getvalue()


def test_app_config_environment_separation(monkeypatch: pytest.MonkeyPatch) -> None:
    dev = AppConfig.for_environment("development")
    assert dev.env == "development"
    assert dev.expose_internals is True
    assert dev.diagnostic_endpoints is True
    assert dev.allow_codex_in_production is False

    test_cfg = AppConfig.for_environment("testing")
    assert test_cfg.env == "testing"
    assert test_cfg.provider_mode == "mock"
    assert test_cfg.expose_internals is True

    with pytest.raises(ValueError, match="VOXEL_FORGE_AUTH_SECRET"):
        AppConfig(
            env="production",
            debug=False,
            diagnostic_endpoints=False,
            expose_internals=False,
            provider_mode="api",
            auth_mode="bearer",
        )

    with pytest.raises(ValueError, match="codex"):
        AppConfig(
            env="production",
            debug=False,
            diagnostic_endpoints=False,
            expose_internals=False,
            provider_mode="codex",
            auth_mode="bearer",
            auth_secret="a-very-long-production-secret-key",
        )

    with pytest.raises(ValueError, match="expose_internals"):
        AppConfig(
            env="production",
            debug=False,
            diagnostic_endpoints=False,
            expose_internals=True,
            provider_mode="api",
            auth_mode="bearer",
            auth_secret="a-very-long-production-secret-key",
        )

    monkeypatch.setenv("VOXEL_FORGE_AUTH_SECRET", "prod-secret-value-at-least-16-chars")
    prod = AppConfig.for_environment("production")
    assert prod.env == "production"
    assert prod.auth_mode == "bearer"
    assert prod.expose_internals is False
    assert prod.diagnostic_endpoints is False
    assert prod.public_capabilities()["allow_provider_selection"] is False


def test_provider_factory_and_mock_provider(tmp_path: Path) -> None:
    prod_cfg = AppConfig(
        env="production",
        debug=False,
        diagnostic_endpoints=False,
        expose_internals=False,
        provider_mode="api",
        auth_mode="bearer",
        auth_secret="prod-secret-value-at-least-16-chars",
    )
    with pytest.raises(ValueError, match="codex"):
        create_provider("codex", app_config=prod_cfg)

    mock = create_provider("mock", app_config=AppConfig.for_environment("testing"))
    assert isinstance(mock, MockProvider)
    assert mock.backend == "mock"
    assert mock.billable is False

    concept_dir = tmp_path / "concept"
    receipt = mock.generate_concept("chunky voxel chest", concept_dir, {"art_profile": {}})
    assert (concept_dir / "concept.png").is_file()
    assert (concept_dir / "concept.json").is_file()
    assert receipt["provider"] == "mock"


def test_cost_breakdown_tracking() -> None:
    usage = Usage()
    limits = Limits(dollars=5.0, input_price=10.0, output_price=20.0)
    usage.record_actual(
        {"input_tokens": 1000, "output_tokens": 500, "total_tokens": 1500},
        limits=limits,
        billable=True,
        stage="submit_modeling_plan",
    )
    usage.record_actual(
        {"input_tokens": 400, "output_tokens": 200, "total_tokens": 600},
        limits=limits,
        billable=True,
        stage="evaluate_actual_geometry",
    )
    usage.record_compute_cost(render_usd=0.01, export_usd=0.005)
    assert isinstance(usage.cost_breakdown, CostBreakdown)
    # (1000*10 + 500*20) / 1e6 = 0.02
    assert usage.cost_breakdown.ai_reasoning_usd == pytest.approx(0.02)
    # (400*10 + 200*20) / 1e6 = 0.008
    assert usage.cost_breakdown.visual_evaluation_usd == pytest.approx(0.008)
    assert usage.cost_breakdown.rendering_compute_usd == pytest.approx(0.01)
    assert usage.cost_breakdown.export_processing_usd == pytest.approx(0.005)
    assert usage.cost_breakdown.total_usd == pytest.approx(0.043)


def test_security_auth_tenant_upload_rate_limit_and_sanitize() -> None:
    auth = SignedTokenAuthProvider("test-signing-secret-123456")
    with pytest.raises(PermissionError, match="authentication required"):
        auth.authenticate({})

    tok = auth.issue_token("user-1", "tenant-a", role="user")
    ctx = auth.authenticate({"Authorization": f"Bearer {tok}"})
    assert ctx.user_id == "user-1"
    assert ctx.tenant_id == "tenant-a"
    assert ctx.authenticated is True

    check_tenant_access({"tenant_id": "tenant-a"}, ctx)
    with pytest.raises(PermissionError, match="access denied"):
        check_tenant_access({"tenant_id": "tenant-b"}, ctx)

    limiter = RateLimiter(requests_per_minute=2)
    limiter.check("1.2.3.4")
    limiter.check("1.2.3.4")
    with pytest.raises(RuntimeError, match="rate limit"):
        limiter.check("1.2.3.4")

    with pytest.raises(ValueError, match="valid image"):
        validate_image_upload(b"not-an-image", "bad.png", max_bytes=1_000_000)

    png_bytes = _make_png_bytes()
    clean_name, validated = validate_image_upload(png_bytes, "ref.png", max_bytes=1_000_000)
    assert clean_name == "ref.png"
    assert validated == png_bytes

    sanitized = sanitize_error(
        RuntimeError("Failed at C:\\Users\\secret\\file.json"),
        debug=False,
    )
    assert "RuntimeError" not in sanitized
    sanitized_val = sanitize_error(
        ValueError("Bad file at C:\\Users\\secret\\file.json"),
        debug=False,
    )
    assert "Users" not in sanitized_val
    assert "[path]" in sanitized_val


def test_production_server_auth_isolation_and_endpoints(tmp_path: Path) -> None:
    outputs_dir = tmp_path / "outputs"
    session_dir = outputs_dir / "tenant-a-model"
    session_dir.mkdir(parents=True)
    model_path = session_dir / "model.voxel.json"
    create_model(model_path, "tenant-a-model")
    execute(
        model_path,
        [
            {"op": "create_component", "name": "Body"},
            {
                "op": "add",
                "component": "Body",
                "selection": {"kind": "box", "minimum": [0, 0, 0], "maximum": [8, 8, 8]},
            },
        ],
    )
    (session_dir / "session.json").write_text(
        json.dumps(
            {
                "id": "tenant-a-model",
                "prompt": "A voxel cube",
                "status": "completed",
                "tenant_id": "tenant-a",
                "owner_id": "user-a",
                "plan": {"summary": "secret engineering plan"},
                "evaluations": [{"overall_score": 9.0, "engineering_passed": True}],
                "provider_usage": {"calls": 2, "cost_usd": 0.12},
            }
        ),
        encoding="utf-8",
    )

    prod_cfg = AppConfig(
        env="production",
        debug=False,
        diagnostic_endpoints=False,
        expose_internals=False,
        provider_mode="api",
        auth_mode="bearer",
        auth_secret="prod-secret-value-at-least-16-chars",
        rate_limit_rpm=100,
    )
    state = ServerState(outputs_dir, app_config=prod_cfg)
    auth = SignedTokenAuthProvider(prod_cfg.auth_secret)
    token_a = auth.issue_token("user-a", "tenant-a")
    token_b = auth.issue_token("user-b", "tenant-b")

    # Public config is accessible without auth and reports production mode
    status, cfg_body = _dispatch(state, "GET", "/api/config")
    assert status == 200
    assert isinstance(cfg_body, dict)
    assert cfg_body["expose_internals"] is False
    assert cfg_body["auth_required"] is True

    # Protected endpoints require auth in production
    status, _ = _dispatch(state, "GET", "/api/sessions")
    assert status == 401

    # Diagnostics disabled in production
    status, _ = _dispatch(
        state, "GET", "/api/doctor", headers={"Authorization": f"Bearer {token_a}"}
    )
    assert status == 403

    # Tenant A can list and view sanitized session detail (no internal plan/usage/evals)
    status, detail = _dispatch(
        state,
        "GET",
        "/api/sessions/tenant-a-model",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert status == 200
    assert isinstance(detail, dict)
    assert detail["plan"] is None
    assert set(detail["session"].get("usage", {})) <= {"credits_consumed", "credits_estimated"}
    assert "evaluations" not in detail["session"]
    assert detail["session"]["stage_label"] == "Processing"

    # Internal files blocked in production
    status, _ = _dispatch(
        state,
        "GET",
        "/api/sessions/tenant-a-model/files/session.json",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert status == 403

    # Tenant B cannot access Tenant A's session
    status, _ = _dispatch(
        state,
        "GET",
        "/api/sessions/tenant-a-model",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert status == 403

    # Duplicate session creates an independent copy owned by Tenant A
    status, dup = _dispatch(
        state,
        "POST",
        "/api/sessions/tenant-a-model/duplicate",
        body=b"{}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert status == 201
    assert isinstance(dup, dict)
    assert (outputs_dir / dup["id"] / "model.voxel.json").is_file()

    # Upload validation & staging
    png_b64 = base64.b64encode(_make_png_bytes()).decode("ascii")
    status, uploaded = _dispatch(
        state,
        "POST",
        "/api/uploads",
        body=json.dumps({"filename": "ref.png", "data_base64": png_b64}).encode(),
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert status == 201
    assert isinstance(uploaded, dict)
    assert uploaded["upload_ref"].endswith(".png")


def test_job_manager_concurrency_lock_and_session_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs_dir = tmp_path / ".jobs"
    manager = JobManager(jobs_dir)

    class _DummyProcess:
        def __init__(self) -> None:
            self.stdout = io.StringIO("")
            self.terminated = False

        def poll(self):
            return -15 if self.terminated else None

        def terminate(self):
            self.terminated = True
            release.set()

        def wait(self, timeout=None):
            release.wait(timeout=2.0)
            return -15 if self.terminated else 0

        def kill(self):
            self.terminated = True
            release.set()

    # Keep dummy job running long enough to test concurrency lock and cancel
    import threading

    release = threading.Event()

    def _fake_popen(*args, **kwargs):
        return _DummyProcess()

    monkeypatch.setattr("voxel_forge.storage.local.subprocess.Popen", _fake_popen)
    try:
        job = manager.start(
            kind="generate",
            args=["generate", "--prompt", "chest"],
            cwd=tmp_path,
            session_dir="sess-1",
            tenant_id="local",
        )
        assert job.status == "running"

        with pytest.raises(JobConflictError):
            manager.start(
                kind="resume",
                args=["resume", "--session", "outputs/sess-1"],
                cwd=tmp_path,
                session_dir="sess-1",
                tenant_id="local",
            )

        assert manager.cancel(job.id) is True
        # Wait briefly for the background runner thread to finish updating status
        deadline = 0
        while job.status == "running" and deadline < 50:
            threading.Event().wait(0.02)
            deadline += 1
        assert job.status == "canceled"
    finally:
        release.set()

    # Orphan recovery marks leftover running jobs as interrupted
    orphan_path = jobs_dir / "orphan-job.json"
    orphan_path.write_text(
        json.dumps(
            {
                "id": "orphan-job",
                "session": "sess-orphan",
                "kind": "generate",
                "status": "running",
            }
        ),
        encoding="utf-8",
    )
    recovered = JobManager(jobs_dir)
    recovered_job = recovered.get("orphan-job")
    assert recovered_job is not None
    assert recovered_job.status == "interrupted"

    # Session cancellation flag
    store = LocalJsonSessionStore(tmp_path)
    (tmp_path / "sess-cancel").mkdir(parents=True)
    session_dir = store.session_dir("sess-cancel")
    assert session_dir is not None
    assert store.request_cancel("sess-cancel") is True
    assert (session_dir / ".cancel-requested").is_file()
    assert Session.is_cancel_requested(SimpleNamespace(state={}, directory=session_dir)) is True  # type: ignore[arg-type]


def test_billing_ledger_idempotency_and_inactive_stripe(tmp_path: Path) -> None:
    ledger = LocalLedgerBillingProvider(tmp_path / "ledger.jsonl")
    ledger.grant_credits("tenant-1", 100, "grant-1", note="starter grant")
    # Duplicate idempotency key does not double-grant
    ledger.grant_credits("tenant-1", 100, "grant-1", note="starter grant")
    assert ledger.get_balance("tenant-1") == 100

    ledger.reserve_credits("tenant-1", 40, "res-sess-1", session_id="sess-1")
    assert ledger.get_balance("tenant-1") == 60

    with pytest.raises(ValueError, match="insufficient"):
        ledger.reserve_credits("tenant-1", 80, "res-sess-2", session_id="sess-2")

    # Reconcile actual cost lower than reservation returns unused credits
    ledger.reconcile_credits("tenant-1", 40, 25, "rec-sess-1", session_id="sess-1")
    assert ledger.get_balance("tenant-1") == 75

    ledger.refund_credits("tenant-1", 25, "ref-sess-1", session_id="sess-1")
    assert ledger.get_balance("tenant-1") == 100

    stripe = StripeBillingAdapter(enabled=False)
    with pytest.raises(RuntimeError, match="disabled"):
        stripe.create_checkout_session("tenant-1", "pro")


def test_deterministic_overlap_repair_and_phase_timings(tmp_path: Path) -> None:
    from voxel_forge.core.commands import apply, command_adapter, sanitize_commands_for_apply
    from voxel_forge.core.grid import Project

    model = Project(name="overlap-test", shape=(16, 16, 16), palette=["#82BBA5"])
    base_cmds = command_adapter.validate_python(
        [
            {"op": "create_component", "name": "FinishingTrim"},
            {"op": "create_component", "name": "Chassis"},
            {
                "op": "add",
                "component": "FinishingTrim",
                "selection": {"kind": "box", "minimum": [2, 2, 2], "maximum": [6, 6, 6]},
            },
            {
                "op": "add",
                "component": "Chassis",
                "selection": {"kind": "box", "minimum": [8, 2, 2], "maximum": [12, 6, 6]},
            },
        ]
    )
    model = apply(model, base_cmds)

    # Default merge accepts self-overlap directly without rewriting commands
    patch_cmds = command_adapter.validate_python(
        [
            {
                "op": "add",
                "component": "FinishingTrim",
                "selection": {"kind": "box", "minimum": [4, 2, 2], "maximum": [8, 6, 6]},
            }
        ]
    )
    repaired_cmds, repaired_count = sanitize_commands_for_apply(model, patch_cmds)
    assert repaired_count == 0
    after = apply(model, repaired_cmds)
    assert len(after.components["FinishingTrim"].cells) > 0

    # Cross-component overlap against an unrelated component is still rejected
    cross_cmds = command_adapter.validate_python(
        [
            {
                "op": "add",
                "component": "FinishingTrim",
                "selection": {"kind": "box", "minimum": [8, 2, 2], "maximum": [10, 4, 4]},
            }
        ]
    )
    _, cross_repaired = sanitize_commands_for_apply(model, cross_cmds)
    assert cross_repaired == 0
    with pytest.raises(ValueError, match="overlap"):
        apply(model, cross_cmds)

    # Phase timing instrumentation
    usage = Usage()
    usage.record_phase_time("plan", 1.25)
    usage.record_phase_time("render", 2.5)
    usage.record_phase_time("render", 1.5)
    assert usage.phase_timings == {"plan": 1.25, "render": 4.0}


def test_codex_provider_persistent_session_resume_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from voxel_forge.agent.codex_provider import CodexProvider

    monkeypatch.setattr("voxel_forge.agent.codex_provider.codex_path", lambda: "codex")
    monkeypatch.setattr("voxel_forge.agent.codex_provider.discovered_models", lambda: [])

    calls: list[list[str]] = []

    def _fake_run(args, **kwargs):
        calls.append(list(args))
        out_idx = args.index("--output-last-message") + 1
        out_path = Path(args[out_idx])
        if "resume" in args and len(calls) == 3:
            # Simulate failed resume on 3rd call to test fallback
            return SimpleNamespace(returncode=1, stdout="", stderr="resume failed")
        out_path.write_text(json.dumps({"payload": json.dumps({"ok": True})}), encoding="utf-8")
        events = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "thr_abc123"}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "turn_id": "t1",
                        "usage": {
                            "input_tokens": 100,
                            "cached_input_tokens": 50,
                            "output_tokens": 20,
                        },
                    }
                ),
            ]
        )
        return SimpleNamespace(returncode=0, stdout=events, stderr="")

    monkeypatch.setattr("voxel_forge.agent.codex_provider.subprocess.run", _fake_run)
    provider = CodexProvider(persistent_session=True)

    assert provider.request("first", []) == {"ok": True}
    assert "resume" not in calls[0]
    assert "--ephemeral" not in calls[0]
    assert provider.last_thread_id == "thr_abc123"

    assert provider.request("second", []) == {"ok": True}
    assert calls[1][1:4] == ["exec", "resume", "thr_abc123"]

    # 3rd call attempts resume, fails, and falls back to fresh exec
    assert provider.request("third", []) == {"ok": True}
    assert calls[2][1:4] == ["exec", "resume", "thr_abc123"]
    assert "resume" not in calls[3]
