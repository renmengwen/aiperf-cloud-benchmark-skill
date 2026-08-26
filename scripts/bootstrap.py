#!/usr/bin/env python3
"""Install and validate an isolated AIPerf runtime for this skill."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from runtime_support import aiperf_executable, default_runtime_dir, python_executable


SCRIPT_DIR = Path(__file__).resolve().parent
UV_VERSION = "0.12.5"
AIPERF_COMMIT = "c2889280a66fc85b44e9456fd7020874c73a44fc"
DEFAULT_AIPERF_SPEC = (
    "aiperf @ https://github.com/ai-dynamo/aiperf/archive/"
    f"{AIPERF_COMMIT}.zip"
)
UV_ASSETS = {
    ("Windows", "x86_64"): (
        "uv-x86_64-pc-windows-msvc.zip",
        "4c4d49d8738847d9b71ba319e49a5688c93eac0fe6204b1df24e98528dddf39a",
    ),
    ("Windows", "aarch64"): (
        "uv-aarch64-pc-windows-msvc.zip",
        "724279317fee6e5fa8ad1908e4eba2bbe764ef1ece5b3f4597927b62b1fe562a",
    ),
    ("Linux", "x86_64"): (
        "uv-x86_64-unknown-linux-gnu.tar.gz",
        "68a509da24b06b4223a1c0175fb5eb5bc79342b76cbeff0cfe51ac3f5b17b6b2",
    ),
    ("Linux", "aarch64"): (
        "uv-aarch64-unknown-linux-gnu.tar.gz",
        "9bf43b4d1a07665bf64d4c4e710930b382321a785e0eb10aac07f46471f86a31",
    ),
    ("Darwin", "x86_64"): (
        "uv-x86_64-apple-darwin.tar.gz",
        "b3b2137477cf96c9686ebfb71524614cec780c673fd73e59bce099aef02e70e8",
    ),
    ("Darwin", "aarch64"): (
        "uv-aarch64-apple-darwin.tar.gz",
        "5bb0e5fe008a773c3dbcb97ff79cd89e1241464fe9d2f986d52ad8f1b037bd62",
    ),
}


def configure_standard_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def normalized_machine() -> str:
    machine = platform.machine().lower()
    if machine in {"amd64", "x64"}:
        return "x86_64"
    if machine in {"arm64", "arm64e"}:
        return "aarch64"
    return machine


def run(command: list[str], env: dict[str, str], *, capture: bool = False) -> str:
    printable = " ".join(command)
    print(f"+ {printable}", flush=True)
    result = subprocess.run(
        command,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=capture,
        check=False,
    )
    if result.returncode != 0:
        if capture:
            if result.stdout:
                print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, end="", file=sys.stderr)
        raise RuntimeError(f"command failed with exit code {result.returncode}: {printable}")
    if capture:
        return (result.stdout or result.stderr).strip()
    return ""


def download_uv(runtime: Path) -> Path:
    key = (platform.system(), normalized_machine())
    if key not in UV_ASSETS:
        supported = ", ".join(f"{system}/{machine}" for system, machine in UV_ASSETS)
        raise RuntimeError(f"unsupported platform {key[0]}/{key[1]}; supported: {supported}")
    asset, expected_sha256 = UV_ASSETS[key]
    url = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/{asset}"
    bin_dir = runtime / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    destination = bin_dir / ("uv.exe" if platform.system() == "Windows" else "uv")
    with tempfile.TemporaryDirectory(prefix="aiperf-bootstrap-") as temporary:
        archive = Path(temporary) / asset
        print(f"Downloading verified uv {UV_VERSION} from {url}", flush=True)
        request = urllib.request.Request(url, headers={"User-Agent": "aiperf-cloud-benchmark-bootstrap"})
        with urllib.request.urlopen(request, timeout=120) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        actual_sha256 = hashlib.sha256(archive.read_bytes()).hexdigest()
        if actual_sha256 != expected_sha256:
            raise RuntimeError(
                f"uv archive checksum mismatch: expected {expected_sha256}, got {actual_sha256}"
            )
        extracted = Path(temporary) / "extracted"
        extracted.mkdir()
        selected: Path | None = None
        if asset.endswith(".zip"):
            with zipfile.ZipFile(archive) as bundle:
                members = [member for member in bundle.infolist() if Path(member.filename).name == "uv.exe"]
                if members:
                    selected = extracted / "uv.exe"
                    with bundle.open(members[0]) as source, selected.open("wb") as target:
                        shutil.copyfileobj(source, target)
        else:
            with tarfile.open(archive, "r:gz") as bundle:
                members = [member for member in bundle.getmembers() if member.isfile() and Path(member.name).name == "uv"]
                if members:
                    source = bundle.extractfile(members[0])
                    if source is not None:
                        selected = extracted / "uv"
                        with source, selected.open("wb") as target:
                            shutil.copyfileobj(source, target)
        if selected is None:
            raise RuntimeError("downloaded uv archive did not contain the uv executable")
        shutil.copy2(selected, destination)
    destination.chmod(destination.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return destination


def resolve_uv(args: argparse.Namespace, runtime: Path) -> Path:
    if args.uv:
        selected = args.uv.expanduser().resolve()
        if not selected.is_file():
            raise FileNotFoundError(f"uv executable does not exist: {selected}")
        return selected
    bundled = runtime / "bin" / ("uv.exe" if platform.system() == "Windows" else "uv")
    if bundled.is_file():
        return bundled
    on_path = shutil.which("uv")
    if on_path:
        return Path(on_path).resolve()
    return download_uv(runtime)


def installer_environment(runtime: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONUTF8": "1",
            "UV_CACHE_DIR": str(runtime / "cache"),
            "UV_PYTHON_INSTALL_DIR": str(runtime / "python"),
            "UV_PYTHON_DOWNLOADS": "automatic",
            "UV_NO_PROGRESS": "1",
        }
    )
    return env


def acquire_lock(runtime: Path, timeout: float = 600.0) -> Path:
    lock = runtime / ".bootstrap.lock"
    deadline = time.monotonic() + timeout
    while True:
        try:
            lock.mkdir(parents=False)
            (lock / "owner.json").write_text(
                json.dumps({"pid": os.getpid(), "started": time.time()}), encoding="utf-8"
            )
            return lock
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"another bootstrap still owns {lock}")
            time.sleep(1)


def write_manifest(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-dir", type=Path, default=default_runtime_dir())
    parser.add_argument("--uv", type=Path)
    parser.add_argument("--python-version", default="3.11")
    parser.add_argument("--aiperf-spec", default=os.environ.get("AIPERF_INSTALL_SPEC", DEFAULT_AIPERF_SPEC))
    parser.add_argument("--skip-self-test", action="store_true")
    parser.add_argument("--force-reinstall", action="store_true")
    return parser.parse_args()


def main() -> int:
    configure_standard_streams()
    args = parse_args()
    runtime = args.runtime_dir.expanduser().resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    uv = resolve_uv(args, runtime)
    env = installer_environment(runtime)
    lock = acquire_lock(runtime)
    manifest_path = runtime / "runtime.json"
    try:
        version = run([str(uv), "--version"], env, capture=True)
        print(f"Using {version}")
        venv = runtime / ".venv"
        previous = read_manifest(manifest_path)
        reusable = (
            not args.force_reinstall
            and python_executable(runtime).is_file()
            and aiperf_executable(runtime).is_file()
            and previous.get("aiperf_spec") == args.aiperf_spec
        )
        if reusable:
            print(f"Reusing initialized AIPerf environment at {venv}")
        else:
            run([str(uv), "python", "install", args.python_version], env)
        if args.force_reinstall and venv.exists():
            resolved_venv = venv.resolve()
            if resolved_venv.parent != runtime:
                raise RuntimeError(f"refusing to remove unexpected virtual environment: {resolved_venv}")
            shutil.rmtree(resolved_venv)
        if not python_executable(runtime).is_file():
            run([str(uv), "venv", "--python", args.python_version, str(venv)], env)
        if not reusable:
            run(
                [
                    str(uv),
                    "pip",
                    "install",
                    "--python",
                    str(python_executable(runtime)),
                    "--upgrade",
                    args.aiperf_spec,
                ],
                env,
            )
        if not aiperf_executable(runtime).is_file():
            raise RuntimeError("AIPerf installation completed without an aiperf executable")
        aiperf_version = run([str(aiperf_executable(runtime)), "--version"], env, capture=True)
        payload: dict[str, Any] = {
            "schema_version": "1.0",
            "initialized_at": previous.get("initialized_at")
            if reusable
            else datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "last_checked_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "runtime_dir": str(runtime),
            "python": str(python_executable(runtime)),
            "aiperf": str(aiperf_executable(runtime)),
            "aiperf_spec": args.aiperf_spec,
            "aiperf_version": aiperf_version,
            "uv": str(uv),
            "uv_version": version,
            "self_test_passed": False,
            "reused_existing_environment": reusable,
        }
        write_manifest(manifest_path, payload)
        if not args.skip_self_test:
            run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "self_test.py"),
                    "--aiperf-project",
                    str(runtime),
                ],
                env,
            )
            payload["self_test_passed"] = True
            payload["self_tested_at"] = datetime.now(timezone.utc).astimezone().isoformat(
                timespec="seconds"
            )
            write_manifest(manifest_path, payload)
        print(f"RUNTIME_DIR={runtime}")
        print(f"AIPERF_EXECUTABLE={aiperf_executable(runtime)}")
        print(f"MANIFEST={manifest_path}")
        print("INITIALIZATION=PASS")
        return 0
    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as error:
        print(f"INITIALIZATION=FAIL: {error}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(lock, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
