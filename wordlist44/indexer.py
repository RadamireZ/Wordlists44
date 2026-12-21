"""Frequency index.

Every selected file votes once for each distinct word it contains (score += file weight).
Identical files are counted once; near-identical copies of the same list found in a
different repo (estimated Jaccard >= threshold) still contribute their words, but with
weight 0, so mirrored lists don't inflate the score.

Output: data/index/scores.tsv sorted by rank, columns:
    score  repos  minpos  word  files
"""
from __future__ import annotations

import hashlib
import heapq
import os
import shutil
import subprocess
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .config import DEFAULT_MODE, Source
from .normalize import Normalizer
from .sources import FileEntry, collect_files, data_dir, source_state
from .util import BlockWriter, W44Error, log, read_json, sha1_json, sort_env, write_json

INDEX_VERSION = 3
SKETCH_K = 128
MASK64 = (1 << 64) - 1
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


def fingerprint(cfg: dict, sources: list[Source], entries: list[FileEntry], mode: str = DEFAULT_MODE) -> str:
    return sha1_json({
        "v": INDEX_VERSION,
        "mode": mode,
        "normalize": cfg["normalize"],
        "scoring": cfg["scoring"],
        "sources": [(s.name, s.content_fingerprint()) for s in sources if s.enabled],
        "files": [(e.source, e.rel, e.size, e.mtime_ns, e.weight, e.opts, e.group) for e in entries],
    })


def is_current(home: Path, cfg: dict, sources: list[Source], mode: str = DEFAULT_MODE) -> bool:
    meta = read_json(meta_path(home, cfg, mode))
    if not meta or not scores_path(home, cfg, mode).is_file():
        return False
    entries, _ = gather(home, cfg, sources, mode)
    return meta.get("fingerprint") == fingerprint(cfg, sources, entries, mode)


def _process_file(args):
    """Normalize one file; write its words split into `parts` partitions (by word hash),
    so the partitions can be sorted and counted in parallel."""
    fid, path, ncfg, out_prefix, parts, opts = args
    words, nlines, err = Normalizer(ncfg).file_words(Path(path), opts)
    if err or not words:
        return {"fid": fid, "lines": nlines, "words": 0, "error": err, "parts": []}
    hashes = []
    bufs: list[list[str]] = [[] for _ in range(parts)]
    blake = hashlib.blake2b
    for w, i in words.items():
        h = int.from_bytes(blake(w.encode(), digest_size=8).digest(), "little")
        hashes.append(h)
        bufs[h % parts].append(f"{w}\t{fid}\t{i}\n")
    written = []
    for p, buf in enumerate(bufs):
        if buf:
            with open(f"{out_prefix}.{p}.tsv", "wb") as f:
                f.write("".join(buf).encode())
            written.append(p)
    return {"fid": fid, "lines": nlines, "words": len(words), "error": None, "parts": written,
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
    if mem.endswith("%"):
        return f"{max(1, int(float(mem[:-1]) / parts))}%"
    return mem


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
    for w in warns:
        log.warning(w)
    if not entries:
        raise W44Error(f"nessun file da indicizzare per il mode '{mode}': esegui prima `w44 update`")
    fp = fingerprint(cfg, sources, entries, mode)
    meta = read_json(meta_path(home, cfg, mode))
    if not force and meta and meta.get("fingerprint") == fp and scores_path(home, cfg, mode).is_file():
        log.info("indice '%s' già aggiornato (%s parole)", mode, f"{meta['total_words']:,}")
        return meta

    t0 = time.time()
    idir = index_dir(home, cfg, mode)
    tmp = idir / "tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    nw = workers(cfg)
    log.info("indicizzo %d file da %d sorgenti con %d processi...",
             len(entries), len({e.source for e in entries}), nw)

    parts = nw
    tasks = [(fid, str(e.path), cfg["normalize"], str(tmp / f"f{fid}"), parts, e.opts)
             for fid, e in enumerate(entries)]
    tasks.sort(key=lambda t: -entries[t[0]].size)  # big files first: better load balance
    results: dict[int, dict] = {}
    with ProcessPoolExecutor(max_workers=nw) as ex:
        for r in ex.map(_process_file, tasks, chunksize=1):
            results[r["fid"]] = r
    log.info("lettura file completata (%.0fs)", time.time() - t0)

    # --- duplicate detection (entries are already in source-priority order)
    sc = cfg["scoring"]
    thr = float(sc.get("near_duplicate_jaccard") or 0)
    min_words = int(sc.get("near_duplicate_min_words", 50))
    by_hash: dict[str, int] = {}
    kept: list[tuple[int, int, int, list[int]]] = []  # fid, src_idx, words, sketch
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
            continue
        if sc.get("dedupe_identical", True) and r["set_hash"] in by_hash:
            fm["status"] = "identical"
            fm["duplicate_of"] = entries[by_hash[r["set_hash"]]].source + ":" + entries[by_hash[r["set_hash"]]].rel
            continue
        by_hash[r["set_hash"]] = fid
        near = None
        if 0 < thr < 1 and r["words"] >= min_words:
            for kfid, ksrc, kwords, ksk in kept:
                if ksrc == e.src_idx:
                    continue
                lo, hi = sorted((r["words"], kwords))
                if lo / hi >= thr and _jaccard(r["sketch"], ksk) >= thr:
                    near = kfid
                    break
        weight = e.weight
        if near is not None:
            fm["status"] = "near-duplicate"
            fm["duplicate_of"] = entries[near].source + ":" + entries[near].rel
            weight = 0.0
        else:
            kept.append((fid, e.src_idx, r["words"], r["sketch"]))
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
    with ProcessPoolExecutor(max_workers=nw) as ex:
        for _p, n, h in ex.map(_aggregate_partition, jobs):
            total += n
            hist.update(h)
    log.info("conteggio completato (%.0fs)", time.time() - t1)

    log.info("unione delle partizioni (%s parole)...", f"{total:,}")
    env = {**os.environ, **sort_env()}
    final_tmp = idir / "scores.tsv.part"
    p2 = subprocess.run(["sort", "-m"] + RANK_KEYS + ["-T", str(tmp), "-o", str(final_tmp)]
                        + [j[5] for j in jobs], env=env, capture_output=True, text=True)
    if p2.returncode != 0:
        raise W44Error(f"sort (ranking) fallito: {p2.stderr}")
    os.replace(final_tmp, scores_path(home, cfg, mode))
    shutil.rmtree(tmp, ignore_errors=True)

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

    meta = {
        "version": INDEX_VERSION,
        "mode": mode,
        "fingerprint": fp,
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
        "warnings": warns,
    }
    write_json(meta_path(home, cfg, mode), meta)
    log.info("indice '%s' pronto: %s parole uniche da %d file in %.0fs",
             mode, f"{total:,}", meta["files"]["used"], meta["seconds"])
    return meta


def iter_scores(path: Path):
    """Yield (score, repos, minpos, word_bytes, files) in rank order."""
    with open(path, "rb") as f:
        for line in f:
            s, r, p, w, n = line.rstrip(b"\n").split(b"\t")
            yield float(s), int(r), int(p), w, int(n)
