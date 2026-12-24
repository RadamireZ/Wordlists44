"""Fetch sources (git clone/pull, HTTP downloads) and list the wordlist files they hold."""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import Source
from .util import W44Error, log, match_any, read_json, run, sha1_json, write_json


@dataclass
class FileEntry:
    source: str
    src_idx: int
    path: Path
    rel: str
    weight: float
    pin: str | None
    size: int
    mtime_ns: int
    opts: dict = None          # read options (format, column, encoding, prefix, variables)
    group: str = ""            # files with the same group vote once for a word (see `count`)


def data_dir(home: Path, cfg: dict) -> Path:
    p = Path(cfg["paths"]["data"]).expanduser()
    return p if p.is_absolute() else home / p


def source_root(home: Path, cfg: dict, src: Source) -> Path:
    if src.type == "local":
        r = Path(os.path.expanduser(str(src.root)))
        return r if r.is_absolute() else home / r
    return data_dir(home, cfg) / "sources" / src.name


def state_path(home: Path, cfg: dict, src: Source) -> Path:
    return data_dir(home, cfg) / "state" / f"{src.name}.json"


def source_state(home: Path, cfg: dict, src: Source) -> dict:
    return read_json(state_path(home, cfg, src), {}) or {}


def _fetch_settings(src: Source) -> str:
    """Hash of the YAML fields that decide what is downloaded."""
    if src.type == "git":
        return sha1_json([src.url, src.branch, sparse_patterns(src) if src.sparse else None])
    return sha1_json([src.indexes, src.index_format, src.files, src.include, src.exclude])


def is_fetched(home: Path, cfg: dict, src: Source) -> bool:
    """Downloaded, and with the settings the YAML has now (states without the hash are trusted)."""
    if not source_root(home, cfg, src).exists():  # never downloaded, or deleted by hand
        return False
    st = source_state(home, cfg, src)
    return src.type == "local" or (bool(st.get("version"))
                                   and st.get("settings") in (None, _fetch_settings(src)))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- git

def sparse_patterns(src: Source) -> list[str] | None:
    """Patterns for a (non-cone) sparse checkout: exactly the listed files/folders,
    so e.g. one file in a folder full of password lists doesn't pull the whole folder.
    None = whole repo."""
    if "sparse_paths" in src.raw:
        return ["/" + str(d).strip("/") for d in src.raw["sparse_paths"] or []]
    pats: set[str] = set()
    for p in src.paths:
        if not p.path:
            return None
        pats.add("/" + p.path)
        if p.variables:
            pats.add("/" + str(p.variables).strip("/"))
    return sorted(pats)


def update_git(home: Path, cfg: dict, src: Source) -> dict:
    root = source_root(home, cfg, src)
    timeout = cfg["git"]["timeout"]
    st = source_state(home, cfg, src)
    git = ["git", "-C", str(root)]
    if not (root / ".git").exists():
        if root.exists():
            shutil.rmtree(root)  # leftovers of an interrupted clone (our own data dir)
        root.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["git", "clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout"]
        if src.branch:
            cmd += ["--branch", src.branch]
        run(cmd + [src.url, str(root)], timeout=timeout)
    else:
        for lock in (root / ".git").rglob("*.lock"):  # left by a killed git (data/.lock: we are alone)
            lock.unlink()
        run(git + ["remote", "set-url", "origin", src.url])
    pats = sparse_patterns(src)
    if src.sparse and pats is not None:
        run(git + ["sparse-checkout", "set", "--no-cone", "--"] + pats, timeout=timeout)
    else:
        try:
            run(git + ["sparse-checkout", "disable"], timeout=timeout)
        except W44Error:
            pass
    ref = src.branch or "HEAD"
    run(git + ["fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", ref], timeout=timeout)
    run(git + ["reset", "--quiet", "--hard", "FETCH_HEAD"], timeout=timeout)
    commit = run(git + ["rev-parse", "HEAD"]).strip()
    date = run(git + ["log", "-1", "--format=%cI"]).strip()
    changed = commit != st.get("version")
    return {"version": commit, "commit_date": date, "changed": changed}


# ---------------------------------------------------------------- http

def _check_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise W44Error(f"URL non consentito: {url}")
    return url.replace("/./", "/")


def _safe_name(name: str) -> str:
    base = os.path.basename(str(name).strip())
    if base in ("", ".", "..") or base.startswith("."):
        raise W44Error(f"nome file non valido nell'indice: {name!r}")
    return base


_stop = threading.Event()  # set by Ctrl-C, which only reaches the main thread


def _pause(attempt: int) -> None:
    """Wait before a retry (1, 2, 4... seconds); give up after a Ctrl-C."""
    if _stop.wait(2 ** (attempt - 1) if attempt else 0):
        raise W44Error("interrotto")


def http_get_bytes(url: str, cfg: dict) -> bytes:
    url = _check_url(url)
    last = None
    for attempt in range(cfg["http"]["retries"]):
        _pause(attempt)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": cfg["http"]["user_agent"]})
            with urllib.request.urlopen(req, timeout=cfg["http"]["timeout"]) as r:
                return r.read()
        except (OSError, http.client.HTTPException) as e:
            last = e
    raise W44Error(f"download fallito {url}: {last}")


def download(url: str, dest: Path, prev: dict, cfg: dict) -> tuple[dict, bool]:
    """Conditional GET (ETag / Last-Modified): only re-download what changed."""
    url = _check_url(url)
    headers = {"User-Agent": cfg["http"]["user_agent"]}
    if dest.exists() and prev.get("url") == url:
        if prev.get("etag"):
            headers["If-None-Match"] = prev["etag"]
        if prev.get("last_modified"):
            headers["If-Modified-Since"] = prev["last_modified"]
    tmp = dest.with_name(dest.name + ".part")
    last = None
    for attempt in range(cfg["http"]["retries"]):
        _pause(attempt)
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=cfg["http"]["timeout"]) as r:
                with open(tmp, "wb") as f:
                    while chunk := r.read(1 << 16):
                        f.write(chunk)
                        if _stop.is_set():
                            raise W44Error("interrotto")
                    size = f.tell()
                if size != int(r.headers.get("Content-Length") or size):
                    raise OSError(f"interrotto a {size} byte su {r.headers['Content-Length']}")
                os.replace(tmp, dest)
                return ({"url": url, "etag": r.headers.get("ETag"),
                         "last_modified": r.headers.get("Last-Modified"),
                         "size": size}, True)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 304:
                return prev, False
            if e.code in (401, 403, 404, 410):
                raise W44Error(f"HTTP {e.code} per {url}") from e
            last = e
        except (OSError, http.client.HTTPException) as e:
            last = e
        finally:
            tmp.unlink(missing_ok=True)
    raise W44Error(f"download fallito {url}: {last}")


_HREF_RE = re.compile(r"""href=['"]([^'"]+)['"]""")


def parse_index(data: bytes, fmt: str) -> list[tuple[str, str]]:
    if fmt == "assetnote":
        doc = json.loads(data)
        rows = doc.get("data", doc) if isinstance(doc, dict) else doc
        out = []
        for row in rows:
            m = _HREF_RE.search(str(row.get("Download", "")))
            if m and row.get("Filename"):
                out.append((_safe_name(row["Filename"]), m.group(1)))
        return out
    if fmt == "urls":
        out = []
        for line in data.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                out.append((_safe_name(urllib.parse.urlsplit(line).path), line))
        return out
    raise W44Error(f"index_format sconosciuto: {fmt}")


def update_http(home: Path, cfg: dict, src: Source) -> dict:
    root = source_root(home, cfg, src)
    root.mkdir(parents=True, exist_ok=True)
    st = source_state(home, cfg, src)
    prev_files = st.get("files", {})
    wanted: dict[str, str] = {}
    if src.type == "http-index":
        for idx in src.indexes:
            for name, url in parse_index(http_get_bytes(idx, cfg), src.index_format):
                if match_any(src.include, name) and not match_any(src.exclude, name):
                    wanted[name] = url
    else:
        for f in src.files:
            url = f["url"] if isinstance(f, dict) else str(f)
            name = _safe_name(f.get("name") if isinstance(f, dict) and f.get("name")
                              else urllib.parse.urlsplit(url).path)
            if wanted.get(name, url) != url:
                raise W44Error(f"due file diversi si chiamano {name}: danne uno con 'name:'")
            wanted[name] = url
    if not wanted:
        raise W44Error("nessun file selezionato (controlla include/exclude)")

    def one(item):
        name, url = item
        try:
            return name, *download(url, root / name, prev_files.get(name, {}), cfg), None
        except W44Error as e:  # keep the other files, and the old copy of this one
            return name, prev_files.get(name), False, str(e)

    files, errors, changed = {}, [], False
    with ThreadPoolExecutor(max_workers=cfg["http"]["parallel"]) as ex:
        for name, meta, ch, err in ex.map(one, sorted(wanted.items())):
            if meta:
                files[name] = meta
            if err:
                errors.append(err)
            changed |= ch
    if _stop.is_set():  # a partial download must not look complete at the next run
        raise W44Error("interrotto")
    for p in root.iterdir():  # files that left the index (e.g. older dated releases)
        if p.is_file() and p.name not in wanted:
            p.unlink()
            changed = True
    error = f"{len(errors)} file su {len(wanted)} non scaricati: {errors[0]}" if errors else None
    if len(errors) == len(wanted):
        raise W44Error(error)
    version = sha1_json(sorted((n, m.get("etag") or m.get("last_modified") or m.get("size"))
                               for n, m in files.items()))
    return {"version": version, "files": files, "error": error,
            "changed": changed or version != st.get("version")}


# ---------------------------------------------------------------- update entry point

def update_source(home: Path, cfg: dict, src: Source) -> dict:
    t0 = time.time()
    res = {"name": src.name, "type": src.type, "ok": True}
    try:
        if src.type == "git":
            info = update_git(home, cfg, src)
        elif src.type in ("http-index", "http"):
            info = update_http(home, cfg, src)
        else:
            root = source_root(home, cfg, src)
            if not root.exists():
                raise W44Error(f"cartella locale non trovata: {root}")
            info = {"version": "local", "changed": False}
        res.update(info, ok=not info.get("error"))
        state = {k: v for k, v in info.items() if k != "changed"}
        state.update({"updated_at": _now(), "error": info.get("error"), "settings": _fetch_settings(src)})
        write_json(state_path(home, cfg, src), state)
    except Exception as e:  # keep going with the other sources
        res.update(ok=False, error=str(e).strip())
        st = source_state(home, cfg, src)
        st.update(error=str(e).strip(), failed_at=_now())
        write_json(state_path(home, cfg, src), st)
    res["seconds"] = round(time.time() - t0, 1)
    if res["ok"]:
        log.info("%-28s %s%s (%.0fs)", src.name, "aggiornata" if res.get("changed") else "già aggiornata",
                 f" @ {str(res.get('version'))[:10]}", res["seconds"])
    else:
        log.warning("%-28s ERRORE: %s", src.name, res["error"].splitlines()[-1] if res["error"] else "")
    return res


def update_sources(home: Path, cfg: dict, sources: list[Source]) -> list[dict]:
    workers = max(cfg["git"]["parallel"], 1)
    _stop.clear()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        try:
            futs = [ex.submit(update_source, home, cfg, s) for s in sources]
            while wait(futs, timeout=0.2).not_done:  # short waits: on a busy computer a Ctrl-C can reach
                pass                                 # another thread, but only this one can react to it
            return [f.result() for f in futs]
        except KeyboardInterrupt:
            _stop.set()  # or the downloads in progress would first get all their files
            ex.shutdown(wait=False, cancel_futures=True)
            raise


# ---------------------------------------------------------------- file discovery

def _walk(base: Path, recursive: bool) -> Iterator[tuple[str, str]]:
    """(path, path relative to base) of the files below base, skipping .git and linked folders."""
    cut = len(os.path.join(base, ""))
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d != ".git"] if recursive else []
        for f in files:
            if f != ".git":
                p = os.path.join(folder, f)
                yield p, p[cut:]


def collect_files(home: Path, cfg: dict, src: Source, src_idx: int) -> tuple[list[FileEntry], list[str]]:
    root = source_root(home, cfg, src)
    warns: list[str] = []
    if not root.exists():
        what = "cartella non trovata" if src.type == "local" else "non ancora scaricata (w44 update)"
        return [], [f"{src.name}: {what}: {root}"]
    gex = cfg["files"]["exclude"] or []
    max_size = int(float(cfg["files"]["max_size_mb"]) * 1024 * 1024)
    allow_links = src.type == "local"
    root_res = root.resolve()
    out: list[FileEntry] = []
    taken: set[str] = set()
    for spec in src.paths:
        base = root / spec.path if spec.path else root
        if not allow_links and not base.resolve().is_relative_to(root_res):
            continue  # a link that leaves the repo
        single = base.is_file()
        if single:
            cands = [(str(base), base.name)]
        elif base.is_dir():
            cands = sorted(_walk(base, spec.recursive), key=lambda c: c[1].split("/"))
        else:
            warns.append(f"{src.name}: percorso non trovato: {spec.path or '.'}")
            continue
        # files read with an explicit format, or named directly, skip the global excludes
        use_gex = spec.format == "lines" and not single
        opts = spec.read_options()
        if spec.variables:
            var = root / str(spec.variables).strip("/")
            opts["variables"] = str(var)
            if var.is_file():  # part of the fingerprint: new macros change the words
                opts["variables_mtime"] = var.stat().st_mtime_ns
        for p, rel in cands:
            if p in taken or (use_gex and match_any(gex, rel)) or not match_any(spec.include, rel) \
                    or match_any(spec.exclude, rel):
                continue
            if not allow_links and os.path.islink(p):
                continue
            try:
                st = os.stat(p)
            except OSError:  # broken link
                continue
            if not stat.S_ISREG(st.st_mode) or not st.st_size:
                continue
            if st.st_size > max_size:
                warns.append(f"{src.name}: {rel} saltato: supera files.max_size_mb")
                continue
            taken.add(p)
            if spec.count == "source":
                group = src.name
            elif spec.count == "folder":
                group = f"{src.name}:{spec.path}:{rel.split('/', 1)[0] if '/' in rel else ''}"
            else:
                group = f"{src.name}:{p}"
            out.append(FileEntry(
                source=src.name, src_idx=src_idx, path=Path(p),
                rel=spec.path if single else os.path.join(spec.path, rel),
                weight=spec.weight if spec.weight is not None else src.weight,
                pin=spec.pin or src.pin, size=st.st_size, mtime_ns=st.st_mtime_ns,
                opts=opts, group=group))
    if not out:
        warns.append(f"{src.name}: nessun file selezionato")
    return out, warns
