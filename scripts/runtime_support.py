#!/usr/bin/env python3
"""Shared runtime discovery helpers for the AIPerf cloud benchmark skill."""

from __future__ import annotations

import os
import platform
from pathlib import Path


RUNTIME_ENV = "AIPERF_SKILL_RUNTIME_DIR"


def default_runtime_dir() -> Path:
    """Return the user-scoped runtime shared by any harness on this machine."""
    override = os.environ.get(RUNTIME_ENV)
    if override:
        return Path(override).expanduser()
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "aiperf-cloud-benchmark"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "aiperf-cloud-benchmark"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data).expanduser() if xdg_data else Path.home() / ".local" / "share"
    return base / "aiperf-cloud-benchmark"


def aiperf_executable(project: Path) -> Path:
    if platform.system() == "Windows":
        return project / ".venv" / "Scripts" / "aiperf.exe"
    return project / ".venv" / "bin" / "aiperf"


def python_executable(project: Path) -> Path:
    if platform.system() == "Windows":
        return project / ".venv" / "Scripts" / "python.exe"
    return project / ".venv" / "bin" / "python"

