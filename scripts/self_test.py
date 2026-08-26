#!/usr/bin/env python3
"""Offline multi-endpoint regression test for the AIPerf cloud runner."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
RUNNER = SCRIPT_DIR / "run_benchmark.py"


class MockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: dict[str, int] = {}

    def add(self, path: str) -> None:
        with self.lock:
            self.requests[path] = self.requests.get(path, 0) + 1


STATE = MockState()


class EndpointHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _read_request(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            value = {}
        return value if isinstance(value, dict) else {}

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def _event(self, payload: dict[str, Any], event: str | None = None) -> None:
        if event:
            self.wfile.write(f"event: {event}\n".encode("utf-8"))
        self.wfile.write(
            f"data: {json.dumps(payload, separators=(',', ':'))}\n\n".encode(
                "utf-8"
            )
        )
        self.wfile.flush()

    @staticmethod
    def _max_tokens(request: dict[str, Any]) -> int:
        for key in ("max_completion_tokens", "max_output_tokens", "max_tokens"):
            value = request.get(key)
            if isinstance(value, int):
                return max(1, min(value, 8))
        return 4

    def do_POST(self) -> None:
        request = self._read_request()
        STATE.add(self.path)
        if self.path == "/v1/chat/completions":
            self._chat(request)
        elif self.path == "/v1/responses":
            self._responses(request)
        elif self.path == "/v1/messages":
            self._messages(request)
        else:
            self.send_error(404)

    def _chat(self, request: dict[str, Any]) -> None:
        model = str(request.get("model") or "self-test-model")
        count = self._max_tokens(request)
        request_id = f"chatcmpl-{uuid.uuid4().hex}"
        self._start_sse()
        for index in range(count):
            self._event(
                {
                    "id": request_id,
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "role": "assistant" if index == 0 else None,
                                "content": "token ",
                            },
                            "finish_reason": None,
                        }
                    ],
                }
            )
        self._event(
            {
                "id": request_id,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "length"}],
            }
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True

    def _responses(self, request: dict[str, Any]) -> None:
        model = str(request.get("model") or "self-test-model")
        count = self._max_tokens(request)
        request_id = f"resp_{uuid.uuid4().hex}"
        text = "token " * count
        self._start_sse()
        self._event(
            {
                "type": "response.created",
                "response": {
                    "id": request_id,
                    "object": "response",
                    "status": "in_progress",
                    "model": model,
                },
            },
            "response.created",
        )
        for _ in range(count):
            self._event(
                {
                    "type": "response.output_text.delta",
                    "item_id": "msg_0",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "token ",
                },
                "response.output_text.delta",
            )
        self._event(
            {
                "type": "response.output_text.done",
                "item_id": "msg_0",
                "output_index": 0,
                "content_index": 0,
                "text": text,
            },
            "response.output_text.done",
        )
        self._event(
            {
                "type": "response.completed",
                "response": {
                    "id": request_id,
                    "object": "response",
                    "status": "completed",
                    "model": model,
                    "output": [
                        {
                            "id": "msg_0",
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": text}],
                        }
                    ],
                    "usage": {
                        "input_tokens": 32,
                        "output_tokens": count,
                        "total_tokens": 32 + count,
                    },
                },
            },
            "response.completed",
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True

    def _messages(self, request: dict[str, Any]) -> None:
        model = str(request.get("model") or "self-test-model")
        count = self._max_tokens(request)
        request_id = f"msg_{uuid.uuid4().hex}"
        self._start_sse()
        self._event(
            {
                "type": "message_start",
                "message": {
                    "id": request_id,
                    "type": "message",
                    "role": "assistant",
                    "content": [],
                    "model": model,
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 32, "output_tokens": 1},
                },
            },
            "message_start",
        )
        self._event({"type": "ping"}, "ping")
        self._event(
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            "content_block_start",
        )
        for _ in range(count):
            self._event(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "token "},
                },
                "content_block_delta",
            )
        self._event(
            {"type": "content_block_stop", "index": 0}, "content_block_stop"
        )
        self._event(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "max_tokens", "stop_sequence": None},
                "usage": {"input_tokens": 32, "output_tokens": count},
            },
            "message_delta",
        )
        self._event({"type": "message_stop"}, "message_stop")
        self.close_connection = True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aiperf-project", type=Path)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--keep-artifacts", action="store_true")
    return parser.parse_args()


def run_case(
    args: argparse.Namespace,
    root: Path,
    base_url: str,
    name: str,
    endpoint_type: str,
    endpoint_path: str,
) -> tuple[bool, str]:
    command = [
        str(args.python),
        str(RUNNER),
        "--model",
        "self-test-model",
        "--base-url",
        base_url,
        "--endpoint-type",
        endpoint_type,
        "--endpoint-path",
        endpoint_path,
        "--streaming",
        "--requests",
        "2",
        "--concurrency",
        "1",
        "--isl",
        "32",
        "--osl",
        "4",
        "--tokenizer",
        "builtin",
        "--request-timeout",
        "10",
        "--process-timeout",
        "60",
        "--api-key-source",
        "none",
        "--api-key-origin",
        "other",
        "--output-root",
        str(root),
        "--run-name",
        name,
    ]
    if args.aiperf_project:
        command.extend(["--aiperf-project", str(args.aiperf_project.resolve())])
    env = os.environ.copy()
    env["AIPERF_DATASET_CONFIGURATION_TIMEOUT"] = "10"
    env["AIPERF_SERVICE_PROFILE_CONFIGURE_TIMEOUT"] = "10"
    result = subprocess.run(
        command,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=90,
    )
    metadata_path = root / name / "run-metadata.json"
    metadata: dict[str, Any] = {}
    if metadata_path.is_file():
        try:
            loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                metadata = loaded
        except (OSError, json.JSONDecodeError):
            pass
    validation = metadata.get("artifact_validation")
    valid = bool(isinstance(validation, dict) and validation.get("valid"))
    log_path = root / name / "logs" / "aiperf.log"
    startup_order_ok = False
    if log_path.is_file():
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        processor_at = log_text.find("Registered Record Processor")
        configuring_at = log_text.find("AIPerf System is CONFIGURING")
        startup_order_ok = 0 <= processor_at < configuring_at
    if result.returncode == 0 and valid and startup_order_ok:
        return True, f"{name}: PASS"
    diagnostic = (result.stdout + "\n" + result.stderr)[-4000:]
    return False, f"{name}: FAIL (exit={result.returncode})\n{diagnostic}"


def main() -> int:
    args = parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", 0), EndpointHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base_url = f"http://{host}:{port}/v1"
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if args.keep_artifacts:
        root = Path(tempfile.mkdtemp(prefix="aiperf-cloud-self-test-"))
    else:
        temporary = tempfile.TemporaryDirectory(prefix="aiperf-cloud-self-test-")
        root = Path(temporary.name)
    cases = (
        ("chat", "chat", "/chat/completions"),
        ("responses", "responses", "/responses"),
        ("messages", "messages", "/messages"),
    )
    try:
        outcomes = [
            run_case(args, root, base_url, name, endpoint_type, endpoint_path)
            for name, endpoint_type, endpoint_path in cases
        ]
        for _passed, message in outcomes:
            print(message)
        expected = {
            "/v1/chat/completions": 2,
            "/v1/responses": 2,
            "/v1/messages": 2,
        }
        if STATE.requests != expected:
            print(f"request coverage mismatch: expected {expected}, got {STATE.requests}")
            outcomes.append((False, "request coverage mismatch"))
        if args.keep_artifacts:
            print(f"ARTIFACTS={root}")
        return 0 if all(passed for passed, _message in outcomes) else 1
    finally:
        server.shutdown()
        server.server_close()
        if temporary is not None:
            temporary.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
