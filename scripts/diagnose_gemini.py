"""Bounded standalone official-SDK diagnostics. No retries or asset generation."""

import concurrent.futures
import importlib.metadata
import json
import os
import socket
import ssl
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(".env", override=False)
OUT = Path("outputs/gemini-diagnostics")
OUT.mkdir(exist_ok=True)
models = ["gemini-3.8-flash", "gemini-3.1-flash-lite"]
reference = Path("outputs/autonomous-campus-tree/references/concept.png")
receipts = list(Path("outputs").glob("*223802*/requests/*.input.json"))
actual = json.loads(receipts[0].read_text()) if receipts else None
report = {
    "sdk": importlib.metadata.version("google-genai"),
    "endpoint": "https://generativelanguage.googleapis.com/v1beta",
    "timeout_ms": 20000,
    "attempts_per_case": 1,
    "proxy_variables_present": [
        k for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY") if os.environ.get(k)
    ],
    "results": [],
}
t = time.monotonic()
try:
    connection = socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=10)
    report["tcp_connect_seconds"] = time.monotonic() - t
    t = time.monotonic()
    with ssl.create_default_context().wrap_socket(
        connection, server_hostname="generativelanguage.googleapis.com"
    ):
        report["tls_handshake_seconds"] = time.monotonic() - t
except Exception as e:
    report["connection_error"] = type(e).__name__


def run(model, case):
    start = time.monotonic()
    row = {
        "model": model,
        "case": case,
        "retries": 0,
        "http_status": None,
        "first_response_seconds": None,
        "first_output_seconds": None,
        "tokens_per_second": None,
        "rate_limit_headers": None,
    }
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(
            api_version="v1beta", timeout=20000, retry_options=types.HttpRetryOptions(attempts=1)
        ),
    )
    config = {
        "max_output_tokens": 256,
        "thinking_config": {"thinking_level": "low"},
        "automatic_function_calling": {"disable": True},
    }
    contents = ["Reply with the word OK."]
    stream = case != "text"
    if case == "structured":
        config.update(
            response_mime_type="application/json",
            response_json_schema={
                "type": "object",
                "properties": {"ok": {"type": "boolean"}},
                "required": ["ok"],
            },
        )
        contents = ["Return ok=true."]
    if case in ("image", "modeling"):
        contents = [
            types.Part.from_bytes(data=reference.read_bytes(), mime_type="image/png"),
            "Describe the main silhouette in one sentence.",
        ]
    if case == "modeling" and actual:
        config["system_instruction"] = (
            actual["instructions"] + "\nSchema:\n" + json.dumps(actual["schema"])
        )
        config["max_output_tokens"] = 1024
        contents = [
            types.Part.from_bytes(data=reference.read_bytes(), mime_type="image/png"),
            json.dumps(actual["context"]),
        ]
        config["tools"] = [
            {
                "function_declarations": [
                    {
                        "name": "submit_modeling_plan",
                        "description": "Submit plan",
                        "parameters": {
                            "type": "object",
                            "properties": {"payload": {"type": "string"}},
                            "required": ["payload"],
                        },
                    }
                ]
            }
        ]
        config["tool_config"] = {
            "function_calling_config": {
                "mode": "ANY",
                "allowed_function_names": ["submit_modeling_plan"],
            }
        }
    try:
        responses = (
            client.models.generate_content_stream(model=model, contents=contents, config=config)
            if stream
            else [client.models.generate_content(model=model, contents=contents, config=config)]
        )
        chunks = 0
        for chunk in responses:
            now = time.monotonic() - start
            chunks += 1
            if row["first_response_seconds"] is None:
                row["first_response_seconds"] = now
            if chunk.text or chunk.function_calls:
                if row["first_output_seconds"] is None:
                    row["first_output_seconds"] = now
            if chunk.usage_metadata:
                row["usage"] = chunk.usage_metadata.model_dump(mode="json")
        row.update(http_status=200, chunks=chunks)
    except Exception as e:
        row.update(error_type=type(e).__name__, http_status=getattr(e, "code", None))
        row["error"] = str(e).replace(os.environ["GEMINI_API_KEY"], "[redacted]")[:600]
    finally:
        client.close()
    row["total_seconds"] = time.monotonic() - start
    output = row.get("usage", {}).get("candidates_token_count")
    if (
        output
        and row["first_output_seconds"] is not None
        and row["total_seconds"] - row["first_output_seconds"] >= 0.05
    ):
        row["tokens_per_second"] = output / max(
            0.001, row["total_seconds"] - row["first_output_seconds"]
        )
    print(json.dumps(row), flush=True)
    return row


with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    for case in ("text", "stream", "structured", "image", "modeling"):
        report["results"].extend(
            pool.map(lambda model, selected_case=case: run(model, selected_case), models)
        )
        (OUT / "sdk-results.json").write_text(json.dumps(report, indent=2))
