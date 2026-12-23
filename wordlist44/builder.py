"""Split the ranked corpus into easy / medium / hard / impossible.

Aggregator only: no word generation. Every word comes from the mode's wordlists.
    - words follow the ranking: a tier takes words until it reaches max_words
      (or the score drops below min_score); impossible takes all the remaining words
    - words from pinned lists (pin: in a source YAML, e.g. the custom/ folders) are pulled
      up to their pin tier if they ranked lower; they are extra and don't use up max_words
Each word lands in exactly one tier, so the four files never overlap. dirsearch's %EXT%
placeholder words are dropped from the output (we never expand extensions).
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import DEFAULT_MODE, MODES, TIER_NAMES, Source, tier_count, validate_tiers
from .indexer import gather, scores_path
from .normalize import Normalizer
from .sources import FileEntry, source_state
from .util import BlockWriter, W44Error, count_lines, log, read_json, sha1_json, sort_env, write_json

BUILD_VERSION = 3


@dataclass
class BuildOptions:
    sizes: dict[str, object] = field(default_factory=dict)
    min_scores: dict[str, object] = field(default_factory=dict)
    mode: str = DEFAULT_MODE
    out: str | os.PathLike | None = None
    force: bool = False


def output_root(home: Path, cfg: dict) -> Path:
    p = Path(cfg["paths"]["output"]).expanduser()
    return p if p.is_absolute() else home / p


def _slug(mode: str = DEFAULT_MODE) -> str:
    s = mode if mode != DEFAULT_MODE else "base"
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)[:60]


def resolve_tiers(cfg: dict, opts: BuildOptions) -> dict:
    tiers = copy.deepcopy(cfg["tiers"])
    for name, v in (opts.sizes or {}).items():
        if name not in TIER_NAMES[:3]:
            raise W44Error(f"dimensione per tier non valido: {name} (impossible prende sempre il resto)")
        tiers.setdefault(name, {})["max_words"] = v
    for name, v in (opts.min_scores or {}).items():
        if name not in TIER_NAMES[:3]:
            raise W44Error(f"min_score per tier non valido: {name}")
        tiers.setdefault(name, {})["min_score"] = v
    validate_tiers(tiers)
    return tiers


def pinned_files(home: Path, cfg: dict, sources: list[Source], mode: str) -> list[FileEntry]:
    with_pin = [s for s in sources if s.pin or any(p.pin for p in s.paths)]
    return [e for e in gather(home, cfg, with_pin, mode)[0] if e.pin]


def load_pins(entries: list[FileEntry], nz: Normalizer) -> dict[bytes, int]:
    """{word: tier}; a word found in lists with different pins goes to the easiest tier."""
    pins: dict[bytes, int] = {}
    for e in entries:
        t = TIER_NAMES.index(e.pin)
        words, _, err = nz.file_words(e.path, e.opts, stems=False)  # only the words of the list
        if err:
            log.warning("%s:%s saltato: %s", e.source, e.rel, err)
        for w in words:
            b = w.encode("utf-8", "surrogateescape")
            if pins.get(b, 99) > t:
                pins[b] = t
    return pins


def _last_score(path: Path) -> float | None:
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - 65536))
        tail = f.read().rstrip(b"\n").rsplit(b"\n", 1)[-1]
    try:
        return float(tail.split(b"\t", 1)[0])
    except ValueError:
        return None


def _prune(out_root: Path, keep: int, current: Path) -> None:
    """Delete the oldest builds of the current mode, and those left without manifest by an
    interruption. Only <mode>-<hash> folders: anything else (--out) belongs to the user."""
    builds = []
    slug = current.name.rsplit("-", 1)[0]
    for d in out_root.iterdir():
        if d == current or not re.fullmatch(re.escape(slug) + "-[0-9a-f]{8}", d.name):
            continue
        if (d / "manifest.json").is_file():
            builds.append((d.stat().st_mtime, d))
        else:
            shutil.rmtree(d, ignore_errors=True)
    builds.sort(reverse=True)
    for _, d in builds[max(keep - 1, 0):]:
        shutil.rmtree(d, ignore_errors=True)


def _split(spath: Path, tiers: dict, pins: dict[bytes, int], tmp: Path) -> tuple[dict, list[Path]]:
    """Phase 1: assign each word to one tier (ranking + pins); returns the statistics and one file per tier."""
    stats = {t: {"words": 0, "natural": 0, "pinned": 0, "score_max": None, "score_min": None}
             for t in TIER_NAMES}
    base_paths = [tmp / f"{t}.base" for t in TIER_NAMES]
    base_files = [open(p, "wb") for p in base_paths]
    bases = [BlockWriter(f) for f in base_files]
    try:
        def put(t: int, wb: bytes, kind: str):
            bases[t].add(wb + b"\n")
            stats[TIER_NAMES[t]][kind] += 1
            stats[TIER_NAMES[t]]["words"] += 1

        max_w = [tiers[t]["max_words"] for t in TIER_NAMES[:3]]
        min_s = [tiers[t]["min_score"] for t in TIER_NAMES[:3]]
        natural = [0, 0, 0, 0]
        cur = 0
        pins_seen: set[bytes] = set()
        imp = stats["impossible"]

        def place(score: float, wb: bytes) -> None:
            p = pins.get(wb) if pins else None
            if p is not None:
                pins_seen.add(wb)
                if p < cur:
                    put(p, wb, "pinned")
                    return
            natural[cur] += 1
            st = stats[TIER_NAMES[cur]]
            if st["score_max"] is None:
                st["score_max"] = score
            st["score_min"] = score
            put(cur, wb, "natural")

        # easy/medium/hard (a few hundred thousand lines) in Python ...
        offset = None
        with open(spath, "rb") as f:
            while line := f.readline():
                s_, _r, _p, wb, _n = line[:-1].split(b"\t")
                if b"%EXT%" in wb:  # not written in the output: must not use up a place in the tier
                    continue
                score = float(s_)
                while cur < 3 and ((max_w[cur] is not None and natural[cur] >= max_w[cur])
                                   or (min_s[cur] is not None and score < min_s[cur])):
                    cur += 1
                if cur == 3:
                    imp["score_max"] = score
                    place(score, wb)
                    offset = f.tell()
                    break
                place(score, wb)
        # ... everything else goes to impossible: stream the word column with cut (C speed)
        if offset is not None:
            imp["score_min"] = _last_score(spath)
            bases[3].flush()
            base_files[3].flush()
            with open(spath, "rb") as rf:
                rf.seek(offset)
                if not pins:
                    if subprocess.run(["cut", "-f4"], stdin=rf, stdout=base_files[3]).returncode:
                        raise W44Error("cut fallito")
                else:
                    proc = subprocess.Popen(["cut", "-f4"], stdin=rf, stdout=subprocess.PIPE)
                    out3 = bases[3]
                    for w in proc.stdout:
                        k = w[:-1]
                        p = pins.get(k)
                        if p is not None:
                            pins_seen.add(k)
                            if p < 3:
                                put(p, k, "pinned")
                                continue
                        out3.add(w)
                    proc.stdout.close()
                    if proc.wait() != 0:
                        raise W44Error("cut fallito")
        for wb, p in pins.items():  # pinned words the index doesn't have
            if wb not in pins_seen:
                put(p, wb, "pinned")
    finally:
        for bw, f in zip(bases, base_files):
            bw.flush()
            f.close()
    imp["words"] = count_lines(base_paths[3])
    imp["natural"] = imp["words"] - imp["pinned"]
    return stats, base_paths


def build(home: Path, cfg: dict, sources: list[Source], meta: dict, opts: BuildOptions) -> dict:
    t0 = time.time()
    bmode = opts.mode
    if bmode not in MODES:
        raise W44Error(f"mode '{bmode}' non valido (usa: {', '.join(MODES)})")
    tiers = resolve_tiers(cfg, opts)
    for t in TIER_NAMES[:3]:  # resolve 'N%' tiers against the corpus size
        tiers[t]["max_words"] = tier_count(tiers[t]["max_words"], meta["total_words"])
    enabled = [s for s in sources if s.enabled and bmode in s.modes]
    pinned = pinned_files(home, cfg, enabled, bmode)
    spath = scores_path(home, cfg, bmode)
    key = sha1_json({
        "v": BUILD_VERSION, "index": meta["fingerprint"], "tiers": tiers, "build_mode": bmode,
        "pins": [(e.source, e.rel, e.pin, e.size, e.mtime_ns, e.opts) for e in pinned],
        "normalize": cfg["normalize"],
    })
    out_root = output_root(home, cfg)
    out_dir = Path(opts.out).expanduser() if opts.out else out_root / f"{_slug(bmode)}-{key[:8]}"
    out_dir = out_dir if out_dir.is_absolute() else (Path.cwd() / out_dir)
    mpath = out_dir / "manifest.json"
    old = read_json(mpath)
    if (not opts.force and old and old.get("key") == key
            and all(Path(p).is_file() for p in old.get("files", {}).values())):
        log.info("build già presente: %s", out_dir)
        old["cached"] = True
        if not opts.out:
            _link_latest(out_root, out_dir)
        return old

    log.info("preparazione build...")
    pins = load_pins(pinned, Normalizer(cfg["normalize"]))
    if pins:
        log.info("liste pinnate: %s parole", f"{len(pins):,}")

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / ".w44-tmp"  # --out may be a folder of the user: never touch a .tmp of theirs
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        stats, base_paths = _split(spath, tiers, pins, tmp)
        log.info("tier assegnati (%.0fs)", time.time() - t0)
        # phase 2: write the files (drop dirsearch %EXT% placeholder words)
        mpath.unlink(missing_ok=True)  # if interrupted from here on, old and new files are mixed
        files: dict[str, str] = {}
        env = {**os.environ, **sort_env()}
        for t, base in zip(TIER_NAMES, base_paths):
            final = out_dir / f"{t}.txt"
            part = tmp / final.name
            with open(part, "wb") as out:
                r = subprocess.run(["grep", "-avF", "%EXT%", str(base)], stdout=out, env=env)
            if r.returncode > 1:
                raise W44Error("grep fallito")
            os.replace(part, final)
            log.info("%s scritto (%.0fs)", final.name, time.time() - t0)
            stats[t]["lines"] = count_lines(final)
            stats[t]["bytes"] = final.stat().st_size
            files[t] = str(final)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    manifest = {
        "key": key,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seconds": round(time.time() - t0, 1),
        "out_dir": str(out_dir),
        "files": files,
        "tiers": stats,
        "params": {
            "mode": bmode,
            "tiers": {t: tiers[t] for t in TIER_NAMES[:3]},
        },
        "index": {"fingerprint": meta["fingerprint"], "created_at": meta["created_at"],
                  "total_words": meta["total_words"]},
        "sources": {s.name: source_state(home, cfg, s).get("version") for s in enabled},
        "cached": False,
    }
    write_json(mpath, manifest)
    if not opts.out:
        _link_latest(out_root, out_dir)
        _prune(out_root, int(cfg["build"].get("keep_builds", 5)), out_dir)
    log.info("build completata in %.0fs: %s", manifest["seconds"], out_dir)
    return manifest


def _link_latest(out_root: Path, out_dir: Path) -> None:
    try:
        link = out_root / "latest"
        tmp = out_root / ".latest.tmp"
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        tmp.symlink_to(out_dir.name)
        os.replace(tmp, link)
    except OSError:
        pass
