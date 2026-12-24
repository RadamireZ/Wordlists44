"""Small helpers shared by the other modules."""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import re
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger("wordlist44")


class W44Error(Exception):
    """Error shown to the user without a traceback."""


class CommandError(W44Error):
    pass


# git sets these for hooks and aliases: inherited, they would point our git commands at the caller's repo
_GIT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_SHALLOW_FILE", "GIT_PREFIX")


def run(cmd: list[str], cwd: Path | None = None, timeout: float | None = None,
        env: dict | None = None) -> str:
    """Run a command and return stdout; raise CommandError with stderr on failure."""
    full_env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION}
    full_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    if env:
        full_env.update(env)
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=full_env)
    except subprocess.TimeoutExpired as e:
        raise CommandError(f"timeout: {' '.join(cmd)}") from e
    except FileNotFoundError as e:
        raise CommandError(f"comando non trovato: {cmd[0]}") from e
    if p.returncode != 0:
        raise CommandError(f"{' '.join(cmd)}\n{p.stderr.strip()[-2000:]}")
    return p.stdout


class FileLock:
    """Exclusive advisory lock (fcntl), so parallel callers don't rebuild the same data."""

    def __init__(self, path: Path):
        self.path = path
        self._fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+")
        fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        self._fh.close()
        self._fh = None


def match_any(patterns: Iterable[str], rel: str) -> bool:
    """Glob match against the relative path or the basename. `*` also crosses '/'."""
    base = rel.rsplit("/", 1)[-1]
    for pat in patterns:
        if fnmatchcase(rel, pat) or fnmatchcase(base, pat):
            return True
    return False


_COUNT_RE = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*([kKmM]?)\s*$")


def parse_count(value: Any) -> int | None:
    """'5000', '5k', '1.5m', 5000 -> int. None/''/'none'/'all' -> None (no limit)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise W44Error(f"numero non valido: {value!r}")
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if s.lower() in ("", "none", "null", "all", "inf", "unlimited"):
        return None
    m = _COUNT_RE.match(s)
    if not m:
        raise W44Error(f"numero non valido: {value!r} (usa es. 5000, 5k, 1.5m)")
    n = float(m.group(1))
    mult = {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()]
    return round(n * mult)  # int() would turn 32.3k into 32299


def human_bytes(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{f:.1f} GB"


def sha1_json(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=2, default=str) + "\n")  # ASCII: file names may not be UTF-8
    os.replace(tmp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def count_lines(path: Path) -> int:
    n = 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            n += chunk.count(b"\n")
    return n


class BlockWriter:
    """Collect lines (bytes, newline included) and write them in large blocks.
    Per-call write() overhead can be several microseconds, which adds up to minutes
    over tens of millions of lines; one write per block avoids it."""

    def __init__(self, f, block_lines: int = 65536):
        self.f = f
        self.buf: list[bytes] = []
        self.limit = block_lines

    def add(self, line: bytes) -> None:
        self.buf.append(line)
        if len(self.buf) >= self.limit:
            self.flush()

    def flush(self) -> None:
        if self.buf:
            self.f.write(b"".join(self.buf))
            self.buf.clear()


def memory() -> tuple[int, int]:
    """Total memory and memory that programs can still take, in KB (0, 0 outside Linux)."""
    try:
        info = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
        return tuple(int(info[k].split()[0]) for k in ("MemTotal", "MemAvailable"))
    except (OSError, KeyError):
        return 0, 0


def sort_env() -> dict:
    """Byte-wise, locale-independent sorting for GNU sort."""
    return {"LC_ALL": "C"}
