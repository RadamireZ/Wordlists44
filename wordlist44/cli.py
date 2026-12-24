"""Command line: w44 <command>.  Run `w44 -h` or `w44 <command> -h`.

Five gobuster-style modes, each aggregating its own wordlists into easy/medium/hard/impossible:
    w44 webdiscovery   web paths / content discovery (default)
    w44 subdomains     subdomain labels
    w44 passwords      password candidates
    w44 parameter      HTTP parameter names
    w44 username       usernames (login, SSH, Active Directory...)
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
        out[k.strip()] = n  # checked in validate_tiers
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

def _index_summary(meta: dict) -> str:
    f = meta["files"]
    return (f"{meta['total_words']:,} parole uniche — file usati {f['used']}/{f['total']} "
            f"(identici {f['identical']}, quasi-duplicati {f['near_duplicate']} → contano 0)")


def cmd_update(wl: Wordlist44, a) -> int:
    """Download the sources, then count again the modes they belong to (if something changed)."""
    res = wl.update(a.names or None, missing_only=a.missing, mode=a.mode)
    ok = all(r["ok"] for r in res)
    if not a.json:
        print(f"{sum(r['ok'] for r in res)}/{len(res)} sorgenti aggiornate "
              f"({sum(bool(r.get('changed')) for r in res)} con modifiche)")
        for r in res:
            if not r["ok"]:
                print(f"  ERRORE {r['name']}: {r['error'].splitlines()[-1] if r['error'] else ''}")
    used = [s for s in wl.sources if s.enabled and (not a.names or s.name in a.names)]
    index = {}
    for m in [a.mode] if a.mode else MODES:
        if not any(m in s.modes for s in used):
            continue
        try:
            index[m] = {k: v for k, v in wl.index(m, force=a.force).items() if k != "file_list"}
            line = _index_summary(index[m])
        except W44Error as e:  # e.g. nothing downloaded: go on with the other modes
            ok, index[m], line = False, {"error": str(e)}, f"ERRORE: {e}"
        if not a.json:
            print(f"[{m}] {line}")
    if a.json:
        _print_json({"sources": res, "index": index})
    return 0 if ok else 2


def _print_sources(wl: Wordlist44, mode: str, rows: list[dict], counts: dict) -> None:
    active = {m: sum(s.enabled and m in s.modes for s in wl.sources) for m in MODES}
    print(f"Sorgenti attive: {' · '.join(f'{m} {n}' for m, n in active.items())}"
          f"  (un YAML ciascuna in {wl.home / wl.cfg['paths']['sources']})\n\n[{mode}]")
    print(f"{'sorgente':28} {'tipo':10} {'versione':10} {'agg.':10} {'file':>6} {'usati':>6} "
          f"{'ident.':>6} {'quasi':>5} {'parole (somma)':>15}  note")
    for r in sorted(rows, key=lambda r: (not r["enabled"], -counts.get(r["name"], {}).get("words", 0), r["name"])):
        c = counts.get(r["name"])
        nums = [f"{c[k]:,}" for k in ("files", "used", "identical", "near_duplicate", "words")] if c else ["-"] * 5
        notes = [] if r["enabled"] else ["disattivata"]
        if r["pin"]:
            notes.append(f"pin {r['pin']}")
        if r["error"]:
            notes.append(f"ERRORE: {r['error'].splitlines()[-1]}")
        print(f"{r['name']:28} {r['type']:10} {(r['version'] or '-')[:10]:10} {(r['updated_at'] or '-')[:10]:10} "
              f"{nums[0]:>6} {nums[1]:>6} {nums[2]:>6} {nums[3]:>5} {nums[4]:>15}  {', '.join(notes)}".rstrip())


def cmd_stats(wl: Wordlist44, a) -> int:
    rows = [r for r in wl.list_sources() if a.mode in r["modes"]]
    try:
        meta, missing = wl.stats(a.mode), None
    except W44Error as e:  # no index yet: show the sources anyway
        meta, missing = None, str(e)
    sim = wl.simulate_tiers(a.mode, _sizes(a), _min_scores(a.min_score)) if meta else None
    if a.json:
        _print_json({"mode": a.mode, "sources": rows,
                     "index": {k: v for k, v in meta.items() if k not in ("file_list", "histogram")} if meta else None,
                     "histogram": meta["histogram"] if meta else None, "simulated_tiers": sim})
        return 0
    _print_sources(wl, a.mode, rows, meta["sources"] if meta else {})
    if not meta:
        print(f"\n{missing}")
        return 0
    print(f"\nIndice del {meta['created_at']}: {_index_summary(meta)}")
    if any(r["enabled"] and r["weight"] and r["name"] not in meta["sources"] for r in rows):
        print(f"Le sorgenti con '-' non sono ancora nell'indice: `w44 update --mode {a.mode}`")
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
                                "easy/medium/hard/impossible. Cinque mode: webdiscovery, subdomains, passwords, "
                                "parameter, username.")
    ap.add_argument("--home", help="cartella del progetto (config.yaml, sources/); default: $W44_HOME o questa")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("-q", "--quiet", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("update", help="porta le sorgenti all'ultima versione (git, download) e ricalcola "
                                      "le frequenze dei mode in cui qualcosa è cambiato")
    p.add_argument("names", nargs="*", help="solo queste sorgenti (anche se disattivate)")
    p.add_argument("--mode", choices=MODES, help="solo le sorgenti di questo mode")
    p.add_argument("--missing", action="store_true", help="scarica solo quelle mai scaricate")
    p.add_argument("--force", action="store_true", help="ricalcola le frequenze anche se non è cambiato niente")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_update)

    p = sub.add_parser("stats", help="sorgenti di un mode, distribuzione dei punteggi e simulazione dei 4 tier")
    p.add_argument("--mode", choices=MODES, default=DEFAULT_MODE)
    _add_sizes(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_stats)

    # ---- the five gobuster-style modes (aggregation only)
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

    p = sub.add_parser("username", help="nomi utente (login web, SSH, Active Directory...)")
    _add_common_build(p)
    p.set_defaults(mode="username")
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    level = logging.DEBUG if a.verbose else logging.WARNING if a.quiet else logging.INFO
    logging.basicConfig(level=level, format="[w44] %(message)s", stream=sys.stderr)
    try:
        wl = Wordlist44(a.home)
        return a.fn(wl, a)
    except (W44Error, OSError) as e:  # OSError: disk full, no permission...
        print(f"errore: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
