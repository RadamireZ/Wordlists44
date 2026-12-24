"""Read wordlist files of several formats and turn each entry into one canonical form."""
from __future__ import annotations

import csv
import gzip
import re
import tarfile
import zlib
from pathlib import Path
from typing import Iterable, Iterator

_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://")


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
        text = Path(path).read_text("utf-8", "surrogateescape")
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


def _iter_nikto(lines: Iterable[str], opts: dict) -> Iterator[str]:
    """nikto db_tests: 4th CSV field is the URI, with @CGIDIRS-style macros and a query string."""
    variables = _nikto_vars(opts.get("variables"))
    names = sorted(variables, key=len, reverse=True)
    for row in csv.reader(lines):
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
    segs = [x for x in path.decode("utf-8", "surrogateescape").split("/") if x]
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


def _iter_params(lines: Iterable[str]) -> Iterator[str]:
    """Parameter names: ?id={payload}, debug=1, cmd{payload} and plain id -> id, debug, cmd, id.
    Lines that are not a single parameter (titles, sentences) are dropped."""
    for line in lines:
        m = _PARAM_RE.match(line.strip())
        if m:
            yield m.group(1)


def iter_raw(path: Path, opts: dict | None = None) -> Iterator[str]:
    """Raw entries of a file according to its format (before normalization). Bytes that are not
    valid UTF-8 (e.g. Chinese paths in GBK) become surrogates: write the words with the same
    "surrogateescape" and the original bytes come back."""
    opts = opts or {}
    fmt = opts.get("format") or "lines"
    if fmt == "openapi":
        yield from _iter_openapi(path)
        return
    with open(path, "rb") as f:
        if any(b"\0" in chunk for chunk in iter(lambda: f.read(1 << 20), b"")):
            f.seek(0)
            dirty = [b"\0" in line for line in f]
            if sum(dirty) > len(dirty) / 10:  # a few dirty lines are not a binary file: norm drops them
                raise ValueError("binario o UTF-16, non testo UTF-8")
    # a line ends at \n, \r\n or \r only: str.splitlines() would also cut at \x0b, \x1c, \x85, \u2028...
    with open(path, encoding=opts.get("encoding") or "utf-8", errors="surrogateescape") as lines:
        if lines.read(1) != "\ufeff":  # BOM
            lines.seek(0)
        if fmt == "lines":
            yield from lines
        elif fmt == "first-column":
            col = int(opts.get("column") or 1)
            for line in lines:
                parts = line.split()
                if len(parts) >= col:
                    yield parts[col - 1]
        elif fmt == "csv":
            col = int(opts.get("column") or 1) - 1
            rows = csv.reader(lines)
            if opts.get("skip_header"):
                for row in rows:  # comment lines may come before the header
                    if not (row and row[0].startswith("#")):
                        break
            for row in rows:
                if len(row) > col:
                    yield row[col]
        elif fmt == "nikto":
            yield from _iter_nikto(lines, opts)
        elif fmt == "params":
            yield from _iter_params(lines)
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
        # TAB and newline (multi-line CSV cell) would break the index format; NUL is binary junk
        if not s or "\t" in s or "\n" in s or "\0" in s:
            return None
        if self.lower:                                  # 4. lowercase (forced for subdomains)
            s = s.lower()
        return s

    def file_words(self, path: Path, opts: dict | None = None,
                   stems: bool | None = None) -> tuple[dict[str, int], int, str | None]:
        """Return ({word: first position}, raw entry count, error).
        With stems on, a file containing index.php also counts for index."""
        opts = opts or {}
        prefix = opts.get("prefix") or ""
        space_to = opts.get("space_to")
        match = re.compile(opts["match"]) if opts.get("match") else None
        seen: dict[str, int] = {}
        n = 0
        norm = self.norm
        try:
            for raw in iter_raw(Path(path), opts):
                n += 1
                if match:                               # user:password -> password; or just a filter
                    m = match.search(raw.strip())
                    if not m:
                        continue
                    raw = (m[1] or "") if match.groups else raw
                if space_to is not None:
                    raw = " ".join(raw.split()).replace(" ", space_to)
                w = norm(raw)
                if w is None:
                    continue
                if prefix:
                    w = prefix + w
                if w not in seen:
                    seen[w] = len(seen)
        except (OSError, ValueError, csv.Error, tarfile.TarError, zlib.error, EOFError) as e:
            return {}, n, f"{type(e).__name__}: {e}"
        if self.stems if stems is None else stems:
            for w in list(seen):
                st = stem_of(w)
                if st is not None and st not in seen:
                    st = norm(st)
                    if st is not None and st not in seen:
                        seen[st] = seen[w]
        return seen, n, None
