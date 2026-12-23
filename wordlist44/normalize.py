"""Read wordlist files of several formats and turn each entry into one canonical form."""
from __future__ import annotations

import csv
import gzip
import io
import re
import tarfile
import zlib
from pathlib import Path
from typing import Iterator

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://")


class BinaryFile(Exception):
    pass


# ------------------------------------------------------------------ stems

def stem_of(w: str) -> str | None:
    """index.php -> index, admin/login.jsp -> admin/login, index.%EXT% -> index.
    None when the last path segment has no extension (dotfiles like .env have none)."""
    if w.endswith(".%EXT%"):
        st = w[:-6].rstrip("/")
        return st if st and "%EXT%" not in st else None
    i = w.rfind("/")
    seg = w[i + 1:]
    if not seg or seg.startswith("."):
        return None
    j = seg.rfind(".")
    if j <= 0:
        return None
    ext = seg[j + 1:]
    if not (1 <= len(ext) <= 6 and ext.isascii() and ext.isalnum() and not ext.isdigit()):
        return None
    st = w[:i + 1 + j]
    return None if "%EXT%" in st else st


# ------------------------------------------------------------------ formats

_NIKTO_SLASHES = re.compile(r"/{2,}")


def _nikto_vars(path: str | None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if not path:
        return out
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("@") and not line.startswith("@@") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.split()
    return out


def _expand_macros(s: str, variables: dict[str, list[str]], names: list[str], limit: int = 500) -> list[str]:
    """Expand every @MACRO (longest name first) into all its values."""
    out: list[str] = []
    todo = [s]
    while todo and len(out) < limit:
        cur = todo.pop()
        i = cur.find("@")
        while i != -1:
            name = next((n for n in names if cur.startswith(n, i)), None)
            if name:
                for v in variables[name]:
                    todo.append(cur[:i] + v + cur[i + len(name):])
                break
            i = cur.find("@", i + 1)
        else:
            out.append(cur)
    return out


def _iter_nikto(text: str, opts: dict) -> Iterator[str]:
    """nikto db_tests: 4th CSV field is the URI, with @CGIDIRS-style macros and a query string."""
    variables = _nikto_vars(opts.get("variables"))
    names = sorted(variables, key=len, reverse=True)
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 4 or row[0].startswith("#"):
            continue
        for uri in _expand_macros(row[3], variables, names):
            yield _NIKTO_SLASHES.sub("/", uri.split("?", 1)[0])


_OA_KEY = re.compile(rb'"(/[^"\\\r\n]{0,300})"\s*:\s*\{')


def _is_template(seg: str) -> bool:
    return "{" in seg or "}" in seg or seg.startswith(":")


def _route(path: bytes) -> str | None:
    """OpenAPI path -> static part: /api/v1/users/{id} -> api/v1/users,
    /{tenant}/applications -> applications."""
    segs = [x for x in path.decode("utf-8", "replace").split("/") if x]
    for i, seg in enumerate(segs):
        if _is_template(seg):
            if i:
                return "/".join(segs[:i])
            j = i
            while j < len(segs) and _is_template(segs[j]):
                j += 1
            k = j
            while k < len(segs) and not _is_template(segs[k]):
                k += 1
            return "/".join(segs[j:k]) or None
    return "/".join(segs) or None


def _scan_openapi(f, chunk: int = 8 << 20) -> Iterator[str]:
    tail = b""
    while True:
        buf = f.read(chunk)
        if not buf:
            return
        data = tail + buf
        for m in _OA_KEY.finditer(data):
            r = _route(m.group(1))
            if r:
                yield r
        tail = data[-1024:]


def _iter_openapi(path: Path) -> Iterator[str]:
    """Swagger/OpenAPI JSON (also kiterunner route dumps), plain, .gz or inside a tar(.gz).
    Streamed: multi-GB dumps are never loaded or extracted."""
    name = path.name.lower()
    if name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(path, "r|" if name.endswith(".tar") else "r|gz") as tf:
            for m in tf:
                if m.isfile() and not Path(m.name).name.startswith("._"):
                    yield from _scan_openapi(tf.extractfile(m))
    elif name.endswith(".gz"):
        with gzip.open(path, "rb") as f:
            yield from _scan_openapi(f)
    else:
        with open(path, "rb") as f:
            yield from _scan_openapi(f)


_PARAM_RE = re.compile(r"[?&]*([^\s=&?{}]+)(?:[={]|$)")


def _iter_params(text: str) -> Iterator[str]:
    """Parameter names: ?id={payload}, debug=1, cmd{payload} and plain id -> id, debug, cmd, id.
    Lines that are not a single parameter (titles, sentences) are dropped."""
    for line in text.splitlines():
        m = _PARAM_RE.match(line.strip())
        if m:
            yield m.group(1)


def iter_raw(path: Path, opts: dict | None = None) -> Iterator[str]:
    """Raw entries of a file according to its format (before normalization)."""
    opts = opts or {}
    fmt = opts.get("format") or "lines"
    if fmt == "openapi":
        yield from _iter_openapi(path)
        return
    data = path.read_bytes()
    if b"\x00" in data[:8192]:
        raise BinaryFile()
    text = data.decode(opts.get("encoding") or "utf-8", "replace").removeprefix("\ufeff")  # BOM
    if fmt == "lines":
        yield from text.splitlines()
    elif fmt == "first-column":
        col = int(opts.get("column") or 1)
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= col:
                yield parts[col - 1]
    elif fmt == "csv":
        col = int(opts.get("column") or 1) - 1
        rows = csv.reader(io.StringIO(text))
        if opts.get("skip_header"):
            for row in rows:  # comment lines may come before the header
                if not (row and row[0].startswith("#")):
                    break
        for row in rows:
            if len(row) > col:
                yield row[col]
    elif fmt == "nikto":
        yield from _iter_nikto(text, opts)
    elif fmt == "params":
        yield from _iter_params(text)
    else:
        raise ValueError(f"format sconosciuto: {fmt}")


# ------------------------------------------------------------------ normalizer

class Normalizer:
    def __init__(self, ncfg: dict):
        self.comments = tuple(ncfg.get("comment_prefixes") or ())
        self.strip_scheme = bool(ncfg.get("strip_scheme", True))
        self.lower = bool(ncfg.get("lowercase", False))
        self.stems = bool(ncfg.get("stem_counts", True))

    def norm(self, s: str) -> str | None:
        s = s.strip()                                   # 1. trim
        if not s:
            return None
        if self.comments and s.startswith(self.comments):   # 2. comments
            return None
        if self.strip_scheme:                           # 3. http://host/x -> host/x
            m = _URL_RE.match(s)
            if m:
                s = s[m.end():]
        # TSV safety only: a TAB or a newline (multi-line CSV cell) would break the index format
        if not s or "\t" in s or "\n" in s:
            return None
        if self.lower:                                  # 11. lowercase (forced for subdomains)
            s = s.lower()
        return s

    def file_words(self, path: Path, opts: dict | None = None,
                   stems: bool | None = None) -> tuple[dict[str, int], int, str | None]:
        """Return ({word: first position}, raw entry count, error).
        With stems on, a file containing index.php also counts for index."""
        opts = opts or {}
        prefix = opts.get("prefix") or ""
        space_to = opts.get("space_to")
        seen: dict[str, int] = {}
        n = 0
        norm = self.norm
        try:
            for raw in iter_raw(Path(path), opts):
                n += 1
                if space_to is not None:
                    raw = " ".join(raw.split()).replace(" ", space_to)
                w = norm(raw)
                if w is None:
                    continue
                if prefix:
                    w = prefix + w
                if w not in seen:
                    seen[w] = len(seen)
        except BinaryFile:
            return {}, 0, "binary"
        except (OSError, ValueError, csv.Error, tarfile.TarError, zlib.error, EOFError) as e:
            return {}, n, f"{type(e).__name__}: {e}"
        if self.stems if stems is None else stems:
            for w, pos in list(seen.items()):
                st = stem_of(w)
                if st is not None and st not in seen:
                    st = norm(st)
                    if st is not None and st not in seen:
                        seen[st] = pos
        return seen, n, None
