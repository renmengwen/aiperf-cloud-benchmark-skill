# Portable bootstrap

Use this mode when the user asks to install, initialize, set up, repair, or prepare the skill.

## Entrypoints

- Any platform with Python: `python scripts/bootstrap.py`
- Windows PowerShell: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/bootstrap.ps1`
- Linux or macOS: `sh scripts/bootstrap.sh`

The launchers resolve every path relative to their own location. Do not copy commands containing the original author's home directory.

## What it installs

The bootstrap reuses `uv` when available. Otherwise it downloads a pinned official `uv` binary, verifies its SHA-256 digest, and stores it in the shared user runtime. It then lets `uv` download a managed Python 3.11, creates an isolated `.venv`, installs the pinned official AIPerf source revision and all Python dependencies, and runs the local `chat`, `responses`, and `messages` self-test.

The default runtime is shared by all harnesses for the same OS user:

- Windows: `%LOCALAPPDATA%\aiperf-cloud-benchmark`
- macOS: `~/Library/Application Support/aiperf-cloud-benchmark`
- Linux: `${XDG_DATA_HOME:-~/.local/share}/aiperf-cloud-benchmark`

Set `AIPERF_SKILL_RUNTIME_DIR` or pass `--runtime-dir` to override it. The benchmark runner discovers this runtime automatically.

## Authorization and stopping conditions

A direct request to install or initialize this skill authorizes ordinary network downloads and writes inside the user-scoped runtime. It does not authorize administrator elevation, system package-manager changes, license acceptance on the user's behalf, cloud requests, credential discovery, or secret copying. Continue without asking through routine user-scoped downloads; stop and report the exact missing system prerequisite only if the isolated path cannot complete.

The harness must expose the skill files and permit at least one local process runner, user-directory writes, and HTTPS downloads. A text-only or policy-restricted harness cannot be made executable by skill contents alone.

Do not use `--skip-self-test` for a completed initialization unless the user explicitly requests an install-only diagnostic. Success requires `INITIALIZATION=PASS` and `runtime.json` with `self_test_passed: true`.
