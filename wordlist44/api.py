"""Python API: the same operations as the CLI, returning plain data and file paths.

    from wordlist44 import Wordlist44
    wl = Wordlist44()                               # or Wordlist44("/path/to/Wordlist44")
    wl.webdiscovery().files["easy"]                 # web content discovery
    wl.subdomains().files["easy"]                   # subdomain labels
    wl.passwords(sizes={"easy": 20000}).files["medium"]
    wl.parameter().files["easy"]                    # HTTP parameter names
    wl.username().files["easy"]                     # usernames
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from . import builder, indexer
from .config import (DEFAULT_MODE, MODES, TIER_NAMES, deep_merge, find_home, load_config,
                     load_sources, mode_cfg, tier_count)
from .sources import data_dir, is_fetched, source_root, source_state, update_sources
from .util import FileLock, W44Error, read_json


@dataclass
class BuildResult:
    manifest: dict

    @property
    def files(self) -> dict[str, Path]:
        return {t: Path(p) for t, p in self.manifest["files"].items()}

    @property
    def out_dir(self) -> Path:
        return Path(self.manifest["out_dir"])

    @property
    def cached(self) -> bool:
        return bool(self.manifest.get("cached"))

    def to_dict(self) -> dict:
        return dict(self.manifest)


class Wordlist44:
    def __init__(self, home: str | os.PathLike | None = None, config: dict | None = None):
        self.home = find_home(home)
        self.cfg = deep_merge(load_config(self.home), config or {})
        self.sources = load_sources(self.home, self.cfg)

    # ------------------------------------------------------------ helpers
    def _lock(self) -> FileLock:
        return FileLock(data_dir(self.home, self.cfg) / ".lock")

    def _cfg(self, mode: str) -> dict:
        return mode_cfg(self.cfg, mode)

    def _mode_sources(self, mode: str):
        return [s for s in self.sources if s.enabled and mode in s.modes]

    def _select(self, names: Iterable[str] | None, include_disabled: bool = False):
        if not names:
            return [s for s in self.sources if s.enabled or include_disabled]
        by_name = {s.name: s for s in self.sources}
        missing = [n for n in names if n not in by_name]
        if missing:
            raise W44Error(f"sorgenti sconosciute: {', '.join(missing)} (i nomi sono in `w44 stats --mode M`)")
        return [by_name[n] for n in names]

    def scores_path(self, mode: str = DEFAULT_MODE) -> Path:
        return indexer.scores_path(self.home, self._cfg(mode), mode)

    def modes(self) -> tuple[str, ...]:
        return MODES

    # ------------------------------------------------------------ operations
    def list_sources(self) -> list[dict]:
        out = []
        for s in self.sources:
            st = source_state(self.home, self.cfg, s)
            pins = dict.fromkeys(p.pin or s.pin for p in s.paths)
            out.append({
                "name": s.name, "type": s.type, "enabled": s.enabled, "priority": s.priority,
                "weight": s.weight, "pin": ",".join(filter(None, pins)) or None,
                "modes": list(s.modes),
                "description": s.description, "homepage": s.homepage or s.url,
                "path": str(source_root(self.home, self.cfg, s)), "fetched": is_fetched(self.home, self.cfg, s),
                "version": st.get("version"), "updated_at": st.get("updated_at"), "error": st.get("error"),
                "yaml": str(s.file),
            })
        return out

    def update(self, names: Iterable[str] | None = None, missing_only: bool = False,
               mode: str | None = None) -> list[dict]:
        """git clone/pull (or download) the sources so they are at their latest version.
        Download only: index() or build() count the frequencies again."""
        sel = self._select(names, include_disabled=bool(names))
        if mode:
            sel = [s for s in sel if mode in s.modes]
        if missing_only:
            sel = [s for s in sel if not is_fetched(self.home, self.cfg, s)]
        with self._lock():
            return update_sources(self.home, self.cfg, sel)

    def index(self, mode: str = DEFAULT_MODE, force: bool = False) -> dict:
        with self._lock():
            return indexer.build_index(self.home, self._cfg(mode), self.sources, mode, force=force)

    def _auto_update(self, mode: str, update: bool) -> None:
        enabled = self._mode_sources(mode)
        if not enabled:
            raise W44Error(f"nessuna sorgente attiva per il mode '{mode}' (vedi `w44 stats --mode {mode}`)")
        if update:
            update_sources(self.home, self.cfg, enabled)
        elif self.cfg["build"].get("auto_update_missing", True):
            missing = [s for s in enabled if s.type != "local" and not is_fetched(self.home, self.cfg, s)]
            if missing:
                update_sources(self.home, self.cfg, missing)

    def build(self, mode: str = DEFAULT_MODE, *, sizes: dict | None = None,
              min_scores: dict | None = None, out: str | os.PathLike | None = None,
              update: bool = False, force: bool = False) -> BuildResult:
        """Generate easy/medium/hard/impossible for one mode (aggregation only). Returns paths + stats.
        mode: webdiscovery (web paths) | subdomains (DNS labels) | passwords |
        parameter (HTTP parameter names) | username.
        sizes: {"easy": 3000, "medium": "20k", "hard": "300k"}  (impossible = the rest).
        min_scores: {"easy": 25}  (minimum score to enter a tier)."""
        if mode not in MODES:
            raise W44Error(f"mode '{mode}' non valido (usa: {', '.join(MODES)})")
        cfg = self._cfg(mode)
        opts = builder.BuildOptions(sizes=dict(sizes or {}), min_scores=dict(min_scores or {}),
                                    mode=mode, out=out, force=force)
        with self._lock():
            self._auto_update(mode, update)
            meta = indexer.build_index(self.home, cfg, self.sources, mode)
            return BuildResult(builder.build(self.home, cfg, self.sources, meta, opts))

    # convenience wrappers, one per mode
    def webdiscovery(self, **kw) -> BuildResult:
        return self.build(DEFAULT_MODE, **kw)

    def subdomains(self, **kw) -> BuildResult:
        return self.build("subdomains", **kw)

    def passwords(self, **kw) -> BuildResult:
        return self.build("passwords", **kw)

    def parameter(self, **kw) -> BuildResult:
        return self.build("parameter", **kw)

    def username(self, **kw) -> BuildResult:
        return self.build("username", **kw)

    def stats(self, mode: str = DEFAULT_MODE) -> dict:
        meta = read_json(indexer.meta_path(self.home, self._cfg(mode), mode))
        if not meta:
            raise W44Error(f"indice '{mode}' non ancora creato: esegui `w44 update --mode {mode}`")
        return meta

    def simulate_tiers(self, mode: str = DEFAULT_MODE, sizes: dict | None = None,
                       min_scores: dict | None = None) -> dict:
        """How the current index would split, without writing anything (pins/words excluded)."""
        meta = self.stats(mode)
        tiers = builder.resolve_tiers(self._cfg(mode),
                                      builder.BuildOptions(sizes=sizes or {}, min_scores=min_scores or {}))
        for t in TIER_NAMES[:3]:  # resolve 'N%' tiers against the corpus size
            tiers[t]["max_words"] = tier_count(tiers[t]["max_words"], meta["total_words"])
        out = {t: {"words": 0, "score_max": None, "score_min": None} for t in TIER_NAMES}
        cur = 0
        for score, count in meta["histogram"]:
            remaining = count
            while remaining:
                if cur < 3:
                    t = tiers[TIER_NAMES[cur]]
                    if t["min_score"] is not None and score < t["min_score"]:
                        cur += 1
                        continue
                    room = remaining if t["max_words"] is None else t["max_words"] - out[TIER_NAMES[cur]]["words"]
                    if room <= 0:
                        cur += 1
                        continue
                    take = min(room, remaining)
                else:
                    take = remaining
                o = out[TIER_NAMES[cur]]
                o["words"] += take
                o["score_max"] = score if o["score_max"] is None else o["score_max"]
                o["score_min"] = score
                remaining -= take
        return out


def build(**kwargs) -> BuildResult:
    """Shortcut: Wordlist44(home).build(...). Accepts home= as well."""
    home = kwargs.pop("home", None)
    return Wordlist44(home).build(**kwargs)
