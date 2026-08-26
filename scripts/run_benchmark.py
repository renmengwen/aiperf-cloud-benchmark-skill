#!/usr/bin/env python3
"""Run one sanitized AIPerf cloud benchmark and generate a Markdown report."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from runtime_support import default_runtime_dir


SCRIPT_DIR = Path(__file__).resolve().parent
SECRET_ENV = "AIPERF_TARGET_API_KEY"
FATAL_LOG_MARKERS = (
    "Dataset configuration not received after",
    "entered FAILED state and is being killed",
)


def configure_standard_streams() -> None:
    """Keep AIPerf's Unicode console output from crashing on Windows GBK pipes."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-.")
    return (cleaned or "model")[:80]


def sanitize_url(raw: str) -> str:
    split = urlsplit(raw)
    host = split.hostname or ""
    if split.port:
        host = f"{host}:{split.port}"
    return urlunsplit((split.scheme, host, split.path, "", ""))


def read_secret(args: argparse.Namespace) -> str:
    if args.api_key_source == "none":
        return ""
    if args.api_key_source == "prompt":
        value = getpass.getpass("API key (hidden): ")
    elif args.api_key_source == "env":
        value = os.environ.get(args.api_key_env, "")
        if not value:
            raise ValueError(f"environment variable {args.api_key_env!r} is empty or unset")
    else:
        if not args.api_key_file:
            raise ValueError("--api-key-file is required when --api-key-source=file")
        value = args.api_key_file.read_text(encoding="utf-8").strip()
    if not value and args.api_key_source != "none":
        raise ValueError("API key is empty")
    return value.strip()


def detect_aiperf(args: argparse.Namespace) -> tuple[list[str], Path | None]:
    if args.aiperf_executable:
        executable = args.aiperf_executable.expanduser().resolve()
        if not executable.is_file():
            raise FileNotFoundError(f"AIPerf executable does not exist: {executable}")
        if executable.suffix.lower() == ".py":
            return [sys.executable, str(executable)], executable.parent
        return [str(executable)], executable.parent
    candidates: list[Path] = []
    if args.aiperf_project:
        candidates.append(args.aiperf_project)
    env_project = os.environ.get("AIPERF_PROJECT_DIR")
    if env_project:
        candidates.append(Path(env_project))
    candidates.append(default_runtime_dir())
    current = Path.cwd().resolve()
    candidates.extend([current, *current.parents])
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        windows_exe = resolved / ".venv" / "Scripts" / "aiperf.exe"
        posix_exe = resolved / ".venv" / "bin" / "aiperf"
        if windows_exe.is_file():
            return [str(windows_exe)], resolved
        if posix_exe.is_file():
            return [str(posix_exe)], resolved
        if (resolved / "pyproject.toml").is_file() and shutil.which("uv"):
            return ["uv", "run", "--no-sync", "aiperf"], resolved
    executable = shutil.which("aiperf")
    if executable:
        return [executable], None
    raise FileNotFoundError(
        "AIPerf was not found. Set --aiperf-project or AIPERF_PROJECT_DIR, "
        "install aiperf on PATH, or run scripts/bootstrap.py to initialize the "
        "shared skill runtime."
    )


def build_config(args: argparse.Namespace, artifact_dir: Path) -> dict[str, Any]:
    endpoint: dict[str, Any] = {
        "url": args.base_url,
        "type": args.endpoint_type,
        "streaming": args.streaming,
        "timeout": args.request_timeout,
        "use_legacy_max_tokens": args.legacy_max_tokens,
        "use_server_token_count": args.use_server_token_count,
    }
    if args.api_key_source != "none":
        endpoint["api_key"] = "${AIPERF_TARGET_API_KEY}"
    if args.endpoint_path:
        endpoint["path"] = args.endpoint_path
    return {
        "schemaVersion": "2.0",
        "benchmark": {
            "model": args.model,
            "endpoint": endpoint,
            "dataset": {
                "type": "synthetic",
                "entries": max(args.requests, args.concurrency * 2),
                "prompts": {"isl": args.isl, "osl": args.osl},
            },
            "phases": {
                "type": "concurrency",
                "concurrency": args.concurrency,
                "requests": args.requests,
            },
            "artifacts": {"dir": str(artifact_dir)},
            "tokenizer": {"name": args.tokenizer},
            "gpuTelemetry": {"enabled": False},
            "serverMetrics": {"enabled": False},
            # AIPerf 0.13.0 otherwise spawns record processors only after the
            # dataset-configured PUB/SUB notification has already been emitted.
            # On Windows the late subscriber reliably misses that one-shot
            # notification, accepts inference records on its separate PULL
            # socket, then hangs until the dataset gate times out.  Pinning an
            # explicit count makes the controller require record processors to
            # register before configuration starts and removes the race.
            "runtime": {
                "ui": "none",
                "recordProcessors": args.record_processors,
            },
        },
    }


def redact(text: str, secret: str) -> str:
    output = text.replace(secret, "<redacted>") if secret else text
    output = re.sub(
        r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s'\"]+",
        r"\1<redacted>",
        output,
    )
    return re.sub(
        r"(?i)(--api-key\s+)(?:'[^']*'|\"[^\"]*\"|\S+)",
        r"\1<redacted>",
        output,
    )


def terminate_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return


def run_and_tee(
    command: list[str],
    cwd: Path | None,
    env: dict[str, str],
    log_path: Path,
    secret: str,
    timeout: float,
) -> tuple[int, bool, str | None]:
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=creationflags,
        start_new_session=os.name != "nt",
    )
    output_queue: queue.Queue[str | None] = queue.Queue()

    def reader() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            output_queue.put(line)
        output_queue.put(None)

    threading.Thread(target=reader, daemon=True).start()
    started = time.monotonic()
    timed_out = False
    fatal_reason: str | None = None
    reader_done = False
    with log_path.open("w", encoding="utf-8") as log:
        while process.poll() is None or not reader_done or not output_queue.empty():
            if process.poll() is None and time.monotonic() - started > timeout:
                timed_out = True
                message = f"\nRUNNER_TIMEOUT: process exceeded {timeout:.0f} seconds\n"
                print(message, end="", flush=True)
                log.write(message)
                terminate_tree(process)
            try:
                item = output_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                reader_done = True
                continue
            safe = redact(item, secret)
            print(safe, end="", flush=True)
            log.write(safe)
            if fatal_reason is None:
                marker = next((value for value in FATAL_LOG_MARKERS if value in safe), None)
                if marker is not None:
                    fatal_reason = marker
                    message = (
                        "RUNNER_FATAL: AIPerf reported an unrecoverable internal "
                        f"service failure ({marker}); terminating the process tree.\n"
                    )
                    print(message, end="", flush=True)
                    log.write(message)
                    terminate_tree(process)
        try:
            return process.wait(timeout=5), timed_out, fatal_reason
        except subprocess.TimeoutExpired:
            terminate_tree(process)
            return 124, True, fatal_reason


def detect_aiperf_version(
    prefix: list[str], cwd: Path | None, env: dict[str, str]
) -> str | None:
    try:
        result = subprocess.run(
            [*prefix, "--version"],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (result.stdout or result.stderr).strip()
    match = re.search(r"\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9._-]+)?", text)
    return match.group(0) if match else None


def validate_artifacts(artifact_dir: Path, expected_requests: int) -> dict[str, Any]:
    errors: list[str] = []
    summary_path = artifact_dir / "profile_export_aiperf.json"
    records_path = artifact_dir / "profile_export.jsonl"
    summary: dict[str, Any] = {}
    if summary_path.is_file():
        try:
            loaded = json.loads(summary_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                summary = loaded
        except (OSError, json.JSONDecodeError):
            pass
    if not summary:
        errors.append("missing or invalid profile_export_aiperf.json")

    def metric_avg(name: str) -> float | None:
        metric = summary.get(name)
        value = metric.get("avg") if isinstance(metric, dict) else None
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    request_count = metric_avg("request_count")
    error_rate = metric_avg("request_error_rate")
    if request_count is None:
        errors.append("summary does not contain request_count")
    elif int(request_count) != expected_requests:
        errors.append(
            f"request_count mismatch: expected {expected_requests}, got {request_count:g}"
        )
    if error_rate is None:
        errors.append("summary does not contain request_error_rate")
    elif error_rate != 0.0:
        errors.append(f"request_error_rate is {error_rate:g}%")

    record_lines = 0
    if records_path.is_file():
        try:
            with records_path.open("r", encoding="utf-8") as handle:
                record_lines = sum(1 for line in handle if line.strip())
        except OSError:
            pass
    if record_lines < expected_requests:
        errors.append(
            f"profile_export.jsonl has {record_lines} records; expected at least {expected_requests}"
        )
    return {
        "valid": not errors,
        "expected_requests": expected_requests,
        "summary_request_count": request_count,
        "request_error_rate": error_rate,
        "jsonl_records": record_lines,
        "errors": errors,
    }


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def scrub_artifacts(artifact_dir: Path, secret: str, raw_url: str) -> None:
    safe_url = sanitize_url(raw_url)
    text_suffixes = {".json", ".jsonl", ".csv", ".log", ".txt", ".md", ".yaml", ".yml"}
    for path in artifact_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in text_suffixes:
            continue
        try:
            original = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        cleaned = redact(original, secret)
        if raw_url:
            cleaned = cleaned.replace(raw_url, safe_url)
        if cleaned != original:
            path.write_text(cleaned, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--endpoint-type", default="chat")
    parser.add_argument("--endpoint-path")
    parser.add_argument("--streaming", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--isl", type=int, default=256)
    parser.add_argument("--osl", type=int, default=64)
    parser.add_argument("--tokenizer", default="builtin")
    parser.add_argument("--request-timeout", type=float, default=120.0)
    parser.add_argument("--process-timeout", type=float, default=900.0)
    parser.add_argument(
        "--record-processors",
        type=int,
        default=1,
        help=(
            "Explicit AIPerf record processor count. Keep this nonzero so record "
            "processors register before dataset configuration on multiprocessing runs."
        ),
    )
    parser.add_argument("--legacy-max-tokens", action="store_true")
    parser.add_argument("--use-server-token-count", action="store_true")
    parser.add_argument("--api-key-source", choices=("prompt", "env", "file", "none"), default="prompt")
    parser.add_argument("--api-key-origin", choices=("plaintext-chat", "environment", "file", "other"), default="other")
    parser.add_argument("--api-key-env", default="CLOUD_MODEL_API_KEY")
    parser.add_argument("--api-key-file", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--run-name")
    parser.add_argument("--aiperf-project", type=Path)
    parser.add_argument("--aiperf-executable", type=Path)
    args, args.extra_aiperf_args = parser.parse_known_args()
    for name in ("requests", "concurrency", "isl", "osl", "record_processors"):
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be greater than 0")
    if args.request_timeout <= 0 or args.process_timeout <= 0:
        parser.error("timeouts must be greater than 0")
    reserved_extra_args = (
        "--api-key",
        "--header",
        "--config",
        "-f",
        "--artifact-dir",
        "--output-artifact-dir",
        "--ui",
        "--ui-type",
        "--gpu-telemetry",
        "--no-gpu-telemetry",
        "--server-metrics",
        "--no-server-metrics",
        "--record-processor-service-count",
    )
    for item in args.extra_aiperf_args:
        if any(item == reserved or item.startswith(f"{reserved}=") for reserved in reserved_extra_args):
            parser.error(
                f"{item.split('=', 1)[0]} is managed by the runner and cannot be passed as an extra argument"
            )
    return args


def main() -> int:
    configure_standard_streams()
    args = parse_args()
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_name = args.run_name or f"{slugify(args.model)}-{timestamp}"
    output_root = args.output_root.expanduser().resolve()
    artifact_dir = output_root / run_name
    if artifact_dir.exists():
        raise FileExistsError(f"refusing to overwrite existing run: {artifact_dir}")
    artifact_dir.mkdir(parents=True)
    metadata_path = artifact_dir / "run-metadata.json"
    log_path = artifact_dir / "runner.log"
    report_path = artifact_dir / "aiperf-cloud-report.md"

    rotation_required = args.api_key_origin == "plaintext-chat"
    metadata: dict[str, Any] = {
        "schema_version": "1.0",
        "started_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "model": args.model,
        "base_url": sanitize_url(args.base_url),
        "api_key_origin": args.api_key_origin,
        "rotation_required": rotation_required,
        "conditions": {
            "endpoint_type": args.endpoint_type,
            "endpoint_path": args.endpoint_path,
            "streaming": args.streaming,
            "requests": args.requests,
            "concurrency": args.concurrency,
            "isl": args.isl,
            "osl": args.osl,
            "tokenizer": args.tokenizer,
            "request_timeout": args.request_timeout,
            "process_timeout": args.process_timeout,
            "record_processors": args.record_processors,
            "legacy_max_tokens": args.legacy_max_tokens,
            "use_server_token_count": args.use_server_token_count,
            "extra_aiperf_args": args.extra_aiperf_args,
        },
    }
    write_json(metadata_path, metadata)

    secret = ""
    exit_code = 1
    timed_out = False
    fatal_reason: str | None = None
    artifact_validation: dict[str, Any] | None = None
    started = time.monotonic()
    try:
        secret = read_secret(args)
        prefix, cwd = detect_aiperf(args)
        config = build_config(args, artifact_dir)
        child_env = os.environ.copy()
        child_env["PYTHONUTF8"] = "1"
        metadata["aiperf_version"] = detect_aiperf_version(prefix, cwd, child_env)
        metadata["aiperf_command_source"] = str(cwd) if cwd else prefix[0]
        write_json(metadata_path, metadata)
        if secret:
            child_env[SECRET_ENV] = secret
        with tempfile.TemporaryDirectory(prefix="aiperf-cloud-") as temp_dir:
            config_path = Path(temp_dir) / "benchmark.yaml"
            write_json(config_path, config)
            command = [*prefix, "profile", "--config", str(config_path), *args.extra_aiperf_args]
            exit_code, timed_out, fatal_reason = run_and_tee(
                command,
                cwd,
                child_env,
                log_path,
                secret,
                args.process_timeout,
            )
        artifact_validation = validate_artifacts(artifact_dir, args.requests)
        if exit_code == 0 and not artifact_validation["valid"]:
            exit_code = 1
            validation_message = "RUNNER_VALIDATION_ERROR: " + "; ".join(
                artifact_validation["errors"]
            )
            print(validation_message, file=sys.stderr)
            with log_path.open("a", encoding="utf-8") as log:
                log.write(validation_message + "\n")
    except (OSError, ValueError) as error:
        message = redact(f"RUNNER_ERROR: {error}\n", secret)
        print(message, end="", file=sys.stderr)
        log_path.write_text(message, encoding="utf-8")
        exit_code = 1
    finally:
        scrub_artifacts(artifact_dir, secret, args.base_url)

    metadata.update(
        {
            "finished_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "fatal_reason": fatal_reason,
            "artifact_validation": artifact_validation,
        }
    )
    write_json(metadata_path, metadata)
    report_command = [
        sys.executable,
        str(SCRIPT_DIR / "generate_report.py"),
        "--artifact-dir",
        str(artifact_dir),
        "--metadata",
        str(metadata_path),
        "--output",
        str(report_path),
    ]
    report_result = subprocess.run(report_command, check=False)
    scrub_artifacts(artifact_dir, secret, args.base_url)
    secret = ""
    print(f"ARTIFACT_DIR={artifact_dir}")
    print(f"REPORT_PATH={report_path}")
    if rotation_required:
        print("SECURITY_ACTION_REQUIRED=Rotate or revoke the plaintext-chat API key now.")
    if report_result.returncode != 0:
        return report_result.returncode
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
