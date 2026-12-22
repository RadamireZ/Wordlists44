"""Command line: w44 <command>.  Run `w44 -h` or `w44 <command> -h`.

Four gobuster-style modes, each aggregating its own wordlists into easy/medium/hard/impossible:
    w44 webdiscovery   web paths / content discovery (default)
    w44 subdomains     subdomain labels
    w44 passwords      password candidates
    w44 parameter      HTTP parameter names
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .api import Wordlist44
from .config import DEFAULT_MODE, MODES, TIER_NAMES
from .util import W44Error, human_bytes


def _min_scores(values: list[str] | None) -> dict:
    out = {}
    for v in values or []:
        if "=" not in v:
            raise W44Error(f"--min-score vuole TIER=N, es. easy=20 (ricevuto {v!r})")
        k, n = v.split("=", 1)
        out[k.strip()] = float(n)
    return out


def _sizes(a) -> dict:
    # raw values (count like 5k/1.5m or percentage like 10%); normalized in validate_tiers
    return {t: getattr(a, t) for t in TIER_NAMES[:3] if getattr(a, t, None) is not None}


def _score(v) -> str:
    return "-" if v is None else f"{v:g}"


def _print_json(obj) -> None:
    json.dump(obj, sys.stdout, indent=2, ensure_ascii=False, default=str)
    sys.stdout.write("\n")


# ------------------------------------------------------------------ commands

def cmd_sources(wl: Wordlist44, a) -> int:
    rows = wl.list_sources()
    if a.mode:
        rows = [r for r in rows if a.mode in r["modes"]]
    if a.json:
        _print_json(rows)
        return 0
    print(f"{'nome':30} {'tipo':10} {'mode':22} {'on':3} {'pin':6} {'versione':11} agg.")
    for r in rows:
        ver = (str(r["version"])[:10] if r["version"] else "—") + ("!" if r["error"] else "")
        print(f"{r['name']:30} {r['type']:10} {','.join(r['modes']):22} {'sì' if r['enabled'] else 'no':3} "
              f"{r['pin'] or '-':6} {ver:11} {(r['updated_at'] or 'mai')[:10]}")
    by_mode = {m: sum(r["enabled"] and m in r["modes"] for r in rows) for m in MODES}
    print(f"\n{sum(r['enabled'] for r in rows)} attive su {len(rows)} — "
          + " · ".join(f"{m}: {n}" for m, n in by_mode.items())
          + f"\nYAML in {wl.home / wl.cfg['paths']['sources']}")
    return 0


def cmd_update(wl: Wordlist44, a) -> int:
    res = wl.update(a.names or None, missing_only=a.missing, mode=a.mode)
    if a.json:
        _print_json(res)
    else:
        ok = sum(r["ok"] for r in res)
        ch = sum(1 for r in res if r.get("changed"))
        print(f"{ok}/{len(res)} sorgenti aggiornate ({ch} con modifiche)")
        for r in res:
            if not r["ok"]:
                print(f"  ERRORE {r['name']}: {r['error'].splitlines()[-1] if r['error'] else ''}")
    return 0 if all(r["ok"] for r in res) else 2


def _index_modes(a) -> list[str]:
    return list(MODES) if a.mode == "all" else [a.mode]


def cmd_index(wl: Wordlist44, a) -> int:
    results = {}
    for m in _index_modes(a):
        meta = wl.index(mode=m, force=a.force)
        results[m] = meta
        if not a.json:
            f = meta["files"]
            print(f"[{m}] {meta['total_words']:,} parole uniche — file usati {f['used']}/{f['total']} "
                  f"(identici {f['identical']}, quasi-duplicati {f['near_duplicate']})")
    if a.json:
        _print_json({m: {k: v for k, v in meta.items() if k != "file_list"} for m, meta in results.items()})
    return 0


def cmd_stats(wl: Wordlist44, a) -> int:
    meta = wl.stats(a.mode)
    sim = wl.simulate_tiers(a.mode, _sizes(a), _min_scores(a.min_score))
    if a.json:
        _print_json({"mode": a.mode,
                     "index": {k: v for k, v in meta.items() if k not in ("file_list", "histogram")},
                     "histogram": meta["histogram"], "simulated_tiers": sim})
        return 0
    f = meta["files"]
    print(f"[{a.mode}] indice del {meta['created_at']}: {meta['total_words']:,} parole uniche")
    print(f"File: {f['used']} usati su {f['total']} (identici {f['identical']}, "
          f"quasi-duplicati {f['near_duplicate']} → contano 0)\n")
    print(f"{'sorgente':28} {'file':>5} {'usati':>5} {'ident.':>6} {'quasi':>5} {'parole (somma)':>15}  versione")
    for name, s in sorted(meta["sources"].items(), key=lambda kv: -kv[1]["words"]):
        print(f"{name:28} {s['files']:>5} {s['used']:>5} {s['identical']:>6} {s['near_duplicate']:>5} "
              f"{s['words']:>15,}  {str(s.get('version') or '')[:10]}")
    print("\nQuante parole hanno almeno quel punteggio (= in quanti file compaiono):")
    cum = 0
    marks = {1, 2, 3, 5, 10, 15, 20, 30, 50, 75, 100, 150, 200, 300}
    shown = {}
    for score, count in meta["histogram"]:
        cum += count
        if int(score) in marks or score == meta["histogram"][0][0]:
            shown[int(score)] = (score, cum)
    for _, (score, c) in sorted(shown.items(), reverse=True):
        print(f"  punteggio >= {score:<6g} {c:>14,}")
    print("\nDivisione con la configurazione attuale (senza pin né parole custom):")
    for t in TIER_NAMES:
        s = sim[t]
        print(f"  {t:11} {s['words']:>12,} parole   punteggio {_score(s['score_max'])} → {_score(s['score_min'])}")
    return 0


def cmd_build(wl: Wordlist44, a) -> int:
    res = wl.build(a.mode, sizes=_sizes(a), min_scores=_min_scores(getattr(a, "min_score", None)),
                   out=a.out, update=a.update, force=a.force)
    m = res.to_dict()
    if a.json:
        _print_json(m)
        return 0
    if a.paths:
        for t, p in m["files"].items():
            print(f"{t}\t{p}")
        return 0
    p = m["params"]
    print(f"[{p['mode']}] build: {m['out_dir']}{'  (già presente, riusata)' if m.get('cached') else ''}")
    print(f"  {'tier':11} {'parole':>11} {'righe':>12} {'dimensione':>11}  {'punteggio':>13}  extra")
    for t in TIER_NAMES:
        s = m["tiers"][t]
        extra = f"pinned {s['pinned']:,}" if s.get("pinned") else ""
        sc = f"{_score(s['score_max'])} → {_score(s['score_min'])}"
        print(f"  {t:11} {s['words']:>11,} {s['lines']:>12,} {human_bytes(s['bytes']):>11}  {sc:>13}  {extra}")
    for path in m["files"].values():
        print(f"  {path}")
    return 0


# ------------------------------------------------------------------ parser

def _add_sizes(p) -> None:
    for t in TIER_NAMES[:3]:
        p.add_argument(f"--{t}", metavar="N", help=f"parole massime in {t}.txt (es. 3000, 20k, 1.5m, oppure 10%% dell'indice)")
    p.add_argument("--min-score", action="append", metavar="TIER=N",
                   help="punteggio minimo per entrare nel tier (ripetibile), es. easy=20")


def _add_common_build(p) -> None:
    _add_sizes(p)
    p.add_argument("-o", "--out", help="cartella di output (default: output/<nome>-<hash>, + output/latest)")
    p.add_argument("--update", action="store_true", help="aggiorna prima le sorgenti del mode")
    p.add_argument("--force", action="store_true", help="rigenera anche se una build identica esiste")
    p.add_argument("--json", action="store_true", help="stampa il manifest JSON (per l'integrazione)")
    p.add_argument("--paths", action="store_true", help="stampa solo 'tier<TAB>percorso'")
    p.set_defaults(fn=cmd_build)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="w44", description="Wordlist da tutte le repo, divise per frequenza in "
                                "easy/medium/hard/impossible. Quattro mode: webdiscovery, subdomains, passwords, parameter.")
    ap.add_argument("--home", help="cartella del progetto (config.yaml, sources/); default: $W44_HOME o questa")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("-q", "--quiet", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sources", help="elenca le sorgenti (un YAML per repo) e il loro stato")
    p.add_argument("--mode", choices=MODES, help="solo le sorgenti di questo mode")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_sources)

    p = sub.add_parser("update", help="git clone/pull e download: porta le sorgenti all'ultima versione")
    p.add_argument("names", nargs="*", help="solo queste sorgenti (anche se disattivate)")
    p.add_argument("--mode", choices=MODES, help="solo le sorgenti di questo mode")
    p.add_argument("--missing", action="store_true", help="solo quelle mai scaricate")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_update)

    p = sub.add_parser("index", help="ricalcola le frequenze di un mode (solo se le sorgenti sono cambiate)")
    p.add_argument("--mode", choices=list(MODES) + ["all"], default=DEFAULT_MODE)
    p.add_argument("--force", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_index)

    p = sub.add_parser("stats", help="statistiche dell'indice e simulazione dei 4 tier")
    p.add_argument("--mode", choices=MODES, default=DEFAULT_MODE)
    _add_sizes(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_stats)

    # ---- the four gobuster-style modes (aggregation only)
    p = sub.add_parser("webdiscovery", help="web paths / content discovery (il mode di default)")
    _add_common_build(p)
    p.set_defaults(mode="webdiscovery")

    p = sub.add_parser("subdomains", help="label di sottodominio (per FUZZ.dominio)")
    _add_common_build(p)
    p.set_defaults(mode="subdomains")

    p = sub.add_parser("passwords", help="candidati password")
    _add_common_build(p)
    p.set_defaults(mode="passwords")

    p = sub.add_parser("parameter", help="nomi di parametri HTTP (parameter discovery, per ?FUZZ=valore)")
    _add_common_build(p)
    p.set_defaults(mode="parameter")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    level = logging.DEBUG if a.verbose else logging.WARNING if a.quiet else logging.INFO
    logging.basicConfig(level=level, format="[w44] %(message)s", stream=sys.stderr)
    try:
        wl = Wordlist44(a.home)
        return a.fn(wl, a)
    except W44Error as e:
        print(f"errore: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
