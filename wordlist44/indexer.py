"""Frequency index.

Every selected file votes once for each distinct word it contains (score += file weight).
Identical files are counted once; near-identical copies of the same list found in a
different repo (estimated Jaccard >= threshold) still contribute their words, but with
weight 0, so mirrored lists don't inflate the score.
Pinned lists with weight 0 (the custom/ folders) stay out: the builder places their words, so
editing them never means counting everything again.

Output: data/index/<mode>/scores.tsv sorted by rank, columns:
    score  repos  minpos  word  files
"""
from __future__ import annotations

import ctypes
import hashlib
import heapq
import multiprocessing
import os
import re
import shutil
import signal
import subprocess
import time
from array import array
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .config import DEFAULT_MODE, Source
from .normalize import Normalizer
from .sources import FileEntry, collect_files, data_dir, source_state
from .util import BlockWriter, W44Error, log, memory, read_json, sha1_json, sort_env, write_json

INDEX_VERSION = 5
SKETCH_K = 128
MASK64 = (1 << 64) - 1
READ_MEMORY = 16  # reading a list takes up to 16 times its size (10 million passwords: 93 MB -> 1.3 GB)
# rank: score desc, number of repos desc, best position asc, word (bytes) asc
RANK_KEYS = ["-t", "\t", "-k1,1nr", "-k2,2nr", "-k3,3n", "-k4,4"]


def index_dir(home: Path, cfg: dict, mode: str = DEFAULT_MODE) -> Path:
    return data_dir(home, cfg) / "index" / mode


def scores_path(home: Path, cfg: dict, mode: str = DEFAULT_MODE) -> Path:
    return index_dir(home, cfg, mode) / "scores.tsv"


def meta_path(home: Path, cfg: dict, mode: str = DEFAULT_MODE) -> Path:
    return index_dir(home, cfg, mode) / "meta.json"


def workers(cfg: dict) -> int:
    w = int(cfg["index"].get("workers") or 0)
    return w if w > 0 else max(1, min(8, os.cpu_count() or 1))


def gather(home: Path, cfg: dict, sources: list[Source],
           mode: str = DEFAULT_MODE) -> tuple[list[FileEntry], list[str]]:
    """Files of the enabled sources that belong to `mode`."""
    entries, warns = [], []
    for idx, src in enumerate(sources):
        if not src.enabled or mode not in src.modes:
            continue
        e, w = collect_files(home, cfg, src, idx)
        entries.extend(e)
        warns.extend(w)
    return entries, warns


def fingerprint(cfg: dict, entries: list[FileEntry]) -> str:
    return sha1_json({
        "v": INDEX_VERSION,
        "normalize": cfg["normalize"],
        "scoring": cfg["scoring"],
        "files": [(e.source, e.rel, e.size, e.mtime_ns, e.weight, e.opts, e.group) for e in entries],
    })


_room = None  # in the workers: bytes still free for reading lists, shared by all of them


def _start_worker(room=None) -> None:
    """Workers inherit data/.lock: if w44 is killed they must go too, or the next w44 waits forever."""
    global _room
    _room = room
    prctl = getattr(ctypes.CDLL(None), "prctl", None)  # Linux only
    if prctl:
        prctl(1, signal.SIGKILL)  # 1 = PR_SET_PDEATHSIG


def _pool(cfg: dict, room: int = 0) -> ProcessPoolExecutor:
    # fork: the default of Python 3.14 (forkserver) runs the caller's script again in every worker,
    # and a script without `if __name__ == "__main__"` would then wait forever for data/.lock
    ctx = multiprocessing.get_context("fork")
    return ProcessPoolExecutor(max_workers=workers(cfg), mp_context=ctx,
                               initializer=_start_worker, initargs=(ctx.Value("q", room),))


def _process_file(task):
    """Read one file as soon as it fits in the memory left by the other workers: the biggest
    lists come first, and 8 of them together can take more than the computer has."""
    need, args = task
    while True:
        with _room.get_lock():
            if _room.value >= need:
                _room.value -= need
                break
        time.sleep(0.1)
    try:
        return _read_file(args)
    finally:
        with _room.get_lock():
            _room.value += need


def _read_file(args):
    """Normalize one file; write its words split into `parts` partitions (by word hash),
    so the partitions can be sorted and counted in parallel."""
    fid, path, ncfg, out_prefix, parts, opts = args
    words, nlines, err = Normalizer(ncfg).file_words(Path(path), opts)
    if err or not words:
        return {"fid": fid, "lines": nlines, "words": 0, "error": err, "parts": []}
    hashes = array("Q")
    outs: dict[int, BlockWriter] = {}
    blake = hashlib.blake2b
    for word, i in words.items():
        w = word.encode("utf-8", "surrogateescape")
        h = int.from_bytes(blake(w, digest_size=8).digest(), "little")
        hashes.append(h)
        p = h % parts
        if p not in outs:
            outs[p] = BlockWriter(open(f"{out_prefix}.{p}.tsv", "wb"), 4096)
        outs[p].add(b"%s\t%d\t%d\n" % (w, fid, i))
    for out in outs.values():
        out.flush()
        out.f.close()
    return {"fid": fid, "lines": nlines, "words": len(words), "error": None, "parts": list(outs),
            "set_hash": f"{sum(hashes) & MASK64:016x}-{len(hashes)}",
            "sketch": heapq.nsmallest(SKETCH_K, hashes)}


def _aggregate_partition(args):
    """sort one partition by word and sum the votes of each word."""
    p, inputs, weights, src_of, group_of, out_path, mem, tmpdir = args
    flist = Path(tmpdir) / f"inputs.{p}.lst"
    flist.write_bytes(b"\0".join(s.encode() for s in inputs) + b"\0")
    env = {**os.environ, **sort_env()}
    proc = subprocess.Popen(["sort", "-t", "\t", "-k1,1", "-S", mem, "--parallel=2", "-T", tmpdir,
                             "--files0-from", str(flist)], stdout=subprocess.PIPE, env=env)
    hist: Counter = Counter()
    total = 0
    with open(out_path, "wb") as fh:
        out = BlockWriter(fh)
        cur = None
        score = 0.0
        nfiles = 0
        repos: set = set()
        minpos = 0
        for line in proc.stdout:
            w, f, ps = line.rstrip(b"\n").split(b"\t")
            fid = int(f)
            pos = int(ps)
            if w != cur:
                if cur is not None:
                    out.add(b"%s\t%d\t%d\t%s\t%d\n" % (_fmt_score(score), len(repos), minpos, cur, nfiles))
                    hist[score] += 1
                    total += 1
                cur, score, nfiles, repos, minpos = w, 0.0, 0, set(), pos
                groups = set()
            wt = weights[fid]
            if wt > 0:
                g = group_of[fid]
                if g not in groups:
                    groups.add(g)
                    score += wt
                    nfiles += 1
                repos.add(src_of[fid])
            if pos < minpos:
                minpos = pos
        if cur is not None:
            out.add(b"%s\t%d\t%d\t%s\t%d\n" % (_fmt_score(score), len(repos), minpos, cur, nfiles))
            hist[score] += 1
            total += 1
        out.flush()
    proc.stdout.close()
    if proc.wait() != 0:
        raise W44Error(f"sort (partizione {p}) fallito")
    # rank this partition now, so the final step is only a merge
    r = subprocess.run(["sort"] + RANK_KEYS + ["-S", mem, "--parallel=2", "-T", tmpdir,
                        "-o", out_path, out_path], env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise W44Error(f"sort (ranking partizione {p}) fallito: {r.stderr}")
    return p, total, dict(hist)


def _split_memory(mem: str, parts: int) -> str:
    """Share index.sort_memory (25%, 4G, 512M...) among the parallel sorts.
    A percentage never takes more than half of the memory that is free now."""
    m = re.fullmatch(r"([0-9.]+)([%KMGT]?)", mem.strip().upper())
    if not m:
        raise W44Error(f"index.sort_memory non valido: {mem!r} (usa es. 25%, 4G, 512M)")
    n, unit = float(m[1]) / parts, m[2]
    if unit == "%":
        total, free = memory()
        if not total:
            return f"{max(1, int(n))}%"
        n, unit = min(total * n / 100, free / 2 / parts), "K"
    return f"{max(1024, int(n * 1024 ** 'KMGT'.index(unit or 'K')))}K"


def _jaccard(a: list[int], b: list[int]) -> float:
    """Bottom-k estimate of the Jaccard similarity of two files."""
    sa, sb = set(a), set(b)
    union = heapq.nsmallest(SKETCH_K, sa | sb)
    if not union:
        return 0.0
    return sum(1 for h in union if h in sa and h in sb) / len(union)


def _fmt_score(s: float) -> bytes:
    return b"%d" % s if float(s).is_integer() else b"%.4f" % s


def build_index(home: Path, cfg: dict, sources: list[Source], mode: str = DEFAULT_MODE,
                force: bool = False) -> dict:
    """Rebuild the mode's scores.tsv if the inputs changed. Caller should hold the data lock.
    `cfg` must already carry the per-mode overrides (see config.mode_cfg)."""
    entries, warns = gather(home, cfg, sources, mode)
    entries = [e for e in entries if e.weight or not e.pin]
    for w in warns:
        log.warning(w)
    if not entries:
        raise W44Error(f"nessun file da indicizzare per il mode '{mode}': esegui prima `w44 update`")
    fp = fingerprint(cfg, entries)
    meta = read_json(meta_path(home, cfg, mode))
    if not force and meta and meta.get("fingerprint") == fp and scores_path(home, cfg, mode).is_file():
        log.info("indice '%s' già aggiornato (%s parole)", mode, f"{meta['total_words']:,}")
        return meta

    tmp = index_dir(home, cfg, mode) / "tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        meta = {"fingerprint": fp, "warnings": warns, **_count(home, cfg, sources, mode, entries, tmp)}
    finally:  # several GB: don't leave them behind after an error or Ctrl-C
        shutil.rmtree(tmp, ignore_errors=True)
    write_json(meta_path(home, cfg, mode), meta)
    log.info("indice '%s' pronto: %s parole uniche da %d file in %.0fs",
             mode, f"{meta['total_words']:,}", meta["files"]["used"], meta["seconds"])
    return meta


def _count(home: Path, cfg: dict, sources: list[Source], mode: str, entries: list[FileEntry],
           tmp: Path) -> dict:
    """Read all the files, sum the votes, write scores.tsv; returns the statistics."""
    t0 = time.time()
    parts = workers(cfg)
    log.info("indicizzo %d file da %d sorgenti con %d processi...",
             len(entries), len({e.source for e in entries}), parts)

    room = int((memory()[1] << 10 or 1 << 62) * 0.6)  # bytes; not known outside Linux: no limit
    tasks = [(min(e.size * READ_MEMORY, room),
              (fid, str(e.path), cfg["normalize"], str(tmp / f"f{fid}"), parts, e.opts))
             for fid, e in enumerate(entries)]
    tasks.sort(key=lambda t: -entries[t[1][0]].size)  # big files first: better load balance
    results: dict[int, dict] = {}
    with _pool(cfg, room) as ex:
        for r in ex.map(_process_file, tasks, chunksize=1):
            results[r["fid"]] = r
    log.info("lettura file completata (%.0fs)", time.time() - t0)

    # --- duplicate detection (entries are already in source-priority order)
    sc = cfg["scoring"]
    thr = float(sc.get("near_duplicate_jaccard") or 0)
    min_words = int(sc.get("near_duplicate_min_words", 50))
    by_hash: dict[str, int] = {}
    # two sketches that agree for `thr` have at least one of their first `head` hashes in common:
    # only those files are compared, not every pair (minutes, with 20,000 lists)
    head = int((1 - thr) * SKETCH_K) + 1
    kept: dict[int, list[int]] = {}  # hash -> files that have it among the first ones
    weights = [0.0] * len(entries)
    src_of = [0] * len(entries)
    inputs: list[list[str]] = [[] for _ in range(parts)]
    files_meta = []
    for fid, e in enumerate(entries):
        r = results[fid]
        fm = {"fid": fid, "source": e.source, "file": e.rel, "lines": r["lines"],
              "words": r["words"], "weight": e.weight, "status": "used"}
        files_meta.append(fm)
        if r["error"] or not r["words"]:
            fm["status"] = f"skipped ({r['error'] or 'vuoto'})"
            if r["error"]:
                log.warning("%s:%s saltato: %s", e.source, e.rel, r["error"])
            continue
        if sc.get("dedupe_identical", True) and r["set_hash"] in by_hash:
            fm["status"] = "identical"
            fm["duplicate_of"] = entries[by_hash[r["set_hash"]]].source + ":" + entries[by_hash[r["set_hash"]]].rel
            for p in r["parts"]:  # not needed: half of the disk space, for webdiscovery
                (tmp / f"f{fid}.{p}.tsv").unlink()
            continue
        by_hash[r["set_hash"]] = fid
        near = None
        if 0 < thr < 1 and r["words"] >= min_words:
            for kfid in sorted({k for h in r["sketch"][:head] for k in kept.get(h, ())}):
                if src_of[kfid] == e.src_idx:
                    continue
                lo, hi = sorted((r["words"], results[kfid]["words"]))
                if lo / hi >= thr and _jaccard(r["sketch"], results[kfid]["sketch"]) >= thr:
                    near = kfid
                    break
        weight = e.weight
        if near is not None:
            fm["status"] = "near-duplicate"
            fm["duplicate_of"] = entries[near].source + ":" + entries[near].rel
            weight = 0.0
        else:
            for h in r["sketch"][:head]:
                kept.setdefault(h, []).append(fid)
        weights[fid] = weight
        src_of[fid] = e.src_idx
        for p in r["parts"]:
            inputs[p].append(str(tmp / f"f{fid}.{p}.tsv"))
    if not any(inputs):
        raise W44Error("nessuna parola valida trovata nei file selezionati")

    # --- per partition (in parallel): external sort by word + streaming aggregation
    t1 = time.time()
    log.info("conteggio frequenze (%d partizioni in parallelo)...", parts)
    mem = str(cfg["index"].get("sort_memory", "25%"))
    part_mem = _split_memory(mem, parts)
    gid: dict[str, int] = {}
    group_of = [gid.setdefault(e.group or str(i), len(gid)) for i, e in enumerate(entries)]
    jobs = [(p, inputs[p], weights, src_of, group_of, str(tmp / f"agg.{p}.tsv"), part_mem, str(tmp))
            for p in range(parts) if inputs[p]]
    hist: Counter = Counter()
    total = 0
    with _pool(cfg) as ex:
        for _p, n, h in ex.map(_aggregate_partition, jobs):
            total += n
            hist.update(h)
    log.info("conteggio completato (%.0fs)", time.time() - t1)

    log.info("unione delle partizioni (%s parole)...", f"{total:,}")
    env = {**os.environ, **sort_env()}
    final_tmp = tmp / "scores.tsv"
    p2 = subprocess.run(["sort", "-m"] + RANK_KEYS + ["-T", str(tmp), "-o", str(final_tmp)]
                        + [j[5] for j in jobs], env=env, capture_output=True, text=True)
    if p2.returncode != 0:
        raise W44Error(f"sort (ranking) fallito: {p2.stderr}")
    meta_path(home, cfg, mode).unlink(missing_ok=True)  # if interrupted here, the old one would not match
    os.replace(final_tmp, scores_path(home, cfg, mode))

    per_src: dict[str, dict] = {}
    for fm in files_meta:
        s = per_src.setdefault(fm["source"], {"files": 0, "used": 0, "identical": 0,
                                              "near_duplicate": 0, "words": 0})
        s["files"] += 1
        s["words"] += fm["words"]
        if fm["status"] == "used":
            s["used"] += 1
        elif fm["status"] == "identical":
            s["identical"] += 1
        elif fm["status"] == "near-duplicate":
            s["near_duplicate"] += 1
    for src in sources:
        if src.name in per_src:
            st = source_state(home, cfg, src)
            per_src[src.name]["version"] = st.get("version")
            per_src[src.name]["updated_at"] = st.get("updated_at")

    return {
        "version": INDEX_VERSION,
        "mode": mode,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seconds": round(time.time() - t0, 1),
        "total_words": total,
        "files": {"total": len(entries),
                  "used": sum(1 for f in files_meta if f["status"] == "used"),
                  "identical": sum(1 for f in files_meta if f["status"] == "identical"),
                  "near_duplicate": sum(1 for f in files_meta if f["status"] == "near-duplicate")},
        "histogram": [[s, c] for s, c in sorted(hist.items(), reverse=True)],
        "sources": per_src,
        "file_list": files_meta,
    }
