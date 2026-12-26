"""Configuration: config.yaml (global settings) and sources/*.yaml (one per repo)."""
from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .util import W44Error, parse_count

TIER_NAMES = ("easy", "medium", "hard", "impossible")
PIN_TIERS = TIER_NAMES[:3]
SOURCE_TYPES = ("git", "http-index", "http", "local")
# gobuster-style modes: each generates its own kind of list from its own sources + index
MODES = ("webdiscovery", "subdomains", "passwords", "parameter", "username")
DEFAULT_MODE = "webdiscovery"

DEFAULTS: dict[str, Any] = {
    "paths": {
        "data": "data",
        "output": "output",
        "sources": "sources",
    },
    "tiers": {
        "easy": {"max_words": "0.1%", "min_score": None},
        "medium": {"max_words": "1.9%", "min_score": None},
        "hard": {"max_words": "38%", "min_score": None},
        "impossible": {},
    },
    "scoring": {
        "dedupe_identical": True,
        "near_duplicate_jaccard": 0.9,
        "near_duplicate_min_words": 50,
    },
    "files": {
        "exclude": [
            ".git/*", "*.md", "*.json", "*.yml", "*.yaml", "*.py", "*.pl", "*.sh", "*.go",
            "*.rb", "*.js", "*.php", "*.html", "*.css", "*.csv", "*.xml", "*.toml",
            "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.ico", "*.pdf",
            "*.zip", "*.7z", "*.gz", "*.tgz", "*.tar", "*.rar", "*.bz2", "*.xz",
            "LICENSE*", "LICENCE*", "Licence*", "README*", "ReadMe*", "CHANGELOG*",
            ".DS_Store", ".gitignore", ".gitattributes", ".gitkeep",
        ],
        "max_size_mb": 1024,
    },
    "normalize": {
        "comment_prefixes": ["#"],   # righe che iniziano così vengono ignorate
        "strip_scheme": True,        # http://host/x -> host/x (toglie lo schema, tiene il resto)
        "lowercase": False,          # true = tutto minuscolo (forzato in subdomains)
        "stem_counts": True,         # index.php conta anche per index
    },
    # per-mode overrides (anything here replaces the global value for that mode only)
    "modes": {
        "webdiscovery": {},
        "subdomains": {
            "tiers": {"easy": {"max_words": "0.1%"}, "medium": {"max_words": "1.4%"},
                      "hard": {"max_words": "13.5%"}, "impossible": {}},
            # DNS is case-insensitive: force lowercase so no SHOP/Acme/ACME variants;
            # "ns.example.org" is not a file with an extension
            "normalize": {"lowercase": True, "stem_counts": False},
        },
        "passwords": {
            "tiers": {"easy": {"max_words": "0.1%"}, "medium": {"max_words": "1.9%"},
                      "hard": {"max_words": "48%"}, "impossible": {}},
            # passwords are rarely re-typed as paths: keep them verbatim ("#1love" is a password)
            "normalize": {"comment_prefixes": ["# ", "#!comment"], "strip_scheme": False,
                          "stem_counts": False},
        },
        "parameter": {
            "tiers": {"easy": {"max_words": "1%"}, "medium": {"max_words": "9%"},
                      "hard": {"max_words": "70%"}, "impossible": {}},
            # parameter names are case-sensitive and "user.name" is not a file with an extension
            "normalize": {"strip_scheme": False, "stem_counts": False},
        },
        "username": {
            "tiers": {"easy": {"max_words": "0.1%"}, "medium": {"max_words": "2%"},
                      "hard": {"max_words": "34%"}, "impossible": {}},
            # same for "john.smith"; case kept: PlcmSpIp and ADMIN are real accounts, like "#INTERNAL"
            "normalize": {"comment_prefixes": ["# ", "#!comment"], "strip_scheme": False,
                          "stem_counts": False},
        },
    },
    "build": {"auto_update_missing": True, "keep_builds": 5},
    "index": {"workers": 0, "sort_memory": "25%"},
    "http": {"timeout": 120, "retries": 3, "user_agent": "wordlist44/0.1", "parallel": 4},
    "git": {"timeout": 3600, "parallel": 4},
}


def mode_cfg(cfg: dict, mode: str) -> dict:
    """cfg with the per-mode overrides from cfg['modes'][mode] merged in."""
    if mode not in MODES:
        raise W44Error(f"mode '{mode}' non valido (usa: {', '.join(MODES)})")
    over = (cfg.get("modes") or {}).get(mode) or {}
    merged = deep_merge({k: v for k, v in cfg.items() if k != "modes"}, over)
    validate_tiers(merged["tiers"])
    return merged


def deep_merge(base: dict, over: dict | None, where: str = "config.yaml") -> dict:
    """base with the values of `over` on top; a section left empty in the YAML keeps the defaults."""
    if over is not None and not isinstance(over, dict):
        raise W44Error(f"{where}: attesa una sezione (chiave: valore), non {over!r}")
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v, f"{where} → {k}") if isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def find_home(explicit: str | os.PathLike | None = None) -> Path:
    """Project home = folder with config.yaml + sources/.
    The argument or $W44_HOME if given, else the folder containing this package or the cwd."""
    given = explicit or os.environ.get("W44_HOME")
    for c in [Path(given)] if given else [Path(__file__).resolve().parent.parent, Path.cwd()]:
        if (c / "config.yaml").is_file() or (c / "sources").is_dir():
            return c.resolve()
    if given:
        raise W44Error(f"{given}: non contiene config.yaml né sources/")
    return Path.cwd().resolve()


def load_yaml(path: Path) -> Any:
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise W44Error(f"YAML non valido in {path}: {e}") from e


def load_config(home: Path) -> dict:
    cfg_path = home / "config.yaml"
    user = load_yaml(cfg_path) if cfg_path.is_file() else {}
    cfg = deep_merge(DEFAULTS, user)
    validate_tiers(cfg["tiers"])
    return cfg


def _norm_max_words(v: Any):
    """max_words can be None, a count (int / '5k' / '1.5m') or a percentage ('10%').
    Percentages are kept as a canonical 'N%' string and resolved at build time
    against the corpus total (see tier_count)."""
    if isinstance(v, str) and v.strip().endswith("%"):
        s = v.strip()[:-1]
        try:
            pct = float(s)
        except ValueError:
            raise W44Error(f"percentuale non valida: {v!r} (usa es. 10%)")
        if pct < 0:
            raise W44Error(f"percentuale negativa: {v!r}")
        return f"{pct:g}%"
    return parse_count(v)


def tier_count(v, total: int) -> int | None:
    """Resolve a tier max_words to an absolute count: 'N%' -> round(total*N/100);
    int/None pass through."""
    if isinstance(v, str) and v.endswith("%"):
        return max(0, round(total * float(v[:-1]) / 100))
    return v


def validate_tiers(tiers: dict) -> None:
    for name in tiers:
        if name not in TIER_NAMES:
            raise W44Error(f"tier sconosciuto '{name}' (validi: {', '.join(TIER_NAMES)})")
    for name in TIER_NAMES[:3]:
        t = tiers.setdefault(name, {}) or {}
        tiers[name] = t
        t["max_words"] = _norm_max_words(t.get("max_words"))
        ms = t.get("min_score")
        try:
            t["min_score"] = None if ms in (None, "") else float(ms)
        except (TypeError, ValueError):
            raise W44Error(f"min_score di {name} non valido: {ms!r} (usa un numero, es. 20)")


FORMATS = ("lines", "first-column", "csv", "nikto", "openapi", "params")

# per-path options; a source can set them at top level as defaults for all its paths
PATH_DEFAULTS = {
    "recursive": True,
    "include": ["*"],
    "exclude": [],
    "pin": None,
    "weight": None,
    "format": "lines",     # how to read the file (see FORMATS)
    "column": 1,           # first-column/csv: which column (1 = first)
    "skip_header": False,  # csv: skip the header (and any # comment lines before it)
    "encoding": "utf-8",   # e.g. latin-1 for old dictionaries
    "prefix": "",          # added in front of every entry (e.g. "~" for Apache user dirs)
    "variables": None,     # nikto: db_variables file with the @MACRO definitions
    "space_to": None,      # replace spaces inside an entry (e.g. "-": "abano terme" -> abano-terme)
    "match": None,         # regex: keep only the lines that match, and only the (group) if there is one
    "count": "file",       # how votes are counted: file (each file +1), folder (each first-level
                           # folder +1, e.g. one webapp with hundreds of version lists), source (+1)
}
COUNT_MODES = ("file", "folder", "source")


@dataclass
class PathSpec:
    path: str = ""
    recursive: bool = True
    include: list[str] = field(default_factory=lambda: ["*"])
    exclude: list[str] = field(default_factory=list)
    pin: str | None = None
    weight: float | None = None
    format: str = "lines"
    column: int = 1
    skip_header: bool = False
    encoding: str = "utf-8"
    prefix: str = ""
    variables: str | None = None
    space_to: str | None = None
    match: str | None = None
    count: str = "file"

    def read_options(self) -> dict:
        """Options the file reader needs (picklable, also part of the index fingerprint)."""
        opts = {"format": self.format, "column": self.column, "skip_header": self.skip_header,
                "encoding": self.encoding, "prefix": self.prefix, "variables": self.variables,
                "space_to": self.space_to}
        if self.match:  # only if used: indexes made before this option stay valid
            opts["match"] = self.match
        return opts


@dataclass
class Source:
    name: str
    type: str
    file: Path
    raw: dict
    enabled: bool = True
    priority: int = 100
    weight: float = 1.0
    pin: str | None = None
    description: str = ""
    homepage: str = ""
    # git
    url: str | None = None
    branch: str | None = None
    sparse: bool = True
    # http-index / http
    indexes: list[str] = field(default_factory=list)
    index_format: str = "assetnote"
    include: list[str] = field(default_factory=lambda: ["*"])
    exclude: list[str] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    # local
    root: str | None = None
    paths: list[PathSpec] = field(default_factory=list)
    modes: list[str] = field(default_factory=lambda: [DEFAULT_MODE])


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _check_pin(pin: Any, where: str) -> str | None:
    if pin in (None, "", False):
        return None
    if pin not in PIN_TIERS:
        raise W44Error(f"{where}: pin '{pin}' non valido (usa: {', '.join(PIN_TIERS)})")
    return pin


def parse_source(raw: dict, file: Path) -> Source:
    if not isinstance(raw, dict):
        raise W44Error(f"{file}: il file deve contenere un dizionario YAML")
    name = str(raw.get("name") or file.stem)
    stype = raw.get("type", "git")
    if stype not in SOURCE_TYPES:
        raise W44Error(f"{file}: type '{stype}' non valido (usa: {', '.join(SOURCE_TYPES)})")
    modes = _as_list(raw.get("modes") or raw.get("mode")) or [DEFAULT_MODE]
    modes = [str(m).lower() for m in modes]
    bad = [m for m in modes if m not in MODES]
    if bad:
        raise W44Error(f"{file}: mode '{', '.join(bad)}' non valido (usa: {', '.join(MODES)})")
    src = Source(
        name=name, type=stype, file=file, raw=raw, modes=modes,
        enabled=bool(raw.get("enabled", True)),
        priority=int(raw.get("priority", 100)),
        weight=float(raw.get("weight", 1.0)),
        pin=_check_pin(raw.get("pin"), str(file)),
        description=str(raw.get("description", "")),
        homepage=str(raw.get("homepage", "")),
        url=raw.get("url"),
        branch=raw.get("branch"),
        sparse=bool(raw.get("sparse", True)),
        indexes=_as_list(raw.get("indexes")),
        index_format=str(raw.get("index_format", "assetnote")),
        include=_as_list(raw.get("include")) or ["*"],
        exclude=_as_list(raw.get("exclude")),
        files=_as_list(raw.get("files")),
        root=raw.get("root"),
    )
    if stype == "git" and not src.url:
        raise W44Error(f"{file}: una sorgente git richiede 'url'")
    if stype == "http-index" and not src.indexes:
        raise W44Error(f"{file}: una sorgente http-index richiede 'indexes'")
    if stype == "http" and not src.files:
        raise W44Error(f"{file}: una sorgente http richiede 'files'")
    if stype == "local" and not src.root:
        raise W44Error(f"{file}: una sorgente local richiede 'root'")

    for p in _as_list(raw.get("paths")) or [""]:
        if isinstance(p, str):
            p = {"path": p}
        if not isinstance(p, dict):
            raise W44Error(f"{file}: voce di 'paths' non valida: {p!r}")
        opt = {k: p.get(k, raw.get(k, d)) for k, d in PATH_DEFAULTS.items()}
        if p.get("path") is None and "path" not in p:
            p = {**p, "path": ""}
        fmt = opt["format"] or "lines"
        if fmt not in FORMATS:
            raise W44Error(f"{file}: format '{fmt}' non valido (usa: {', '.join(FORMATS)})")
        if opt["count"] not in COUNT_MODES:
            raise W44Error(f"{file}: count '{opt['count']}' non valido (usa: {', '.join(COUNT_MODES)})")
        "".encode(opt["encoding"] or "utf-8")  # LookupError if Python doesn't know it
        re.compile(opt["match"] or "")  # re.error if it is not a regex
        src.paths.append(PathSpec(
            path=str(p.get("path", "") or "").strip("/"),
            recursive=bool(opt["recursive"]),
            include=_as_list(opt["include"]) or ["*"],
            exclude=_as_list(opt["exclude"]),
            pin=_check_pin(p.get("pin"), f"{file}:{p.get('path')}"),
            weight=None if p.get("weight") is None else float(p["weight"]),
            format=fmt,
            column=int(opt["column"] or 1),
            skip_header=bool(opt["skip_header"]),
            encoding=str(opt["encoding"] or "utf-8"),
            prefix=str(opt["prefix"] or ""),
            variables=opt["variables"],
            space_to=opt["space_to"],
            match=opt["match"],
            count=opt["count"],
        ))
    return src


def load_sources(home: Path, cfg: dict) -> list[Source]:
    sdir = home / Path(cfg["paths"]["sources"]).expanduser()
    if not sdir.is_dir():
        raise W44Error(f"cartella sorgenti non trovata: {sdir}")
    out: list[Source] = []
    names: dict[str, Path] = {}
    for f in sorted(sdir.glob("*.y*ml")):
        raw = load_yaml(f)
        if raw is None:
            continue
        try:
            src = parse_source(raw, f)
        except (LookupError, TypeError, ValueError, re.error) as e:  # e.g. priority: abc, encoding: utf-9
            raise W44Error(f"{f}: {e}") from e
        if src.name in names:
            raise W44Error(f"nome sorgente duplicato '{src.name}' in {f} e {names[src.name]}")
        names[src.name] = f
        out.append(src)
    out.sort(key=lambda s: (s.priority, s.name))
    return out
