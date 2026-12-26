"""Tests with small local sources. Run:  python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import contextlib
import fcntl
import gzip
import http.server
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from wordlist44 import W44Error, Wordlist44
from wordlist44.builder import output_root
from wordlist44.cli import main
from wordlist44.indexer import READ_MEMORY, _read_file, _split_memory
from wordlist44.normalize import Normalizer, stem_of
from wordlist44.sources import is_fetched, sparse_patterns
from wordlist44.config import (DEFAULTS, MODES, load_config, mode_cfg, parse_source, tier_count,
                                _norm_max_words)

ROOT = Path(__file__).resolve().parent.parent


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text).lstrip())


def lines(p) -> list[str]:
    return Path(p).read_text().splitlines()


def w44(home: Path, *args) -> tuple[int, str]:
    """Run the CLI; returns (exit code, stdout)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        return main(["--home", str(home), "-q", *args]), out.getvalue()


# the default tiers are percentages: on lists of a few words they would leave easy empty
BIG_TIERS = "tiers: {easy: {max_words: 5000}}\nmodes:\n" + "".join(
    f"  {m}: {{tiers: {{easy: {{max_words: 5000}}}}}}\n" for m in MODES)


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="w44test-"))
        write(self.home / "config.yaml", """
            tiers:
              easy: {max_words: 2}
              medium: {max_words: 2}
              hard: {max_words: 3}
            scoring: {near_duplicate_min_words: 3}
            index: {workers: 2}
        """)
        # repo A: two files, repo B: one file, repo C: an exact copy of B, repo D: near copy of A/one (J~0.93)
        write(self.home / "lists/a/one.txt", """
            # comment
            admin
            login
            index
            backup
            x-only-a
            %EXT%.bak.%EXT%
            f01
            f02
            f03
            f04
            f05
            f06
            f07
            f08
            f09
            f10
            f11
            f12
            f13
            f14
            f15
            f16
            f17
            f18
            f19
            f20
        """)
        write(self.home / "lists/a/two.txt", "admin\nlogin\nindex.php\nconfig\n")
        write(self.home / "lists/b/b.txt", "admin\nlogin\nconfig\nadmins\nwp-admin\nAdmin\n")
        write(self.home / "lists/c/b-copy.txt", "admin\nlogin\nconfig\nadmins\nwp-admin\nAdmin\n")
        write(self.home / "lists/d/near.txt", "admin\nlogin\nindex\nbackup\nx-only-a\nrare-near-word\n"
              + "".join(f"f{i:02d}\n" for i in range(1, 21)))
        write(self.home / "lists/pin/always.txt", "zz-pinned-word\nx-only-a\n")
        for name, sub, extra in [("a", "a", ""), ("b", "b", ""), ("c", "c", ""), ("d", "d", ""),
                                 ("pinned", "pin", "pin: easy\n")]:
            write(self.home / f"sources/{name}.yaml",
                  f"name: {name}\ntype: local\nroot: lists/{sub}\n{extra}")
        self.wl = Wordlist44(self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def all_lines(self, res) -> list[str]:
        out = []
        for t in ("easy", "medium", "hard", "impossible"):
            out += lines(res.files[t])
        return out


class TestIndex(Base):
    def test_scores_and_duplicates(self):
        meta = self.wl.index()
        scores = {}
        for ln in self.wl.scores_path().read_text().splitlines():
            s, _r, _p, w, _n = ln.split("\t")
            scores[w] = float(s)
        # admin: a/one + a/two + b (copy in c is identical -> ignored; d near-dup of a/one -> 0)
        self.assertEqual(scores["admin"], 3)
        self.assertEqual(scores["login"], 3)
        self.assertEqual(scores["config"], 2)
        self.assertEqual(scores["index"], 2)            # a/one "index" + a/two stem of index.php
        self.assertEqual(scores["rare-near-word"], 0)   # only in the near-duplicate: kept, 0 points
        self.assertNotIn("# comment", scores)
        st = {f["source"]: f["status"] for f in meta["file_list"]}
        self.assertEqual(st["c"], "identical")
        self.assertEqual(st["d"], "near-duplicate")
        # ranking order: highest score first
        first = self.wl.scores_path().read_text().splitlines()[0].split("\t")[3]
        self.assertIn(first, ("admin", "login"))

    def test_fingerprint_is_per_mode(self):
        """A new source of another mode must not mean counting this one again."""
        fp = self.wl.index()["fingerprint"]
        write(self.home / "sources/sub.yaml", "type: local\nroot: lists/b\nmodes: [subdomains]\n")
        self.assertEqual(Wordlist44(self.home).index()["fingerprint"], fp)

    def test_script_without_main_guard(self):
        """README example: the workers must not run the caller's script again (it would hang)."""
        script = self.home / "script.py"
        script.write_text(f"from wordlist44 import Wordlist44\nprint(Wordlist44({str(self.home)!r}).index()['total_words'])\n")
        r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "PYTHONPATH": str(ROOT)})
        self.assertGreater(int(r.stdout or 0), 20, r.stderr)

    def test_killed_index_frees_the_lock(self):
        """kill -9 on w44: the workers must not survive and keep data/.lock."""
        code = ("import time; from wordlist44 import Wordlist44, indexer\n"
                f"wl = Wordlist44({str(self.home)!r})\n"
                "with wl._lock(), indexer._pool(wl.cfg) as ex:\n"
                "    list(ex.map(time.sleep, [.3, .3])); print('ok', flush=True); time.sleep(60)\n")
        with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, cwd=ROOT) as p:
            self.assertEqual(p.stdout.readline(), b"ok\n")
            p.kill()
        with open(self.home / "data/.lock") as f:
            for _ in range(50):
                try:
                    return fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    time.sleep(.1)
        self.fail("data/.lock ancora occupato")

    def test_little_memory(self):
        """Lists that don't fit together in the free memory are read one at a time, with the same result."""
        self.wl.index()
        want = self.wl.scores_path().read_bytes()
        log = self.home / "log"

        def read(args):
            with open(log, "a") as f:
                f.write("+")
                f.flush()
                time.sleep(.02)
                f.write("-")
            return _read_file(args)
        with mock.patch.multiple("wordlist44.indexer", memory=lambda: (1, 1), READ_MEMORY=10 ** 6, _read_file=read):
            self.wl.index(force=True)
        self.assertRegex(log.read_text(), r"^(\+-){5,}$")
        self.assertEqual(self.wl.scores_path().read_bytes(), want)

    def test_memory_to_read_a_list(self):
        big = self.home / "big.txt"
        big.write_text("".join(f"{i:08x}\n" for i in range(200_000)))
        tracemalloc.start()
        r = _read_file((0, str(big), {}, str(self.home / "out"), 8, {}))
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertEqual(r["words"], 200_000)
        self.assertLess(peak, READ_MEMORY * big.stat().st_size)

    def test_interrupted_between_scores_and_meta(self):
        """The old meta.json must not vouch for the new scores.tsv."""
        yaml = self.home / "sources/pinned.yaml"
        old = yaml.read_text()
        self.wl.index()
        yaml.write_text(old + "enabled: false\n")
        with mock.patch("wordlist44.indexer.write_json", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                Wordlist44(self.home).index()
        yaml.write_text(old)
        Wordlist44(self.home).index()
        self.assertIn("\tzz-pinned-word\t", self.wl.scores_path().read_text())

    def test_file_name_not_utf8(self):
        (self.home / "lists/a" / os.fsdecode(b"perch\xe9.txt")).write_text("parola\n")
        self.wl.index()
        done = self.wl.scores_path().stat().st_mtime_ns
        self.wl.index()                                          # meta.json can be read back
        self.assertEqual(self.wl.scores_path().stat().st_mtime_ns, done)


class TestBuild(Base):
    def test_tiers_disjoint_and_complete(self):
        res = self.wl.build()
        allw = self.all_lines(res)
        self.assertEqual(len(allw), len(set(allw)), "una parola compare in più file")
        corpus = {ln.split("\t")[3] for ln in self.wl.scores_path().read_text().splitlines()}
        self.assertEqual(set(allw), corpus - {"%EXT%.bak.%EXT%"})   # %EXT% placeholders dropped
        easy = lines(res.files["easy"])
        self.assertLessEqual({"admin", "login"}, set(easy))     # top-scored words
        self.assertIn("zz-pinned-word", easy)                   # pinned to easy though score 1
        self.assertGreaterEqual(res.manifest["tiers"]["easy"]["pinned"], 1)

    def test_sizes_override(self):
        res = self.wl.build(sizes={"easy": 1, "medium": 1, "hard": 1})
        self.assertEqual(res.manifest["tiers"]["easy"]["natural"], 1)
        self.assertEqual(res.manifest["tiers"]["medium"]["natural"], 1)

    def test_cache(self):
        r1 = self.wl.build()
        r2 = self.wl.build()
        self.assertFalse(r1.cached)
        self.assertTrue(r2.cached)
        self.assertEqual(r1.out_dir, r2.out_dir)
        self.assertTrue((self.home / "output/latest").is_symlink())

    def test_percent_sizes(self):
        res = self.wl.build(sizes={"easy": "100%", "medium": "0%", "hard": "0%"})
        m = res.manifest["tiers"]
        self.assertGreater(m["easy"]["natural"], 0)           # 100% of the corpus -> all in easy
        self.assertEqual(m["medium"]["natural"], 0)
        self.assertEqual(m["hard"]["natural"], 0)
        self.assertEqual(m["impossible"]["natural"], 0)

    def test_pin_uses_the_file_format(self):
        write(self.home / "lists/csv/top.txt", "count,word\n9,from-csv\n")
        write(self.home / "sources/csv.yaml",
              "type: local\nroot: lists/csv\npin: easy\nformat: csv\ncolumn: 2\nskip_header: true\n")
        res = Wordlist44(self.home).build()
        self.assertIn("from-csv", lines(res.files["easy"]))
        self.assertNotIn("9,from-csv", self.all_lines(res))

    def test_placeholders_use_no_place(self):
        t = self.wl.build(sizes={"medium": 20}).manifest["tiers"]["medium"]
        self.assertEqual((t["natural"], t["lines"]), (20, 20))

    def test_unreadable_lists_are_reported(self):
        (self.home / "lists/mine").mkdir()
        (self.home / "lists/mine/notepad.txt").write_text("gestionale\n", encoding="utf-16")
        write(self.home / "sources/mine.yaml", "type: local\nroot: lists/mine\npin: easy\nweight: 0\n")
        with self.assertLogs("wordlist44", "WARNING") as logs:
            Wordlist44(self.home, {"files": {"max_size_mb": 0.0001}}).build()
        self.assertRegex("\n".join(logs.output), "(?s)one.txt saltato: supera.*notepad.txt saltato: .*UTF-16")

    def test_out_is_a_folder_of_the_user(self):
        out = self.home / "output/mia"
        write(out / ".tmp/mio.txt", "prezioso\n")
        last = self.wl.build().out_dir.name
        for cached in (False, True):
            self.assertEqual(self.wl.build(out=out, sizes={"easy": 1}).cached, cached)
            self.assertEqual(os.readlink(self.home / "output/latest"), last)
        self.assertEqual(lines(out / ".tmp/mio.txt"), ["prezioso"])

    def test_prune(self):
        """keep_builds is per mode and never touches --out folders, even inside output/."""
        wl = Wordlist44(self.home, {"build": {"keep_builds": 2}})
        write(self.home / "sources/sub.yaml", "type: local\nroot: lists/b\nmodes: [subdomains]\n")
        subs = Wordlist44(self.home).subdomains().out_dir
        mine = wl.build(out=self.home / "output/mia").out_dir
        (self.home / "output/base-0123abcd").mkdir()           # interrupted build, no manifest
        dirs = [wl.build(sizes={"easy": n}).out_dir for n in range(1, 5)]
        self.assertEqual([d.is_dir() for d in dirs], [False, False, True, True])
        self.assertTrue(subs.is_dir() and mine.is_dir())
        self.assertFalse((self.home / "output/base-0123abcd").exists())

    def test_interrupted_build(self):
        """Ctrl-C while the files are being replaced: no leftovers, and the mix is not reused."""
        out = self.home / "out"
        self.wl.build(out=out)
        with mock.patch("wordlist44.builder.os.replace", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                self.wl.build(out=out, force=True)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["easy.txt", "hard.txt", "impossible.txt", "medium.txt"])
        self.assertFalse(self.wl.build(out=out).cached)


class TestNormalize(Base):
    def setUp(self):
        super().setUp()
        write(self.home / "lists/z/z.txt",
              "# commento\nhttp://example.com/path\nhttps://a.b/c?x=1\n/keep/slash/\nSHOP\nwith space\nplain\ntab\there\n")
        write(self.home / "sources/z.yaml", "name: z\ntype: local\nroot: lists/z\n")
        self.wl = Wordlist44(self.home)

    def test_norm_rules(self):
        self.wl.index()
        corpus = {ln.split("\t")[3] for ln in self.wl.scores_path().read_text().splitlines()}
        self.assertNotIn("# commento", corpus)             # comment dropped
        self.assertIn("example.com/path", corpus)          # scheme stripped, rest kept
        self.assertIn("a.b/c?x=1", corpus)                 # https stripped
        self.assertNotIn("http://example.com/path", corpus)
        self.assertIn("/keep/slash/", corpus)              # slashes kept (no stripping)
        self.assertIn("SHOP", corpus)                      # webdiscovery mode: no lowercase
        self.assertIn("with space", corpus)                # spaces kept
        self.assertIn("plain", corpus)
        self.assertNotIn("tab\there", corpus)              # TAB dropped (TSV safety)

    def test_lines_kept_as_they_are(self):
        """Not UTF-8, odd separators inside a line, a dirty line in the file: only that line is dropped."""
        good = [b"contrase\xf1a", b"/\xb5\xc7\xc2\xbd", "a\x85b\u2028c".encode(), b"d\x0ce\x1cf"]
        (self.home / "lists/z/raw.txt").write_bytes(b"\0\1\0junk\n" + b"\r\n".join(good) + b"\n" + b"pad\n" * 10)
        (self.home / "lists/z/photo").write_bytes(bytes(range(256)) * 40)
        with self.assertLogs("wordlist44", "WARNING") as logs:
            res = self.wl.build()
        self.assertIn("z:photo saltato", logs.output[0])         # a real binary file
        got = b"".join(res.files[t].read_bytes() for t in res.files).split(b"\n")
        self.assertLessEqual(set(good), set(got))
        self.assertFalse([w for w in got if b"junk" in w])

    def test_norm_unit(self):
        nz = Normalizer({"comment_prefixes": ["#"], "strip_scheme": True, "lowercase": False})
        self.assertEqual(nz.norm("  admin  "), "admin")
        self.assertIsNone(nz.norm("# x"))
        self.assertEqual(nz.norm("ftp://h/p"), "h/p")
        self.assertIsNone(nz.norm("a\tb"))
        low = Normalizer({"lowercase": True})
        self.assertEqual(low.norm("SHOP"), "shop")


class TestFormats(Base):
    def setUp(self):
        super().setUp()
        import tarfile
        write(self.home / "lists/n/db_variables", "@CGIDIRS=/cgi-bin/ /scripts/\n@ADMIN=/admin/ /adm/\n")
        write(self.home / "lists/n/db_tests",
              '"000001","","b","/TiVoConnect?Command=Q","GET","x"\n'
              '"000003","","1","@CGIDIRScart32.exe","GET","x"\n'
              '"000004","","1","@ADMINlogin.php","GET","x"\n')
        spec = [{"paths": {"/api/v1/users/{id}": {"get": {}}, "/{tenant}/apps": {"get": {}},
                           "/health": {"get": {}}}}]
        raw = json.dumps(spec).encode()
        (self.home / "lists/k").mkdir(parents=True)
        with tarfile.open(self.home / "lists/k/routes.json.tar.gz", "w:gz") as tf:
            info = tarfile.TarInfo("routes.json")
            info.size = len(raw)
            tf.addfile(info, io.BytesIO(raw))
        gz = bytearray(gzip.compress(raw * 50, mtime=0))
        gz[20:40] = b"\xff" * 20
        (self.home / "lists/k/broken.json.gz").write_bytes(gz)       # skipped, not a crash
        write(self.home / "lists/u/users.txt", "\ufeffroot\nbob\n# c\n\n")
        write(self.home / "lists/x/lfi.txt", "../../../etc/passwd\n/etc/shadow\n..%2f..%2fetc\n")
        write(self.home / "sources/n.yaml", "name: n\ntype: local\nroot: lists/n\npaths:\n"
              "  - path: db_tests\n    format: nikto\n    variables: db_variables\n")
        write(self.home / "sources/k.yaml", "name: k\ntype: local\nroot: lists/k\nformat: openapi\n")
        write(self.home / "sources/u.yaml", "name: u\ntype: local\nroot: lists/u\nprefix: '~'\n")
        write(self.home / "sources/x.yaml", "name: x\ntype: local\nroot: lists/x\n")
        for i, f in enumerate(("app1/v1.txt", "app1/v2.txt", "app1/v3.txt", "app2/v1.txt")):
            write(self.home / f"lists/g/{f}", f"wpcore-file\nonly-{i}\n")  # different files
        write(self.home / "sources/g.yaml", "name: g\ntype: local\nroot: lists/g\ncount: folder\n")
        write(self.home / "lists/w/sp.txt", "abano terme\n")
        write(self.home / "sources/w.yaml", "name: w\ntype: local\nroot: lists/w\nspace_to: '-'\n")
        write(self.home / "lists/c/top.txt", "# Generated 2021\nn,label\n9,ct-www\n5,ct-mail\n1,\"two\nlines\"\n")
        write(self.home / "sources/c.yaml", "name: c\ntype: local\nroot: lists/c\nformat: csv\n"
              "column: 2\nskip_header: true\n")
        write(self.home / "lists/m/pairs.txt", "root:toor\nsa:a:b \nbob:\nno pair\n")
        write(self.home / "lists/m/mixed.txt", "letmein99\nold/dir\nBackup.ZIP \n")
        write(self.home / "sources/m.yaml", "name: m\ntype: local\nroot: lists/m\npaths:\n"
              "  - path: pairs.txt\n    match: '^[^:]*:(.*)'\n"
              "  - path: mixed.txt\n    match: '(?i)/|\\.(?:zip|php)$'\n")
        self.wl = Wordlist44(self.home)

    def corpus(self):
        self.wl.index()
        return {ln.split("\t")[3]: float(ln.split("\t")[0])
                for ln in self.wl.scores_path().read_text().splitlines()}

    def test_formats(self):
        c = self.corpus()
        for w in ("/TiVoConnect", "/cgi-bin/cart32.exe", "/scripts/cart32.exe", "/admin/login.php",
                  "/adm/login.php", "api/v1/users", "apps", "health", "~root", "~bob", "/etc/shadow",
                  "../../../etc/passwd", "abano-terme"):  # slashes/traversal kept now; space_to applied
            self.assertIn(w, c)
        # BOM, comments and empty lines are dropped before adding the prefix; no multi-line words
        self.assertFalse({"~", "~# c", "~\ufeffroot", "two", "lines"} & set(c))

    def test_nikto_variables_change(self):
        """New macros count even if db_tests itself is unchanged."""
        self.assertNotIn("/amm/login.php", self.corpus())
        write(self.home / "lists/n/db_variables", "@CGIDIRS=/cgi-bin/\n@ADMIN=/admin/ /amm/\n")
        self.assertIn("/amm/login.php", self.corpus())

    def test_csv_header_after_comment(self):
        c = self.corpus()
        self.assertEqual((c.get("ct-www"), c.get("ct-mail")), (1, 1))
        self.assertNotIn("label", c)

    def test_match(self):
        """With a (group) only that part of the line is read; without, the regex is just a filter."""
        c = self.corpus()
        for w in ("toor", "a:b", "old/dir", "Backup.ZIP"):
            self.assertIn(w, c)
        self.assertFalse({"root", "root:toor", "bob", "bob:", "no pair", "letmein99"} & set(c))

    def test_stems(self):
        c = self.corpus()
        self.assertEqual(c["index"], 2)              # a/one "index" + a/two stem of index.php
        self.assertEqual(c["/admin/login"], 1)       # stem of /admin/login.php (nikto)
        self.assertEqual(c["wpcore-file"], 2)        # count: folder -> app1 (3 files) + app2 = 2 votes


class ModesHome(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="w44modes-"))
        write(self.home / "config.yaml", "index: {workers: 2}\n" + BIG_TIERS)
        write(self.home / "lists/web/common.txt", "admin\nlogin\nindex.php\n")
        write(self.home / "sources/web.yaml", "name: web\ntype: local\nroot: lists/web\nmodes: [webdiscovery]\n")
        # subdomain labels, some upper-case to prove the mode lowercases
        write(self.home / "lists/subs/top.txt", "WWW\nAPI\nDev\nmail\nadmin\n")
        write(self.home / "sources/subs.yaml",
              "name: subs\ntype: local\nroot: lists/subs\nmodes: [subdomains]\n")
        write(self.home / "lists/pw/common.txt",
              "#!comment: list\n# comment\npassword\n123456\nqwerty\nadmin\n#1love\n")
        write(self.home / "sources/pw.yaml", "name: pw\ntype: local\nroot: lists/pw\nmodes: [passwords]\n")
        write(self.home / "lists/par/names.txt", "# c\nid\nuserId\nuserid\nuser.name\nitems[]\n")
        write(self.home / "lists/par/top.txt",
              "Top 25 Parameters\n\n?id={payload}\n&page=\ncmd{payload}\ndebug=true\n")
        write(self.home / "sources/par.yaml",
              "name: par\ntype: local\nroot: lists/par\nmodes: [parameter]\nformat: params\n")
        write(self.home / "lists/user/names.txt", "# c\nroot\nADMIN\nadmin\nmario.rossi\n#INTERNAL\n")
        write(self.home / "lists/user/top.txt", "admin\n")
        write(self.home / "sources/user.yaml", "name: user\ntype: local\nroot: lists/user\nmodes: [username]\n")
        self.wl = Wordlist44(self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def words(self, res):
        out = []
        for t in ("easy", "medium", "hard", "impossible"):
            out += lines(res.files[t])
        return out


class TestModes(ModesHome):
    def test_modes_isolated(self):
        self.assertEqual(set(self.wl.modes()), {"webdiscovery", "subdomains", "passwords", "parameter", "username"})
        cwords = {ln.split("\t")[3] for ln in
                  (self.wl.index("webdiscovery"), self.wl.scores_path("webdiscovery").read_text())[1].splitlines()}
        swords = {ln.split("\t")[3] for ln in
                  (self.wl.index("subdomains"), self.wl.scores_path("subdomains").read_text())[1].splitlines()}
        self.assertIn("admin", cwords)
        self.assertIn("index", cwords)         # stem of index.php
        self.assertIn("www", swords)           # WWW lowercased
        self.assertNotIn("index", swords)      # webdiscovery word not in subdomains index
        self.assertNotIn("www", cwords)

    def test_subdomains_lowercase(self):
        write(self.home / "lists/subs/ns.txt", "ns.example.org\n")
        res = self.wl.subdomains()
        allw = self.words(res)
        self.assertIn("ns.example.org", allw)
        self.assertNotIn("ns.example", allw)                        # in no list: .org is not an extension
        self.assertEqual(len(allw), len(set(allw)))
        self.assertLessEqual({"www", "api", "dev", "mail", "admin"}, set(allw))
        self.assertEqual([w for w in allw if w != w.lower()], [])   # nothing upper-case
        self.assertEqual(res.manifest["params"]["mode"], "subdomains")

    def test_passwords(self):
        res = self.wl.passwords()
        allw = self.words(res)
        self.assertEqual({"password", "123456", "qwerty", "admin", "#1love"}, set(allw))
        self.assertTrue(res.out_dir.name.startswith("passwords"))

    def test_parameter(self):
        res = self.wl.parameter()
        # case kept, no stem of user.name, names extracted from ?x= lines, title line dropped
        self.assertEqual(set(self.words(res)),
                         {"id", "userId", "userid", "user.name", "items[]", "page", "cmd", "debug"})
        self.assertEqual(lines(res.files["easy"])[0], "id")      # in both files -> first

    def test_username(self):
        res = self.wl.username()
        # case kept, no stem of mario.rossi, #INTERNAL is not a comment
        self.assertEqual(set(self.words(res)), {"admin", "ADMIN", "root", "mario.rossi", "#INTERNAL"})
        self.assertEqual(lines(res.files["easy"])[0], "admin")   # in both files -> first

    def test_custom_per_mode(self):
        """Shipped *custom.yaml: each mode reads only its own folders, words land in their tier."""
        dirs = {m: f"custom/{m}" for m in self.wl.modes()}
        for y in (ROOT / "sources").glob("*custom.yaml"):
            shutil.copy(y, self.home / "sources")
        for m, d in dirs.items():
            for t in ("easy", "medium", "hard"):
                self.assertTrue((ROOT / d / t).is_dir(), f"{d}/{t}")
                write(self.home / d / t / "mie.txt", f"# c\n{m}-{t}\n")
        wl = Wordlist44(self.home)
        for m in dirs:
            # no word scores 99, so easy/medium/hard hold only the pinned ones
            res = wl.build(m, min_scores={"easy": 99, "medium": 99, "hard": 99})
            for t in ("easy", "medium", "hard"):
                self.assertEqual(lines(res.files[t]), [f"{m}-{t}"])
            self.assertFalse([w for w in lines(res.files["impossible"]) if w.endswith(("-easy", "-medium", "-hard"))])

    def test_custom_no_repetitions(self):
        """A custom word is only in the easiest of its tiers, and adding one doesn't recount anything."""
        shutil.copy(ROOT / "sources/custom.yaml", self.home / "sources")
        write(self.home / "custom/webdiscovery/easy/example.txt", "# niente\n")
        sizes = {"easy": 1, "medium": 1, "hard": 1}             # admin, login, index.php | index
        fp = Wordlist44(self.home).webdiscovery(sizes=sizes).manifest["index"]["fingerprint"]
        write(self.home / "custom/webdiscovery/easy/mie.txt", "index\nnuova.php\n")
        write(self.home / "custom/webdiscovery/hard/mie.txt", "nuova.php\nadmin\naltra\n")
        res = Wordlist44(self.home).webdiscovery(sizes=sizes)
        got = {t: sorted(lines(res.files[t])) for t in res.files}
        self.assertEqual(got, {"easy": ["admin", "index", "nuova.php"], "medium": ["login"],
                               "hard": ["altra", "index.php"], "impossible": []})
        self.assertEqual(res.manifest["index"]["fingerprint"], fp)


class TestCLI(ModesHome):
    def test_update_downloads_and_counts(self):
        code, out = w44(self.home, "update")
        self.assertEqual(code, 0)
        for m in self.wl.modes():
            self.assertIn(f"[{m}]", out)
            self.assertTrue(self.wl.scores_path(m).is_file())
        code, out = w44(self.home, "update", "pw", "--json")     # only the mode of that source
        d = json.loads(out)
        self.assertEqual(([r["name"] for r in d["sources"]], list(d["index"])), (["pw"], ["passwords"]))

    def test_update_goes_on_after_errors(self):
        (self.home / "lists/subs/top.txt").unlink()
        (self.home / "lists/subs").rmdir()
        code, out = w44(self.home, "update", "--json")
        d = json.loads(out)
        self.assertEqual(code, 2)
        self.assertEqual([r["name"] for r in d["sources"] if not r["ok"]], ["subs"])
        self.assertEqual([m for m, i in d["index"].items() if "error" in i], ["subdomains"])
        self.assertEqual(d["index"]["passwords"]["total_words"], 5)

    def test_stats_shows_sources(self):
        code, out = w44(self.home, "stats", "--mode", "subdomains")   # before the first index too
        self.assertEqual(code, 0)
        self.assertIn("\nsubs ", out)
        self.assertNotIn("\npw ", out)
        self.assertIn("w44 update --mode subdomains", out)
        w44(self.home, "update", "--mode", "subdomains")
        d = json.loads(w44(self.home, "stats", "--mode", "subdomains", "--json")[1])
        self.assertEqual([s["name"] for s in d["sources"]], ["subs"])
        self.assertEqual((d["index"]["total_words"], d["simulated_tiers"]["easy"]["words"]), (5, 5))

    def test_removed_commands(self):
        for c in ("index", "sources"):
            with self.assertRaises(SystemExit):
                w44(self.home, c)

    def test_percent(self):
        d = json.loads(w44(self.home, "parameter", "--easy", "25%", "--medium", "50%", "--hard", "0", "--json")[1])
        self.assertEqual([d["tiers"][t]["words"] for t in d["tiers"]], [2, 4, 0, 2])    # 8 words
        write(self.home / "config.yaml", "modes: {parameter: {tiers: {easy: {max_words: 50%}}}}\n")
        self.assertEqual(len(lines(Wordlist44(self.home).parameter().files["easy"])), 4)

    def test_wrong_values(self):
        for args in (["webdiscovery", "--min-score", "easy=abc"], ["webdiscovery", "--easy", "10x"]):
            self.assertEqual(w44(self.home, *args), (1, ""))
        self.assertEqual(w44(self.home / "nope", "stats")[0], 1)
        self.assertEqual(w44(self.home, "webdiscovery", "-o", "/proc/nope")[0], 1)   # no traceback
        for bad in ("encoding: utf-9", "match: '('"):
            write(self.home / "sources/bad.yaml", f"type: local\nroot: x\n{bad}\n")
            self.assertEqual(w44(self.home, "stats")[0], 1)
        (self.home / "sources/bad.yaml").unlink()
        for bad in ("tiers: {easy: 5000}\n", "- tiers\n"):
            write(self.home / "config.yaml", bad)
            self.assertEqual(w44(self.home, "stats")[0], 1)

    def test_empty_sections_keep_the_defaults(self):
        write(self.home / "config.yaml", "index: {workers: 2}\nscoring:\ntiers:\n  easy:\nfiles:\n  exclude:\n")
        self.assertEqual(w44(self.home, "webdiscovery", "--json")[0], 0)
        self.assertEqual(load_config(self.home)["tiers"], DEFAULTS["tiers"])

    @unittest.skipIf(sys.version_info < (3, 11), "PYTHONSAFEPATH")
    def test_launcher_ignores_modules_in_the_current_folder(self):
        write(self.home / "cwd/http.py", "raise SystemExit('eseguito')\n")
        r = subprocess.run([str(ROOT / "bin/w44"), "--home", str(self.home), "-q", "stats"],
                           cwd=self.home / "cwd", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class TestFetch(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="w44fetch-"))
        write(self.home / "config.yaml", "index: {workers: 2}\nhttp: {retries: 2, timeout: 5}\ngit: {parallel: 1}\n" + BIG_TIERS)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def serve(self, handler) -> str:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}"

    def test_ctrl_c_stops_the_downloads(self):
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if len(hits) == 3:
                    os.kill(os.getpid(), signal.SIGINT)
                time.sleep(.3)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"x\n")

            def log_message(self, *a):
                pass

        old = signal.signal(signal.SIGINT, signal.default_int_handler)      # ignored if run in background
        self.addCleanup(signal.signal, signal.SIGINT, old)
        url = self.serve(Handler)
        write(self.home / "sources/h.yaml", f"type: http\nfiles: [{', '.join(f'{url}/{i}.txt' for i in range(40))}]\n")
        write(self.home / "sources/z.yaml", "type: local\nroot: lists\n")
        wl = Wordlist44(self.home)
        with self.assertRaises(KeyboardInterrupt):
            wl.update()
        self.assertLess(len(hits), 20)
        self.assertFalse(is_fetched(wl.home, wl.cfg, wl.sources[0]))    # a part of the files is not the source
        self.assertFalse((self.home / "data/state/z.json").exists())    # the next source has not started

    def test_http(self):
        pages, seen = {"/a.txt": b"alfa\n", "/b.txt": b"beta\n", "/cut.txt": b"gamma\ndelta\n"}, []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = pages.get(self.path)
                self.send_response(200 if body else 404)
                self.send_header("Content-Length", str(len(body or b"")))
                self.end_headers()
                first = self.path not in seen
                seen.append(self.path)
                self.wfile.write((body or b"")[:7 if self.path == "/cut.txt" and first else None])

            def log_message(self, *a):
                pass

        url = self.serve(Handler)
        yaml = f"type: http\nfiles: [{url}/a.txt, {url}/cut.txt, {url}/gone.txt]\n"
        write(self.home / "sources/h.yaml", yaml)
        wl = Wordlist44(self.home)
        res = wl.update()[0]
        self.assertFalse(res["ok"])                              # one missing file is reported...
        self.assertIn("1 file su 3", res["error"])
        self.assertTrue(is_fetched(wl.home, wl.cfg, wl.sources[0]))     # ...but the others are kept
        root = self.home / "data/sources/h"
        self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()},
                         {"a.txt": pages["/a.txt"], "cut.txt": pages["/cut.txt"]})   # not truncated
        write(self.home / "sources/h.yaml", yaml.replace("gone", "b"))   # edited YAML: fetched again
        self.assertIn("beta", lines(Wordlist44(self.home).webdiscovery().files["easy"]))
        shutil.rmtree(root)                                      # deleted by hand: downloaded again
        self.assertIn("beta", lines(Wordlist44(self.home).webdiscovery().files["easy"]))
        write(self.home / "sources/h.yaml", f"type: http\nfiles: [{url}/a.txt, {url}/altro/a.txt]\n")
        self.assertIn("name:", Wordlist44(self.home).update()[0]["error"])      # not one over the other

    def test_git(self):
        repo = self.home / "repo"
        write(repo / "lists/a.txt", "alfa\n")
        (repo / "lists/link.txt").symlink_to("/etc/hostname")
        (repo / "etc").symlink_to("/etc")
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@localhost"]
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
            subprocess.run(git + cmd, check=True)
        write(self.home / "sources/g.yaml", f"url: file://{repo}\npaths: [lists, etc]\n")
        wl = Wordlist44(self.home)
        self.assertTrue(wl.update()[0]["ok"])
        self.assertEqual([f["file"] for f in wl.index()["file_list"]], ["lists/a.txt"])   # no links out
        write(self.home / "data/sources/g/.git/index.lock", "")          # left by a killed git
        write(repo / "lists/a.txt", "beta\n")
        subprocess.run(git + ["commit", "-qam", "y"], check=True)
        res = wl.update()[0]
        self.assertTrue(res["ok"] and res["changed"], res)
        self.assertEqual(lines(wl.webdiscovery().files["easy"]), ["beta"])
        mine = self.home / "mine"                                        # w44 in a git hook of another repo
        subprocess.run(["git", "init", "-q", str(mine)], check=True)
        before = (mine / ".git/config").read_text()
        with mock.patch.dict(os.environ, {"GIT_DIR": str(mine / ".git")}):
            self.assertTrue(wl.update()[0]["ok"])
        self.assertEqual((mine / ".git/config").read_text(), before)


class TestUnits(unittest.TestCase):
    def test_stem_of(self):
        self.assertEqual(stem_of("index.php"), "index")
        self.assertEqual(stem_of("admin/login.jsp"), "admin/login")
        self.assertEqual(stem_of("index.%EXT%"), "index")
        self.assertIsNone(stem_of(".env"))
        self.assertIsNone(stem_of("v1.2"))
        self.assertIsNone(stem_of("admin"))

    def test_sparse_patterns(self):
        src = parse_source({"name": "x", "url": "u", "paths": ["Wordlists/api.txt", "A/B"]}, Path("x.yaml"))
        self.assertEqual(sparse_patterns(src), ["/A/B", "/Wordlists/api.txt"])
        src = parse_source({"name": "x", "url": "u"}, Path("x.yaml"))
        self.assertIsNone(sparse_patterns(src))

    def test_default_tiers(self):
        """Shipped config.yaml and the built-in defaults agree; every mode leaves something to impossible."""
        cfg = load_config(ROOT)
        for m in MODES:
            tiers = mode_cfg(cfg, m)["tiers"]
            self.assertEqual(tiers, mode_cfg(DEFAULTS, m)["tiers"], m)
            pct = [float(tiers[t]["max_words"].rstrip("%")) for t in ("easy", "medium", "hard")]
            self.assertEqual(pct, sorted(pct), m)
            self.assertLess(sum(pct), 100, m)

    def test_tier_count_and_percent(self):
        self.assertIsNone(tier_count(None, 100))
        self.assertEqual(tier_count(50, 100), 50)
        self.assertEqual(tier_count("10%", 1000), 100)
        self.assertEqual(tier_count("12.5%", 1000), 125)
        self.assertEqual(_norm_max_words("20k"), 20000)
        self.assertEqual(_norm_max_words("10%"), "10%")
        self.assertIsNone(_norm_max_words(None))
        self.assertEqual(_norm_max_words("32.3k"), 32300)               # 32.3 * 1000 = 32299.999...

    def test_split_memory(self):
        for free, want in ((24 << 20, "1048576K"), (4 << 20, "262144K")):      # KB: at most half of the free memory
            with mock.patch("wordlist44.indexer.memory", return_value=(32 << 20, free)):
                self.assertEqual(_split_memory("25%", 8), want)
        with mock.patch("wordlist44.indexer.memory", return_value=(0, 0)):      # not Linux
            self.assertEqual(_split_memory("25%", 8), "3%")
        self.assertEqual(_split_memory("4G", 8), "524288K")
        with self.assertRaises(W44Error):
            _split_memory("tanta", 8)

    def test_top_level_include_exclude(self):
        src = parse_source({"url": "u", "exclude": ["*.bak"], "paths": ["a", {"path": "b", "exclude": []}]}, Path("x.yaml"))
        self.assertEqual([p.exclude for p in src.paths], [["*.bak"], []])

    def test_paths_as_a_string(self):
        src = parse_source({"url": "u", "paths": "lists/a.txt"}, Path("x.yaml"))
        self.assertEqual([p.path for p in src.paths], ["lists/a.txt"])

    def test_home_in_paths(self):
        self.assertEqual(output_root(Path("/x"), {"paths": {"output": "~/liste"}}), Path.home() / "liste")


if __name__ == "__main__":
    unittest.main()
