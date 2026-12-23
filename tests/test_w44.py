"""Tests with small local sources. Run:  python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path

from wordlist44 import Wordlist44
from wordlist44.normalize import Normalizer, stem_of
from wordlist44.sources import sparse_patterns
from wordlist44.config import parse_source, tier_count, _norm_max_words


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text).lstrip())


def lines(p) -> list[str]:
    return Path(p).read_text().splitlines()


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
        import io, json, tarfile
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
        write(self.home / "lists/u/users.txt", "root\nbob\n")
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
        write(self.home / "lists/c/top.txt", "# Generated 2021\nn,label\n9,ct-www\n5,ct-mail\n")
        write(self.home / "sources/c.yaml", "name: c\ntype: local\nroot: lists/c\nformat: csv\n"
              "column: 2\nskip_header: true\n")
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

    def test_csv_header_after_comment(self):
        c = self.corpus()
        self.assertEqual((c.get("ct-www"), c.get("ct-mail")), (1, 1))
        self.assertNotIn("label", c)

    def test_stems(self):
        c = self.corpus()
        self.assertEqual(c["index"], 2)              # a/one "index" + a/two stem of index.php
        self.assertEqual(c["/admin/login"], 1)       # stem of /admin/login.php (nikto)
        self.assertEqual(c["wpcore-file"], 2)        # count: folder -> app1 (3 files) + app2 = 2 votes


class TestModes(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="w44modes-"))
        write(self.home / "config.yaml", "index: {workers: 2}\n")
        write(self.home / "lists/web/common.txt", "admin\nlogin\nindex.php\n")
        write(self.home / "sources/web.yaml", "name: web\ntype: local\nroot: lists/web\nmodes: [webdiscovery]\n")
        # subdomain labels, some upper-case to prove the mode lowercases
        write(self.home / "lists/subs/top.txt", "WWW\nAPI\nDev\nmail\nadmin\n")
        write(self.home / "sources/subs.yaml",
              "name: subs\ntype: local\nroot: lists/subs\nmodes: [subdomains]\n")
        write(self.home / "lists/pw/common.txt", "password\n123456\nqwerty\nadmin\n")
        write(self.home / "sources/pw.yaml", "name: pw\ntype: local\nroot: lists/pw\nmodes: [passwords]\n")
        write(self.home / "lists/par/names.txt", "# c\nid\nuserId\nuserid\nuser.name\nitems[]\n")
        write(self.home / "lists/par/top.txt",
              "Top 25 Parameters\n\n?id={payload}\n&page=\ncmd{payload}\ndebug=true\n")
        write(self.home / "sources/par.yaml",
              "name: par\ntype: local\nroot: lists/par\nmodes: [parameter]\nformat: params\n")
        self.wl = Wordlist44(self.home)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def words(self, res):
        out = []
        for t in ("easy", "medium", "hard", "impossible"):
            out += lines(res.files[t])
        return out

    def test_modes_isolated(self):
        self.assertEqual(set(self.wl.modes()), {"webdiscovery", "subdomains", "passwords", "parameter"})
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
        res = self.wl.subdomains()
        allw = self.words(res)
        self.assertEqual(len(allw), len(set(allw)))
        self.assertLessEqual({"www", "api", "dev", "mail", "admin"}, set(allw))
        self.assertEqual([w for w in allw if w != w.lower()], [])   # nothing upper-case
        self.assertEqual(res.manifest["params"]["mode"], "subdomains")

    def test_passwords(self):
        res = self.wl.passwords()
        allw = self.words(res)
        self.assertLessEqual({"password", "123456", "qwerty", "admin"}, set(allw))
        self.assertTrue(res.out_dir.name.startswith("passwords"))

    def test_parameter(self):
        res = self.wl.parameter()
        # case kept, no stem of user.name, names extracted from ?x= lines, title line dropped
        self.assertEqual(set(self.words(res)),
                         {"id", "userId", "userid", "user.name", "items[]", "page", "cmd", "debug"})
        self.assertEqual(lines(res.files["easy"])[0], "id")      # in both files -> first

    def test_custom_per_mode(self):
        """Shipped *custom.yaml: each mode reads only its own folders, words land in their tier."""
        root = Path(__file__).resolve().parent.parent
        dirs = {m: f"custom/{m}" for m in self.wl.modes()}
        for y in (root / "sources").glob("*custom.yaml"):
            shutil.copy(y, self.home / "sources")
        for m, d in dirs.items():
            for t in ("easy", "medium", "hard"):
                self.assertTrue((root / d / t).is_dir(), f"{d}/{t}")
                write(self.home / d / t / "mie.txt", f"# c\n{m}-{t}\n")
        wl = Wordlist44(self.home)
        for m in dirs:
            # no word scores 99, so easy/medium/hard hold only the pinned ones
            res = wl.build(m, min_scores={"easy": 99, "medium": 99, "hard": 99})
            for t in ("easy", "medium", "hard"):
                self.assertEqual(lines(res.files[t]), [f"{m}-{t}"])
            self.assertFalse([w for w in lines(res.files["impossible"]) if w.endswith(("-easy", "-medium", "-hard"))])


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

    def test_tier_count_and_percent(self):
        self.assertIsNone(tier_count(None, 100))
        self.assertEqual(tier_count(50, 100), 50)
        self.assertEqual(tier_count("10%", 1000), 100)
        self.assertEqual(tier_count("12.5%", 1000), 125)
        self.assertEqual(_norm_max_words("20k"), 20000)
        self.assertEqual(_norm_max_words("10%"), "10%")
        self.assertIsNone(_norm_max_words(None))


if __name__ == "__main__":
    unittest.main()
