# wordlist44

Prende **tante wordlist dal web** (SecLists, Assetnote, OneListForAll, Trickest, dirsearch, …),
conta in quanti file compare ogni parola e genera **4 file senza sovrapposizioni**, dal più
probabile al meno probabile: `easy.txt`, `medium.txt`, `hard.txt`, `impossible.txt`.

È un **puro aggregatore**: non inventa parole. Nessuna permutazione, nessuna parola "simile",
nessun dizionario di lingua, nessuna estensione aggiunta — solo le parole che stanno davvero nelle
liste, ordinate per frequenza.

Cinque **mode** in stile gobuster, ognuno con le sue repo e il suo indice. Le liste sono legate al mode:

| mode | cosa genera | default di easy / medium / hard |
|---|---|---|
| `webdiscovery` (default) | path / content discovery web | 0,1% / 1,9% / 38% |
| `subdomains` | label di sottodominio (per `FUZZ.dominio`, output minuscolo) | 0,1% / 1,4% / 13,5% |
| `passwords` | password | 0,1% / 1,9% / 48% |
| `parameter` | nomi di parametri HTTP (parameter discovery, per `?FUZZ=valore`) | 1% / 9% / 70% |
| `username` | nomi utente (login web, SSH, Active Directory): di default, di servizio, `mario`, `mrossi`, `mario.rossi` | 0,1% / 2% / 34% |

Dipendenze: solo Python ≥ 3.9, PyYAML, `git` e GNU coreutils (`sort`, `grep`, `cut`).

> Strumento per test autorizzati sui **tuoi** servizi (stessa categoria di SecLists/gobuster/ffuf).

## Installazione

Senza installare nulla si usa `bin/w44`. Con `pip install -e .` diventano disponibili il comando
`w44` e il modulo `wordlist44` per gli altri progetti.

## Uso rapido

```bash
w44 webdiscovery                      # al primo giro scarica e indicizza il mode webdiscovery
w44 subdomains                        # label di sottodominio (minuscole)
w44 passwords                         # candidati password
w44 parameter                         # nomi di parametri HTTP
w44 username                          # nomi utente

w44 webdiscovery --easy 2000 --medium 20k --hard 300k   # dimensioni su misura
w44 parameter --easy 1% --medium 10% --hard 30%         # in percentuale delle parole del mode
w44 webdiscovery --min-score easy=25                    # solo parole in >=25 file in easy

w44 update                            # aggiorna le sorgenti e ricalcola le frequenze
w44 stats --mode subdomains           # sorgenti del mode, punteggi e simulazione dei 4 file
```

I file finiscono in `output/<mode>-<hash>/` (`base-<hash>` per webdiscovery); `output/latest` punta
all'ultima build. Rilanciare lo stesso build (stessi parametri, sorgenti invariate) restituisce
subito la build già pronta.

## Comandi

| comando | cosa fa |
|---|---|
| `w44 webdiscovery` / `subdomains` / `passwords` / `parameter` / `username` | generano i 4 file del rispettivo mode |
| `w44 update [nome…] [--mode M] [--missing] [--force]` | scarica o aggiorna le sorgenti (git shallow e sparse, HTTP condizionale), poi ricalcola le frequenze dei mode in cui qualcosa è cambiato (`--force`: comunque) |
| `w44 stats [--mode M] [--easy N …]` | le sorgenti del mode (versione, data, file usati, errori), quante parole per punteggio e come verrebbero divise |

Senza opzioni `update` lavora su tutti i mode; `stats` mostra webdiscovery.

<details>
<summary>Opzioni dei cinque mode</summary>

`--easy/--medium/--hard N` (dimensione del tier: 3000, 20k, 1.5m oppure 10%), `--min-score TIER=N`
(punteggio minimo per entrare, ripetibile), `-o/--out DIR`, `--update` (aggiorna prima le sorgenti),
`--force` (rigenera anche se una build identica esiste), `--json` (manifest su stdout),
`--paths` (stampa solo `tier<TAB>percorso`).
</details>

## Come funziona la frequenza

Ogni file selezionato dà **+1** (o il `weight` della sorgente) a ogni parola distinta che contiene.
Una parola presente in 2 file di SecLists e 1 di Assetnote vale 3. Le parole si ordinano per
punteggio (a pari punteggio: più repo diverse, poi posizione più alta nelle liste) e riempiono
easy → medium → hard; `impossible` prende tutto il resto.

Le copie non devono gonfiare i voti:

- file con **le stesse identiche parole** contano una volta sola;
- una lista **quasi identica** (Jaccard ≥ 0.9) in un'altra repo — es. leaky-paths copiato dentro
  fuzz4bounty — conta 0: le sue parole restano disponibili ma non prendono punti.

`w44 stats` mostra per ogni sorgente quanti file sono stati usati, identici o quasi-duplicati.

## Normalizzazione

Prima di contarla, ogni riga passa per pochi passaggi (in `config.yaml` → `normalize`):

1. **trim** degli spazi a inizio/fine;
2. **commenti** (riga che inizia con `#`) scartati; tra password e nomi utente solo `# ` con lo
   spazio, perché `#1love` è una password vera e `#INTERNAL` un utente vero;
3. **schema URL** rimosso tenendo il resto: `http://host/x` → `host/x` (`strip_scheme`);
4. **lowercase** se attivo — forzato solo per `subdomains` (il DNS è case-insensitive).

Nient'altro: slash, spazi interni, lunghezza, caratteri non-ASCII **non** vengono toccati (le righe
passano come sono, anche con byte non UTF-8, es. i path cinesi in GBK). Una riga con un TAB viene
scartata: l'indice è un TSV e un TAB la corromperebbe. Lo stesso vale per i byte NUL. Password,
parametri e nomi utente tengono anche lo schema (`strip_scheme: false`).

Conteggio dello **stem**: un file con `index.php` conta anche per `index` (`stem_counts`,
solo in webdiscovery). I segnaposto `%EXT%` di dirsearch non finiscono nell'output.

## Le dimensioni dei 4 file

In `config.yaml`, sezione `tiers`: `max_words` (quante parole) e `min_score` (in quanti file deve
comparire per entrare). Da CLI: `--easy 3000 --medium 30k --hard 1m --min-score easy=25`. Per
scegliere i numeri usa `w44 stats`. Cambiare i valori rigenera i 4 file **senza** ricalcolare le
frequenze. Ogni mode ha i suoi default (vedi tabella in cima e `modes:` in `config.yaml`).

### I default

Con `w44 <mode>` senza opzioni, easy + medium + hard insieme sono la **lista completa** del mode:

- tutte le parole con almeno 2 punti;
- tra quelle con 1 punto solo, le prime di ogni lista (nella tabella, "testa di ogni lista").

In `impossible` resta la coda delle liste enormi: parole viste una volta sola e in fondo alla loro
lista, più quelle delle sorgenti a peso 0.

| mode | easy | medium | hard | impossible | testa di ogni lista |
|---|---:|---:|---:|---:|---:|
| `webdiscovery` | 0,1% (56k) | 1,9% (1,1M) | 38% (21,3M) | 60% (33,6M) | 45.000 parole |
| `subdomains` | 0,1% (21k) | 1,4% (298k) | 13,5% (2,9M) | 85% (18,1M) | 270.000 |
| `passwords` | 0,1% (63k) | 1,9% (1,2M) | 48% (30M) | 50% (31,3M) | 125.000 |
| `parameter` | 1% (6k) | 9% (55k) | 70% (426k) | 20% (122k) | 100.000 |
| `username` | 0,1% (11k) | 2% (223k) | 34% (3,8M) | 63,9% (7,1M) | 490.000 |

### In percentuale

Dove va un numero di parole si può scrivere una **percentuale** delle parole totali del mode (il
totale lo mostra `w44 stats --mode M`). Se `parameter` ha 600.000 parole:

```bash
w44 parameter --easy 1% --medium 10% --hard 30%
```

| file | chiesto | parole |
|---|---|---:|
| `easy.txt` | 1% | 6.000 |
| `medium.txt` | 10% | 60.000 |
| `hard.txt` | 30% | 180.000 |
| `impossible.txt` | il resto | 354.000 |

Vale in tutti e cinque i mode, anche insieme ai numeri assoluti, e in tutti questi punti:

```bash
w44 passwords --easy 10k --medium 1% --hard 5%         # numeri e percentuali insieme
w44 stats --mode parameter --easy 1% --medium 10%      # prova: mostra la divisione, non scrive file
```

```yaml
modes:                         # config.yaml: il default di un mode
  parameter:
    tiers:
      easy: {max_words: 1%}
```

```python
wl.parameter(sizes={"easy": "1%", "medium": "10%"})    # da Python
```

Nei mode grandi anche l'1% è tanto: webdiscovery ha circa 56 milioni di parole, quindi 560.000.

## Le tue liste: `custom/`

Metti un file `.txt`, una parola per riga e con il nome che vuoi, nella cartella del **mode** e del
**livello** in cui deve uscire:

```
custom/
├── webdiscovery/   easy/  medium/  hard/
├── subdomains/     easy/  medium/  hard/
├── passwords/      easy/  medium/  hard/
├── parameter/      easy/  medium/  hard/
└── username/       easy/  medium/  hard/
```

| lista in | le parole escono in |
|---|---|
| `custom/webdiscovery/easy/mie.txt` | `easy.txt` di `w44 webdiscovery` |
| `custom/passwords/medium/azienda.txt` | `medium.txt` di `w44 passwords` |
| `custom/subdomains/hard/cliente.txt` | `hard.txt` di `w44 subdomains` |

```bash
printf 'gestionale\nportale-clienti\n' > custom/webdiscovery/easy/mie.txt
w44 webdiscovery               # le due parole ora sono in easy.txt, e solo lì
```

**Nessuna ripetizione**: una parola che sta sia nelle tue liste sia nelle repo esce una volta sola, in uno
solo dei 4 file.

- Se per frequenza era più in basso, la parola sale: `gestionale` passa da medium a easy e in medium
  non c'è più.
- Se era già più in alto resta dov'è: `admin` in `custom/webdiscovery/hard/` rimane in easy.
- Se è in più cartelle vince la più facile: easy, poi medium, poi hard.

Le parole che salgono e quelle nuove si aggiungono alla dimensione del file: un easy da 5.000 con
queste due arriva a 5.002. Non votano nella frequenza, quindi dopo ogni modifica basta rilanciare
`w44 <mode>`: rifà i 4 file senza ricalcolare le frequenze. Per `impossible` non c'è una cartella,
perché raccoglie tutto il resto.

Le righe che iniziano con `#` sono commenti (tra password e nomi utente solo `# ` con lo spazio). I
tuoi file restano fuori da git, tranne gli `example.txt`: usa un altro nome.

Per fare lo stesso con una lista che non è tua c'è `pin` nel YAML della sorgente: `pin: medium`
sulla sorgente intera o su una singola voce di `paths`.

## Sorgenti incluse

Una sorgente = un file in `sources/`. Stato dal vivo con `w44 stats --mode M`; censimento ragionato
per mode in [docs/REPOS.md](docs/REPOS.md). Attive: **47** webdiscovery, **16** subdomains, **8** passwords, **22** parameter,
**29** username (3 disattivate: `language-dirbusting`, `metasploit-wmap`, `seclists-dutch`).

Ogni lista sta nel mode della sua categoria; una parola invece può stare in più mode (`admin` è un path, un
utente e una password). Se una repo ha liste di vari tipi c'è un YAML per mode (`emadshanab-dir-wordlists` per
i path, `parameter-emadshanab` per i parametri), e dalle liste miste si legge solo la parte giusta: di
`utente:password` l'utente va in username e la password in passwords. Le liste che non servono a nessun mode
(payload, file di sistema, dizionari di lingua...) restano fuori: il motivo è nel loro YAML.

<details>
<summary><b>webdiscovery</b> — 47 sorgenti</summary>

- [api-documentation-wordlist](https://github.com/z5jt/API-documentation-Wordlist) — endpoint di documentazione API (swagger, openapi...)
- [api-wordlist](https://github.com/chrislockard/api_wordlist) — API seen in wild, common paths, objects, actions
- [assetnote](https://wordlists.assetnote.io/) — Assetnote automated + manual (httparchive_*, php, aspx, jsp, html, ...)
- [auto-wordlists](https://github.com/carlospolop/Auto_Wordlists) — http dirs/api routes realworld
- [bbfuzzing](https://github.com/reewardius/bbFuzzing.txt) — bbFuzzing, fuzzing, iis, top (molti `.git/config` e `.env` in sottocartelle)
- [bl4de-dictionaries](https://github.com/bl4de/dictionaries) — admin panels, starter, wordlist
- [bruteforce-lists](https://github.com/random-robbie/bruteforce-lists) — file per estensione, config, backup, tecnologie
- [commonspeak2](https://github.com/assetnote/commonspeak2-wordlists) — wordswithext + routes
- `custom` — liste personali (cartella custom/webdiscovery/)
- [directory-payload-list](https://github.com/Proviesec/directory-payload-list) — admin, backup, config, git, swagger, full
- [dirsearch](https://github.com/maurosoria/dirsearch) — db/dicc.txt
- [emadshanab-dir-wordlists](https://github.com/emadshanab/DIR-WORDLISTS) — liste di directory raccolte
- [emadshanab-wordlists2011](https://github.com/emadshanab/WordLists-20111129) — Directories/Filenames (All/Common/Extra/Crazy)
- [ffw-content-discovery](https://github.com/koaj/ffw-content-discovery) — Funny Fuzzing Wordlist
- [from-robots-with-love](https://github.com/whoot/from-robots-with-love) — robots.txt dei top 100k siti
- [fuzz-txt](https://github.com/Bo0oM/fuzz.txt) — path e file sensibili/pericolosi per content discovery
- [fuzz4bounty](https://github.com/0xPugal/fuzz4bounty) — discovery, fuzz4bounty, technologies
- [fuzzdb](https://github.com/fuzzdb-project/fuzzdb) — discovery/predictable-filepaths
- [fuzzdicts](https://github.com/TheKingOfDuck/fuzzDicts) — directoryDicts (dizionari webapp, molto popolare)
- [hacking-apis](https://github.com/hAPI-hacker/Hacking-APIs) — api_superlist, fintech, healthcare, versions, api docs
- [hacktivistro](https://github.com/HacktivistRO/Bug-Bounty-Wordlists) — api endpoints + common-crawling paths
- [hfuzz](https://github.com/thehlopster/hfuzz) — lista da risultati reali di fuzzing + fonti affidabili
- [insightglacier](https://github.com/insightglacier/Dictionary-Of-Pentesting) — Files/ (dir, backstage, dirbuster, robots)
- [jhaddix-content-discovery](https://gist.github.com/jhaddix/b80ea67d85c13206125806f0828f4d10) — content_discovery_all.txt
- [kali-dirb](http://dirb.sourceforge.net/) — dirb wordlists locali (/usr/share/dirb/wordlists)
- [karanxa](https://github.com/Karanxa/Bug-Bounty-Wordlists) — file/dir leaked, backup, php/asp/jsp files
- [kiterunner](https://github.com/assetnote/kiterunner) — routes-small (route API osservate)
- [kkrypt0nn](https://github.com/kkrypt0nn/wordlists) — wordlists/discovery
- [leaky-paths](https://github.com/ayoubfathi/leaky-paths) — path sensibili di API, devops, framework
- [nikto](https://github.com/sullo/nikto) — program/databases/db_tests (URI dei check)
- [nu11pointer-fuzzlists](https://github.com/nu11pointer/fuzzlists) — Discovery (paths, file leaked, well-known)
- [octayus](https://github.com/OctaYus/Wordlists) — fuzz_wordlist, wordlist, jsp, api, graphql, nextjs
- [onelistforall](https://github.com/six2dez/OneListForAll) — dict/*_short (content discovery curato)
- [opendoor](https://github.com/stanislav-web/OpenDoor) — data/directories.dat (path dello scanner OpenDoor, pannelli admin compresi)
- [orwagodfather](https://github.com/orwagodfather/WordList) — fuzz, aspx, jsp, jsf, iis, pl, cgi-bin, apac
- [robotsdisallowed](https://github.com/danielmiessler/RobotsDisallowed) — top robots.txt disallow
- [samlists](https://github.com/the-xentropy/samlists) — sam-gh-directories / sam-gh-files
- [seclists](https://github.com/danielmiessler/SecLists) — Discovery/Web-Content (raft, DirBuster, common, big, quickhits, CMS, api, ...)
- [subdirectories-discover](https://github.com/aels/subdirectories-discover) — dsplusleakypaths, dsstorewordlist
- [trickest](https://github.com/trickest/wordlists) — robots (path più frequenti nei robots.txt)
- [ultimate-discovery](https://github.com/ViktorMares/ultimate_discovery) — ViktorMares/ultimate_discovery
- [web-fuzz-wordlists](https://github.com/kaimi-io/web-fuzz-wordlists) — file manager e pannelli web (adminer, phpmyadmin, ...)
- [web-fuzzing-box](https://github.com/gh0stkey/Web-Fuzzing-Box) — Dir (Wooyun, Yujian, Burpsuite)
- [webapp-wordlists](https://github.com/p0dalirius/webapp-wordlists) — file per ogni versione di webapp comuni
- [wfuzz](https://github.com/xmendez/wfuzz) — wordlist/general + wordlist/vulns
- [xajkep](https://github.com/xajkep/wordlists) — discovery (php/asp/jsp/backup files, robots, urlteam dirs)
- [yassine-bug-bounty](https://github.com/YA551N3/Bug-Bounty-Wordlists) — content_discovery_all, Mendix, file leaked
</details>

<details>
<summary><b>subdomains</b> — 16 sorgenti</summary>

- [subdomains-altdns](https://github.com/infosec-au/altdns) — words.txt (label comuni dev/staging/stage/...)
- [subdomains-assetnote](https://wordlists.assetnote.io/) — best-dns-wordlist, 2m-subdomains, httparchive_subdomains
- [subdomains-commonspeak2](https://github.com/assetnote/commonspeak2-wordlists) — subdomains/subdomains.txt (~485k, da BigQuery/certificati)
- [subdomains-ct](https://github.com/internetwache/CT_subdomains) — top-100/1000/10000/100000 (label da Certificate Transparency, per frequenza)
- `subdomains-custom` — liste personali (cartella custom/subdomains/)
- [subdomains-dnscan](https://github.com/rbsec/dnscan) — subdomains-100/500/1000/10000 (liste DNS ordinate per frequenza)
- [subdomains-dnspop](https://github.com/bitquark/dnspop) — subdomini più popolari (liste ordinate per frequenza)
- [subdomains-fuzzdb](https://github.com/fuzzdb-project/fuzzdb) — discovery/dns (alexaTop1m + dnsmap common subdomains)
- [subdomains-knock](https://github.com/guelfoweb/knock) — knockpy/wordlist/wordlist.txt (~10k, lista dello scanner knockpy)
- [subdomains-n0kovo](https://github.com/n0kovo/n0kovo_subdomains) — subdomini brevi da scansioni internet-wide
- [subdomains-octayus](https://github.com/OctaYus/Wordlists) — subdomains.txt (lista DNS compatta)
- [subdomains-probable](https://github.com/zzzteph/probable_subdomains) — words_{1000,10k,100k,1m} (label da Certificate Transparency, tier per probabilità)
- [subdomains-rapiddns](https://github.com/RapidDNS/ranked-subdomain-wordlists) — top-100/1000/10000/100000/1M (per frequenza nei dati DNS di RapidDNS)
- [subdomains-seclists](https://github.com/danielmiessler/SecLists) — subdomains-top1million, bitquark, deepmagic, shubs, n0kovo...
- [subdomains-subbrute](https://github.com/TheRook/subbrute) — names.txt (classica lista DNS per brute force)
- [subdomains-trickest](https://github.com/trickest/wordlists) — inventory/subdomains (osservati su programmi reali)
</details>

<details>
<summary><b>passwords</b> — 17 sorgenti</summary>

- [passwords-beeswax](https://github.com/really-gabagool/beeswax) — password provate dai bot su honeypot SSH e Telnet, in ordine di frequenza
- `passwords-custom` — liste personali (cartella custom/passwords/)
- [passwords-defaultcreds](https://github.com/ihebski/DefaultCreds-cheat-sheet) — password di default di apparati e software
- [passwords-duyet](https://github.com/duyet/bruteforce-database) — password vere di un forum (sktorrent) e raccolte da 2 milioni
- [passwords-fuzzdicts](https://github.com/TheKingOfDuck/fuzzDicts) — password più usate in Cina e di default di apparati IoT e firewall
- [passwords-ignis](https://github.com/ignis-sec/Pwdb-Public) — password da breach, ordinate per frequenza (ignis 1K→1M)
- [passwords-insightglacier](https://github.com/insightglacier/Dictionary-Of-Pentesting) — password deboli cinesi e aziendali, di SSH, RDP, SQL Server e SMB
- [passwords-jeanphorn](https://github.com/jeanphorn/wordlist) — passwords: comuni, SSH, database, FTP, IoT, web
- [passwords-kkrypt0nn](https://github.com/kkrypt0nn/wordlists) — wordlists/passwords
- [passwords-nu11pointer](https://github.com/nu11pointer/fuzzlists) — Passwords: dizionario di sqlmap, John, Nmap, default di servizi
- [passwords-nuclei](https://github.com/projectdiscovery/nuclei-templates) — helpers/wordlists: password di SSH e MySQL
- [passwords-probable](https://github.com/berzerk0/Probable-Wordlists) — Real-Passwords (ordinate per probabilità)
- [passwords-rockyou2025](https://github.com/josuamarcelc/common-password-list) — rockyou + split 2025 (plain txt)
- [passwords-scipag](https://github.com/scipag/password-list) — password da leak per paese, dominio e organizzazione, ordinate per popolarità
- [passwords-seclists](https://github.com/danielmiessler/SecLists) — Passwords/ (rockyou, top-*, common, leaked, default-creds, honeypot…)
- [passwords-statistically-likely](https://github.com/insidetrust/statistically-likely-usernames) — password aziendali deboli in 5 lingue (stagioni, mesi, anni)
- [passwords-web-fuzzing-box](https://github.com/gh0stkey/Web-Fuzzing-Box) — Brute: password di SSH, FTP, Telnet, router, Wi-Fi e webshell
</details>

<details>
<summary><b>parameter</b> — 23 sorgenti</summary>

- [parameter-arjun](https://github.com/s0md3v/Arjun) — arjun/db small/medium/large (liste dello scanner Arjun)
- [parameter-assetnote](https://wordlists.assetnote.io/) — httparchive_parameters_top_1m (parametri da HTTPArchive)
- [parameter-auto-wordlists](https://github.com/carlospolop/Auto_Wordlists) — http_params_realworld (~350k parametri osservati)
- [parameter-bl4de](https://github.com/bl4de/dictionaries) — urlparams.txt
- [parameter-bruteforce-lists](https://github.com/random-robbie/bruteforce-lists) — params.txt
- `parameter-custom` — liste personali (cartella custom/parameter/)
- [parameter-emadshanab](https://github.com/emadshanab/DIR-WORDLISTS) — params, parameters_h1
- [parameter-ffw-content-discovery](https://github.com/koaj/ffw-content-discovery) — parameters.txt
- [parameter-fuzz4bounty](https://github.com/0xPugal/fuzz4bounty) — discovery/parameter, parameters-names
- [parameter-fuzzdb](https://github.com/fuzzdb-project/fuzzdb) — CommonDebugParamNames (parametri di debug)
- [parameter-fuzzdicts](https://github.com/TheKingOfDuck/fuzzDicts) — paramDict (AllParam, parameter, vars) + top parametri RCE
- [parameter-insightglacier](https://github.com/insightglacier/Dictionary-Of-Pentesting) — HTTP/parameter.txt
- [parameter-nu11pointer](https://github.com/nu11pointer/fuzzlists) — Fuzzing/params, params_open_redirect
- [parameter-nuclei](https://github.com/projectdiscovery/nuclei-templates) — helpers/wordlists/params.txt
- [parameter-param-miner](https://github.com/PortSwigger/param-miner) — resources: params, assetnote-params, wafparams (estensione Burp)
- [parameter-parameth](https://github.com/maK-/parameth) — lists/ (backslash-powered-scanner, wordpress, typo3, symfony)
- [parameter-parampampam](https://github.com/Bo0oM/ParamPamPam) — params, params_big (liste dello scanner ParamPamPam)
- [parameter-samlists](https://github.com/the-xentropy/samlists) — sam-cc-parameters mixedcase (da Common Crawl, ordinata per frequenza)
- [parameter-seclists](https://github.com/danielmiessler/SecLists) — burp-parameter-names, url-params (top 55 app)
- [parameter-top25](https://github.com/lutfumertceylan/top25-parameter) — top 25 parametri per SQLi, LFI, RCE, SSRF, XSS, open redirect
- [parameter-trickest](https://github.com/trickest/wordlists) — inventory/parameters (osservati su programmi reali)
- [parameter-web-fuzzing-box](https://github.com/gh0stkey/Web-Fuzzing-Box) — parametri per vulnerabilità (upload, jsonp, redirect, sqli) + Top100
- [parameter-xajkep](https://github.com/xajkep/wordlists) — discovery/parameters_mix, parameters_actions, user_field_names
</details>

<details>
<summary><b>username</b> — 29 sorgenti</summary>

- [username-anarchy](https://github.com/urbanadventurer/username-anarchy) — nomi utente dei forum e nomi di Facebook, in ordine di frequenza
- [username-auto-wordlists](https://github.com/carlospolop/Auto_Wordlists) — usernames_default.txt
- [username-beeswax](https://github.com/really-gabagool/beeswax) — utenti provati dai bot su honeypot SSH e Telnet, in ordine di frequenza
- [username-bl4de](https://github.com/bl4de/dictionaries) — 17_usernames, 2105_usernames
- [username-brutex](https://github.com/1N3/BruteX) — utenti semplici e di default per servizio (FTP, SSH, SMTP, SQL, telnet...)
- [username-common-ad](https://github.com/crypt0rr/common-ad-usernames) — account di servizio visti in Active Directory
- `username-custom` — liste personali di nomi utente (cartella custom/username/)
- [username-defaultcreds](https://github.com/ihebski/DefaultCreds-cheat-sheet) — utenti di default di apparati e software
- [username-duyet](https://github.com/duyet/bruteforce-database) — 38650-username-sktorrent (nomi utente veri di un forum)
- [username-fuzzdb](https://github.com/fuzzdb-project/fuzzdb) — wordlists-user-passwd: utenti di default di Unix, Oracle, DB2, Postgres, Tomcat
- [username-fuzzdicts](https://github.com/TheKingOfDuck/fuzzDicts) — userNameDict + utenti di default di Tomcat, FTP, MySQL, SSH
- [username-honeypot-2026](https://github.com/mr-r3b00t/honeypot_usersnames) — utenti provati su honeypot nel 2026
- [username-hydra](https://github.com/vanhauser-thc/thc-hydra) — dpl4hydra_full.csv (11 mila credenziali di default di apparati)
- [username-insightglacier](https://github.com/insightglacier/Dictionary-Of-Pentesting) — Username: più usati, nomi cinesi, MQTT
- [username-jeanphorn](https://github.com/jeanphorn/wordlist) — usernames/admin.txt (varianti di admin)
- [username-kkrypt0nn](https://github.com/kkrypt0nn/wordlists) — wordlists/usernames, wordlists/names, utenti delle macchine HTB e dei server Apache
- [username-metasploit](https://github.com/rapid7/metasploit-framework) — data/wordlists: utenti di default di servizi, Unix, telecamere, IPMI...
- [username-nmap](https://github.com/nmap/nmap) — nselib/data/usernames.lst (lista usata dagli script *-brute)
- [username-nu11pointer](https://github.com/nu11pointer/fuzzlists) — Others/default_users.txt
- [username-onelistforall](https://github.com/six2dez/OneListForAll) — dict/usernames_short (7 milioni di nomi utente)
- [username-nuclei](https://github.com/projectdiscovery/nuclei-templates) — helpers/wordlists: utenti comuni, SSH, WordPress, MySQL
- [username-nyxgeek](https://github.com/nyxgeek/username-lists) — nome.cognome top 5000, nomi e cognomi più comuni
- [username-probable](https://github.com/berzerk0/Probable-Wordlists) — Username_Default_ProbWL.txt (utenti tecnici e di default)
- [username-seclists](https://github.com/danielmiessler/SecLists) — Usernames (xato, honeypot, nomi, default) + utenti di default di router, Oracle e servizi
- [username-statistically-likely](https://github.com/insidetrust/statistically-likely-usernames) — john.smith, jsmith, johns... in ordine di probabilità, account di servizio e di test
- [username-strupo](https://github.com/strupo/usernames) — formati aziendali (first.last, flast, lastf...) e nomi generici
- [username-trontastic](https://github.com/nyxgeek/trontastic_usernames) — nomi e account di servizio trovati davvero su Azure, in ordine di frequenza
- [username-web-fuzzing-box](https://github.com/gh0stkey/Web-Fuzzing-Box) — Brute: utenti più usati, per servizio (FTP, SSH, SMTP...) e nomi cinesi in pinyin
- [username-wfuzz](https://github.com/xmendez/wfuzz) — wordlist/others/names.txt
</details>

## Una sorgente = un YAML

Per aggiungere una repo basta un nuovo file in `sources/`; per spegnerne una `enabled: false`.

```yaml
name: seclists
enabled: true
modes: [webdiscovery]  # webdiscovery | subdomains | passwords | parameter | username (default: webdiscovery)
type: git             # git | http-index | http | local
url: https://github.com/danielmiessler/SecLists.git
paths:
  - path: Discovery/Web-Content   # cartella o file; "" = radice
    exclude: ["BurpSuite-ParamMiner/*", "dutch/*"]
```

<details>
<summary>Schema completo e altri tipi di sorgente</summary>

```yaml
name: seclists
enabled: true
priority: 10          # tra copie identiche vince la priorità più bassa
modes: [webdiscovery]  # webdiscovery | subdomains | passwords | parameter | username (default: webdiscovery)
type: git             # git | http-index | http | local
url: https://github.com/danielmiessler/SecLists.git
branch: master        # facoltativo (default: branch principale)
sparse: true          # scarica solo le cartelle dei paths
weight: 1             # punti per ogni file che contiene la parola
pin: null             # easy | medium | hard
count: file           # come si contano i voti: file | folder | source
paths:
  - path: Discovery/Web-Content   # cartella o file; "" = radice
    recursive: true
    include: ["*"]                # glob sul percorso relativo o sul nome
    exclude: ["BurpSuite-ParamMiner/*", "dutch/*"]
    pin: null                     # pin solo per questa voce
    weight: null                  # peso solo per questa voce
    format: lines                 # lines | first-column | csv | nikto | openapi | params
    match: null                   # regex: legge solo le righe giuste, o solo una parte
    # prefix: "~"  column: 1  encoding: latin-1  space_to: "-"  variables: db_variables  (opzioni di lettura)
```

`count: folder` fa votare una sola volta ogni cartella di primo livello (es. una webapp con decine
di liste per versione); `count: source` una volta per l'intera sorgente. `format` legge file non
banali: `first-column`/`csv` (liste `parola conteggio`), `nikto` (il db dei check, con le macro
`@CGIDIRS` espanse), `openapi` (Swagger/kiterunner → parte statica delle route),
`params` (solo il nome del parametro: `?id={payload}` → `id`, `debug=1` → `debug`).

`match` è una regex: le righe che non corrispondono si saltano e, se c'è un gruppo `( )`, si legge solo
quello. `match: '^[^:]*:(.*)'` prende la password da `utente:password`; `match: '/|\.(?:php|zip)$'` tiene solo
path e file (con `(?: )`, che non è un gruppo da leggere).

Altri tipi di sorgente:

```yaml
type: http-index                  # come Assetnote: indice JSON con i link ai file
index_format: assetnote           # oppure "urls": un file di testo con un URL per riga
indexes: [https://raw.githubusercontent.com/assetnote/wordlists/master/data/automated.json]
include: ["*.txt"]
exclude: ["*subdomains*"]
---
type: http                        # file singoli
files:
  - url: https://example.org/list.txt
    name: example.txt             # facoltativo; serve se due URL finiscono con lo stesso nome
---
type: local                       # cartella sul disco (assoluta o relativa al progetto)
root: /usr/share/dirb/wordlists
```
</details>

## Integrazione in altri progetti

Niente server: il tool risponde con i percorsi dei file.

```python
from wordlist44 import Wordlist44

wl = Wordlist44()                 # home da $W44_HOME o dalla cartella del pacchetto
res = wl.webdiscovery(sizes={"easy": 3000})
res.files["easy"]                 # PosixPath('.../output/base-1a2b3c4d/easy.txt')
res.manifest["tiers"]             # parole, righe, byte, punteggi per tier
res.cached                        # True se la build esisteva già

wl.subdomains().files["easy"]
wl.passwords(sizes={"medium": "500k"}).files["medium"]
wl.parameter().files["easy"]
wl.username().files["easy"]
wl.build("webdiscovery", min_scores={"easy": 25})   # forma generica: build(mode, **opzioni)
```

Altri metodi: `update()` (solo download), `index(mode)` (frequenze), `stats(mode)`,
`simulate_tiers(mode)`, `list_sources()`, `scores_path(mode)`. Le chiamate concorrenti si mettono in coda (lock su `data/.lock`).

<details>
<summary>Riga di comando / altri linguaggi</summary>

```bash
w44 -q webdiscovery --json                # manifest JSON su stdout, log su stderr
w44 -q webdiscovery --paths               # easy<TAB>/percorso/easy.txt  (una riga per tier)
w44 -q subdomains --paths
w44 -q parameter --paths
w44 -q username --paths

# esempio con ffuf
eval "$(w44 -q webdiscovery --paths | awk -F'\t' '{print toupper($1)"="$2}')"
ffuf -u https://target/FUZZ -w "$EASY"
```

Il `manifest.json` in ogni cartella di build contiene parametri, conteggi, file e la versione
(commit) di ogni sorgente.
</details>

## Struttura

```
config.yaml          tier, scoring, normalizzazione, override per mode
sources/*.yaml       una sorgente per file (con modes: e opzioni di lettura)
custom/<mode>/{easy,medium,hard}/   le tue liste sempre incluse, una cartella per mode
wordlist44/          codice: api.py (API) · cli.py (comandi) · indexer.py (indice)
                     · builder.py (split 4 file) · normalize.py (formati) · sources.py · config.py
data/index/<mode>/scores.tsv   corpus di ogni mode, ordinato per punteggio
output/              build (output/latest → ultima)
docs/REPOS.md        censimento delle repo, per mode
tests/               python3 -m unittest discover -s tests
```

`data/index/<mode>/scores.tsv` è l'intero corpus di quel mode ordinato, con il punteggio di ogni
parola (`punteggio  repo  posizione  parola  file`), utile anche da solo.
