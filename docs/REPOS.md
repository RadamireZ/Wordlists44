# Repo di wordlist

Censimento fatto il 14/12/2026 (aggiornato il 26/12/2026) con la search API di GitHub e un
controllo dei file di ogni repo. ★ = stelle, "push" = ultimo commit. Ogni repo usata ha il suo
YAML in `sources/`, con `modes:` che dice a quale dei cinque mode appartiene.

Le sezioni A–C sono le repo del mode **webdiscovery** (path / content discovery). I mode
**subdomains**, **passwords**, **parameter** e **username** hanno le loro repo nella sezione D. Il
tool è un puro aggregatore: non genera parole (niente permutazioni, parole simili o dizionari di lingua).

**Una lista, un mode.** Il 24/12/2026 tutte le liste sono state controllate dal contenuto, non dal nome. Ogni lista
sta nel mode della sua categoria: path o file di un sito, label DNS, password, nomi di parametro, nomi utente. Che
due mode abbiano parole in comune è normale e non è un motivo per escludere una lista. Dalle liste miste si legge
solo la parte giusta (`match` nel YAML): la password di `utente:password`, i path in mezzo ad altre parole. Resta
fuori ciò che non serve a nessun mode (payload, file locali del sistema, nomi di funzioni, documentazione): il
motivo è nel YAML.

## A. Usate di default (`enabled: true`)

| YAML | Repo | ★ | Push | Cosa prendiamo |
|---|---|---:|---|---|
| seclists | [danielmiessler/SecLists](https://github.com/danielmiessler/SecLists) | 75.3k | 2026-12 | `Discovery/Web-Content` ricorsivo (raft, DirBuster 2.3, common, big, quickhits, combined_*, CMS, api, trickest-robots…), senza parametri, estensioni, content-type, olandese, file di sistema |
| assetnote | [assetnote/wordlists](https://github.com/assetnote/wordlists) → CDN wordlists-cdn.assetnote.io | 1.8k | 2026-02 | indici automated/manual: httparchive_directories_1m, apiroutes, php, aspx, jsp, html, cgi, xml, txt; manual php/aspx/jsp/do/html/bak/dot_filenames/xml_filenames, wordlist_with/no_underscores (la seconda con peso 0: è uguale alla prima per il 97%). Non l'indice technologies (elenchi di siti) |
| onelistforall | [six2dez/OneListForAll](https://github.com/six2dez/OneListForAll) | 3.3k | 2026-09 | `dict/*_short`, i 128 argomenti fatti di path e file, più i soli path e file di `api`, `directories` e `names` (il resto sono password, nomi e domini). Fuori utenti (username-onelistforall), sottodomini, parametri, payload, file di sistema. Mai `Payloads/` e i `*_long` fino a 49 MB |
| dirsearch | [maurosoria/dirsearch](https://github.com/maurosoria/dirsearch) | 15.2k | 2026-12 | `db/dicc.txt` (con `%EXT%`) |
| trickest | [trickest/wordlists](https://github.com/trickest/wordlists) | 1.8k | 2026-10 | `robots` (`inventory/` è fatta di sottodomini: la usa subdomains-trickest) |
| auto-wordlists | [carlospolop/Auto_Wordlists](https://github.com/carlospolop/Auto_Wordlists) | 1.4k | 2026-12 | bf_directories, http_dirs_realworld, http_api_routes_* |
| fuzz-txt | [Bo0oM/fuzz.txt](https://github.com/Bo0oM/fuzz.txt) | 3.4k | 2026-07 | fuzz.txt (file pericolosi) |
| leaky-paths | [ayoubfathi/leaky-paths](https://github.com/ayoubfathi/leaky-paths) | 1.2k | 2026-04 | leaky-paths.txt |
| wfuzz | [xmendez/wfuzz](https://github.com/xmendez/wfuzz) | 6.6k | 2026-01 | wordlist/general, wordlist/vulns |
| fuzzdb | [fuzzdb-project/fuzzdb](https://github.com/fuzzdb-project/fuzzdb) | 9.0k | 2023-11 | discovery/predictable-filepaths (senza le raft, copia vecchia) |
| samlists | [the-xentropy/samlists](https://github.com/the-xentropy/samlists) | 662 | 2021-09 | sam-gh-directories/files top1k…1M |
| commonspeak2 | [assetnote/commonspeak2-wordlists](https://github.com/assetnote/commonspeak2-wordlists) | 545 | 2018-08 | wordswithext (php, jsp, aspx, words), routes |
| kkrypt0nn | [kkrypt0nn/wordlists](https://github.com/kkrypt0nn/wordlists) | 2.4k | 2026-12 | wordlists/discovery |
| bruteforce-lists | [random-robbie/bruteforce-lists](https://github.com/random-robbie/bruteforce-lists) | 1.5k | 2026-11 | liste per estensione/tecnologia |
| karanxa | [Karanxa/Bug-Bounty-Wordlists](https://github.com/Karanxa/Bug-Bounty-Wordlists) | 1.4k | 2023-03 | file/dir leaked, backup, php/asp/jsp (no dork, payload, segreti) |
| xajkep | [xajkep/wordlists](https://github.com/xajkep/wordlists) | 957 | 2026-11 | discovery/ |
| orwagodfather | [orwagodfather/WordList](https://github.com/orwagodfather/WordList) | 962 | 2025-12 | fuzz, aspx, jsp, jsf, iis, pl, cgi-bin |
| fuzz4bounty | [0xPugal/fuzz4bounty](https://github.com/0xPugal/fuzz4bounty) | 994 | 2026-12 | discovery/, fuzz4bounty/, technologies/ |
| api-wordlist | [chrislockard/api_wordlist](https://github.com/chrislockard/api_wordlist) | 948 | 2025-06 | api_seen_in_wild, common_paths, objects, actions |
| robotsdisallowed | [danielmiessler/RobotsDisallowed](https://github.com/danielmiessler/RobotsDisallowed) | 1.5k | 2022-08 | top10…top10000, curated |
| hacking-apis | [hAPI-hacker/Hacking-APIs](https://github.com/hAPI-hacker/Hacking-APIs) | 440 | 2022-08 | api_superlist, fintech, healthcare, versions, api_docs_path |
| api-documentation-wordlist | [z5jt/API-documentation-Wordlist](https://github.com/z5jt/API-documentation-Wordlist) | 72 | 2026-11 | endpoint di documentazione API + `httparchive_apiroutes` del 2024 (peso 0: 174k route che Assetnote non ha più) |
| subdirectories-discover | [aels/subdirectories-discover](https://github.com/aels/subdirectories-discover) | 316 | 2023-09 | dsplusleakypaths, dsstorewordlist |
| bl4de-dictionaries | [bl4de/dictionaries](https://github.com/bl4de/dictionaries) | 256 | 2026-12 | adminpanel_*, starter, lowercase, wordlist |
| web-fuzz-wordlists | [kaimi-io/web-fuzz-wordlists](https://github.com/kaimi-io/web-fuzz-wordlists) | 181 | 2026-08 | file manager / pannelli DB |
| from-robots-with-love | [whoot/from-robots-with-love](https://github.com/whoot/from-robots-with-love) | 0 | 2026-03 | robots.txt dei top 100k siti |
| directory-payload-list | [Proviesec/directory-payload-list](https://github.com/Proviesec/directory-payload-list) | – | – | directory-*-list.txt |
| hfuzz | [thehlopster/hfuzz](https://github.com/thehlopster/hfuzz) | 99 | 2025-11 | hfuzz.txt |
| ultimate-discovery | [ViktorMares/ultimate_discovery](https://github.com/ViktorMares/ultimate_discovery) | 72 | 2025-04 | ultimate-discovery.txt |
| octayus | [OctaYus/Wordlists](https://github.com/OctaYus/Wordlists) | 87 | 2026-12 | fuzz_wordlist, wordlist, jsp, api, endpoint graphql, nextjs |
| ffw-content-discovery | [koaj/ffw-content-discovery](https://github.com/koaj/ffw-content-discovery) | 14 | 2022-06 | cve-wordlist, mixed, fuzzing-wordlist-without-extension |
| jhaddix-content-discovery | [gist jhaddix/content_discovery_all.txt](https://gist.github.com/jhaddix/b80ea67d85c13206125806f0828f4d10) | – | 2026-10 | content_discovery_all.txt |
| opendoor | [stanislav-web/OpenDoor](https://github.com/stanislav-web/OpenDoor) | 1.0k | 2026-12 | `data/directories.dat` (path dello scanner OpenDoor); non `subdomains.dat`, quasi tutto hash e nomi di istanze |
| bbfuzzing | [reewardius/bbFuzzing.txt](https://github.com/reewardius/bbFuzzing.txt) | 440 | 2026-10 | bbFuzzing, fuzzing, iis, top (molti `.git/config` e `.env` in sottocartelle) |
| kali-dirb | `/usr/share/dirb/wordlists` (dirb non è più su GitHub) | – | – | common, big, small, vulns/ |
| custom | cartella `custom/webdiscovery/` | – | – | le tue liste, pinnate a easy/medium/hard |

### A-bis. Abilitate su richiesta (18/12/2026) — ora `enabled: true`, mode webdiscovery

Ognuna può portare copie di liste già presenti: la deduplica (identiche contano una volta,
quasi-identiche 0) e il punteggio di frequenza evitano i voti gonfiati.

| YAML | Repo | ★ | Come viene letta |
|---|---|---:|---|
| fuzzdicts | [TheKingOfDuck/fuzzDicts](https://github.com/TheKingOfDuck/fuzzDicts) | 8.4k | `directoryDicts/` (webapp cinesi) |
| web-fuzzing-box | [gh0stkey/Web-Fuzzing-Box](https://github.com/gh0stkey/Web-Fuzzing-Box) | 2.8k | `Dir/` (Wooyun, Yujian, Burpsuite); non `Web/File_Path`, file locali di sistema |
| webapp-wordlists | [p0dalirius/webapp-wordlists](https://github.com/p0dalirius/webapp-wordlists) | 536 | CMS, CMDB, CRM, IT asset management, cacti e phpMyAdmin: ~100k liste; `count: folder` = una webapp vota una volta |
| insightglacier | [insightglacier/Dictionary-Of-Pentesting](https://github.com/insightglacier/Dictionary-Of-Pentesting) | 2.1k | `Files/` (delle impronte dei CMS solo il path) + Bug-Bounty-Wordlists + Wordpress-BruteForce |
| hacktivistro | [HacktivistRO/Bug-Bounty-Wordlists](https://github.com/HacktivistRO/Bug-Bounty-Wordlists) | 108 | `api-endpoint-fuzzing` + `common-crawling` (path) |
| nu11pointer-fuzzlists | [nu11pointer/fuzzlists](https://github.com/nu11pointer/fuzzlists) | 106 | `Discovery/` |
| emadshanab-dir-wordlists | [emadshanab/DIR-WORDLISTS](https://github.com/emadshanab/DIR-WORDLISTS) | 52 | tutta, tranne i parametri (parameter-emadshanab) e le gemme Ruby; `api_paths` con peso 0, è per il 78% la lista di parametri di Arjun |
| emadshanab-wordlists2011 | [emadshanab/WordLists-20111129](https://github.com/emadshanab/WordLists-20111129) | – | `Directories_*` / `Filenames_*` |
| yassine-bug-bounty | [YA551N3/Bug-Bounty-Wordlists](https://github.com/YA551N3/Bug-Bounty-Wordlists) | 634 | `content_discovery_all`, Mendix, file leaked |
| nikto | [sullo/nikto](https://github.com/sullo/nikto) | 10.9k | `db_tests` letto con `format: nikto` (macro `@CGIDIRS…` espanse) |
| kiterunner | [assetnote/kiterunner](https://github.com/assetnote/kiterunner) | 3.3k | `routes-small` dal CDN, `format: openapi` (parte statica delle route) |

## B. Disponibili ma disattivate (`enabled: false` nel loro YAML)

| YAML | Repo | ★ | Perché è spenta |
|---|---|---:|---|
| language-dirbusting | [r3dpower/Language-Dirbusting-Lists](https://github.com/r3dpower/Language-Dirbusting-Lists) | 14 | liste di directory in arabo/tedesco/spagnolo, non prioritarie |
| metasploit-wmap | [rapid7/metasploit-framework](https://github.com/rapid7/metasploit-framework) `data/wmap` | – | piccole, vecchie |
| seclists-dutch | SecLists `Discovery/Web-Content/dutch` | – | dizionario olandese (milioni di parole) |

## C. Trovate ma non utilizzabili come sorgente

| Repo | ★ | Motivo |
|---|---:|---|
| [emadshanab/971-MB-content_discovery_wordlist](https://github.com/emadshanab/971-MB-content_discovery_wordlist) | 37 | solo il README (la lista non è nel repo) |
| [emadshanab/Content-Discovery-Web-Dir-Bruteforce-wordlists-Collection](https://github.com/emadshanab/Content-Discovery-Web-Dir-Bruteforce-wordlists-Collection) | – | solo il README |
| [Escape-Technologies/graphql-wordlist](https://github.com/Escape-Technologies/graphql-wordlist) | – | nomi di campi e tipi GraphQL, non path |
| [pentester-io/commonspeak](https://github.com/pentester-io/commonspeak) | 579 | versione 1, superata da commonspeak2 |
| [cujanovic/Content-Bruteforcing-Wordlist](https://github.com/cujanovic/Content-Bruteforcing-Wordlist) | 219 | nell'ultima versione c'è solo il README |
| [elamaran619/hackerone_wordlist](https://github.com/elamaran619/hackerone_wordlist) | 60 | liste rimosse, resta solo il codice (`xyele/hackerone_wordlist` è un fork vuoto) |
| [v0re/dirb](https://github.com/v0re/dirb) | – | non esiste più → usata la copia locale di Kali |
| [pkgforge-security/Wordlists](https://github.com/pkgforge-security/Wordlists) | 73 | archiviata |
| [glitchedgitz/cook-ingredients](https://github.com/glitchedgitz/cook-ingredients) | 39 | solo un indice YAML di URL di altre liste |
| [1N3/IntruderPayloads](https://github.com/1N3/IntruderPayloads), [foospidy/payloads](https://github.com/foospidy/payloads), [swisskyrepo/PayloadsAllTheThings](https://github.com/swisskyrepo/PayloadsAllTheThings) | 4k+ | payload di attacco, non content discovery |
| [buggysolid/bugbounty-wordlist](https://github.com/buggysolid/bugbounty-wordlist), [edoardottt/secfiles](https://github.com/edoardottt/secfiles), [Dormidera/WordList-Compendium](https://github.com/Dormidera/WordList-Compendium), [galoget/Wordlists](https://github.com/galoget/Wordlists) | – | poco o nulla di content discovery, o vecchie copie |

## D. Repo degli altri mode

### Mode `subdomains` (label per `FUZZ.dominio`)

| YAML | Repo | cosa prende |
|---|---|---|
| subdomains-seclists | [danielmiessler/SecLists](https://github.com/danielmiessler/SecLists) `Discovery/DNS` | subdomains-top1million, bitquark, deepmagic, shubs, namelist, combined; `subdomains-spanish` con peso 0 |
| subdomains-assetnote | [assetnote/wordlists](https://wordlists.assetnote.io/) (CDN) | best-dns-wordlist, 2m-subdomains, httparchive_subdomains |
| subdomains-trickest | [trickest/wordlists](https://github.com/trickest/wordlists) | `inventory/subdomains.txt` (osservati su programmi reali) |
| subdomains-n0kovo | [n0kovo/n0kovo_subdomains](https://github.com/n0kovo/n0kovo_subdomains) | sottodomini brevi da scansioni internet-wide (small+medium; huge, 3M, con peso 0) |
| subdomains-octayus | [OctaYus/Wordlists](https://github.com/OctaYus/Wordlists) | `subdomains.txt` (~103k, lista DNS compatta; il file n0kovo_big nel repo è ignorato perché duplicato) |
| subdomains-dnspop | [bitquark/dnspop](https://github.com/bitquark/dnspop) | `results/bitquark_20160227_subdomains_popular_{1000,10000,100000,1000000}` (ordinati per popolarità) |
| subdomains-subbrute | [TheRook/subbrute](https://github.com/TheRook/subbrute) | `names.txt` (~100k, classica lista DNS per brute force) |
| subdomains-altdns | [infosec-au/altdns](https://github.com/infosec-au/altdns) | `words.txt` (label comuni: dev, staging, stage, prod…) |
| subdomains-dnscan | [rbsec/dnscan](https://github.com/rbsec/dnscan) | `subdomains-{100,500,1000,10000}.txt` (liste DNS ordinate per frequenza) |
| subdomains-commonspeak2 | [assetnote/commonspeak2-wordlists](https://github.com/assetnote/commonspeak2-wordlists) | `subdomains/subdomains.txt` (~485k, estratti da BigQuery/Certificate Transparency) |
| subdomains-ct | [internetwache/CT_subdomains](https://github.com/internetwache/CT_subdomains) | `top-{100,1000,10000,100000}.txt` (label da Certificate Transparency, ordinate per frequenza; dati 2021), lette con `format: csv` |
| subdomains-probable | [zzzteph/probable_subdomains](https://github.com/zzzteph/probable_subdomains) | `wordlists/words/words_{1000,10k,100k,1m}.txt` (1m con peso 0; label da Certificate Transparency, tier annidati per probabilità) |
| subdomains-fuzzdb | [fuzzdb-project/fuzzdb](https://github.com/fuzzdb-project/fuzzdb) | `discovery/dns/alexaTop1mAXFRcommonSubdomains.txt` (~50k) + `dnsmapCommonSubdomains.txt` (~1k) |
| subdomains-knock | [guelfoweb/knock](https://github.com/guelfoweb/knock) | `knockpy/wordlist/wordlist.txt` (~10k, lista DNS dello scanner knockpy) |
| subdomains-rapiddns | [RapidDNS/ranked-subdomain-wordlists](https://github.com/RapidDNS/ranked-subdomain-wordlists) | `top-{100,1000,10000,100000,1000000}.txt` (per numero di record nei dati DNS di RapidDNS; pubblicata a dicembre 2026) |
| subdomains-custom | cartella `custom/subdomains/` | le tue liste, pinnate a easy/medium/hard |

> Non aggiunte: **XploitPoy/All-In-One-DNS** (i file sono puntatori Git LFS, non contenuto, e sono copie di SecLists-DNS/Assetnote che abbiamo già); **aboul3la/Sublist3r** (il suo `subbrute/names.txt` è identico a TheRook/subbrute che già prendiamo); **jhaddix all.txt** per sottodomini (solo su gist, in gran parte inclusa in Assetnote best-dns 9M + n0kovo); e **SecLists `dns-Jhaddix.txt`** (~2M righe di combinazioni brute a basso segnale, escluso dal pattern `dns-*`).
> Scartate per il contenuto: **Web-Fuzzing-Box `*W_Subdomains`** e **fuzzDicts `dic1.txt`** (milioni di sigle di 4 lettere generate) e
> **HacktivistRO `subdomain-enumeration-wordlist`** (pezzi da 1,4M righe, piene di ID e nomi di macchine).

### Mode `passwords` (test di robustezza sui tuoi servizi)

| YAML | Repo | cosa prende |
|---|---|---|
| passwords-seclists | [danielmiessler/SecLists](https://github.com/danielmiessler/SecLists) `Passwords` | ~465 file: rockyou, top-*, common, leaked, Default-Credentials, Honeypot-Captures, dizionari (Wikipedia, libri). Delle righe `utente:password`, `conteggio password` e `password:hash` solo la password. Fuori: nomi utente (username-seclists), WiFi-WPA |
| passwords-kkrypt0nn | [kkrypt0nn/wordlists](https://github.com/kkrypt0nn/wordlists) `wordlists/passwords` | raccolta di password |
| passwords-ignis | [ignis-sec/Pwdb-Public](https://github.com/ignis-sec/Pwdb-Public) | `wordlists/ignis-{1K,10K,100K,1M}.txt` (da analisi di breach, ordinate per frequenza) |
| passwords-rockyou2025 | [josuamarcelc/common-password-list](https://github.com/josuamarcelc/common-password-list) | rockyou in chiaro (`rockyou_1/2.txt`) + split aggiornati 2025 (`rockyou_2025_0*.txt`); SecLists lo spedisce solo come `.tar.gz` che non leggiamo |
| passwords-probable | [berzerk0/Probable-Wordlists](https://github.com/berzerk0/Probable-Wordlists) | `Real-Passwords/Top{1575,12Thousand,304Thousand}-probable-v2.txt` (ordinate per probabilità) |
| passwords-scipag | [scipag/password-list](https://github.com/scipag/password-list) | ~390 liste per paese, dominio e organizzazione, ordinate per popolarità (solo password usate da almeno 2 account); `count: folder` = una cartella vota una volta |
| passwords-defaultcreds | [ihebski/DefaultCreds-cheat-sheet](https://github.com/ihebski/DefaultCreds-cheat-sheet) | colonna password del CSV (~1.700 password di default di apparati e software) |
| passwords-beeswax | [really-gabagool/beeswax](https://github.com/really-gabagool/beeswax) | `honeypot_passwords.txt`: 57k password provate dai bot su honeypot SSH e Telnet (fine 2026), per frequenza |
| passwords-insightglacier | [insightglacier/Dictionary-Of-Pentesting](https://github.com/insightglacier/Dictionary-Of-Pentesting) | `Password` (deboli, aziendali, cinesi) e `Service` (RDP, SSH, SQL Server, SMB); con peso 0 le coppie `utente:password`, i nomi in pinyin e `cnmobilepassword` (5M) |
| passwords-web-fuzzing-box | [gh0stkey/Web-Fuzzing-Box](https://github.com/gh0stkey/Web-Fuzzing-Box) | `Brute/Password`: SSH (125k), FTP, Telnet, router, Wi-Fi, webshell |
| passwords-fuzzdicts | [TheKingOfDuck/fuzzDicts](https://github.com/TheKingOfDuck/fuzzDicts) | `passwordDict/top*` + default di apparati IoT e firewall (`lotDict`) |
| passwords-jeanphorn | [jeanphorn/wordlist](https://github.com/jeanphorn/wordlist) | `passwords/`: comuni (1,3M), SSH, RDP, database, FTP, IoT, web |
| passwords-duyet | [duyet/bruteforce-database](https://github.com/duyet/bruteforce-database) | password vere del forum sktorrent (38k) + raccolte da 2,1M, 528k e 61k |
| passwords-nu11pointer | [nu11pointer/fuzzlists](https://github.com/nu11pointer/fuzzlists) | `Passwords/`: dizionario di sqlmap (1,6M), John, Nmap, SSH, Telnet, SCADA |
| passwords-nuclei | [projectdiscovery/nuclei-templates](https://github.com/projectdiscovery/nuclei-templates) | `helpers/wordlists`: ssh-passwords, mysql-passwords |
| passwords-statistically-likely | [insidetrust/statistically-likely-usernames](https://github.com/insidetrust/statistically-likely-usernames) | `weak-corporate-passwords`: stagioni, mesi e anni in 5 lingue |
| passwords-custom | cartella `custom/passwords/` | le tue liste, pinnate a easy/medium/hard |

> Non aggiunta: **rarecoil/hashes.org-list** (password craccate ordinate per occorrenze, 2,8 GB in `.gz`): delle
> prime 10.000 ne abbiamo già il 99%, e quelle nuove più in basso sono quasi tutte stringhe generate a caso.
> Scartate per il contenuto: **ignis `mystery-list`** (764k password casuali di 10 caratteri: vere, ma quasi mai riusate), **insightglacier `mssql262w`**
> (iniziali + date di nascita, generate), **fuzzDicts `RW_Password` e `birth.txt`** (generate), **HacktivistRO `common-passwords`**
> (24 pezzi da ~2M righe: il 12% nuovo nel primo, ma interi pezzi sono versetti della Bibbia generati).

### Mode `parameter` (nomi di parametri HTTP, per `?FUZZ=valore`)

Tutte lette con `format: params` (tiene solo il nome: `?id={payload}` → `id`).

| YAML | Repo | ★ | cosa prende |
|---|---|---:|---|
| parameter-seclists | [danielmiessler/SecLists](https://github.com/danielmiessler/SecLists) | 75.5k | burp-parameter-names, url-params (top 55 app) |
| parameter-assetnote | [assetnote/wordlists](https://wordlists.assetnote.io/) (CDN) | 1.8k | httparchive_parameters_top_1m (parametri da HTTPArchive) |
| parameter-arjun | [s0md3v/Arjun](https://github.com/s0md3v/Arjun) | 6.5k | arjun/db small/medium/large (liste dello scanner Arjun) |
| parameter-param-miner | [PortSwigger/param-miner](https://github.com/PortSwigger/param-miner) | 1.5k | resources: params, assetnote-params, wafparams (estensione Burp) |
| parameter-samlists | [the-xentropy/samlists](https://github.com/the-xentropy/samlists) | 662 | sam-cc-parameters mixedcase (da Common Crawl, ordinata per frequenza) |
| parameter-trickest | [trickest/wordlists](https://github.com/trickest/wordlists) | 1.8k | `inventory/parameters.txt` (osservati su programmi reali), senza timestamp e numeri |
| parameter-auto-wordlists | [carlospolop/Auto_Wordlists](https://github.com/carlospolop/Auto_Wordlists) | 1.4k | http_params_realworld (~350k parametri osservati) |
| parameter-fuzzdicts | [TheKingOfDuck/fuzzDicts](https://github.com/TheKingOfDuck/fuzzDicts) | 8.4k | paramDict (AllParam, parameter, vars) + top parametri RCE; non `burp.txt`, che è la lista di file e cartelle di Burp |
| parameter-parampampam | [Bo0oM/ParamPamPam](https://github.com/Bo0oM/ParamPamPam) | 274 | params, params_big (liste dello scanner ParamPamPam) |
| parameter-parameth | [maK-/parameth](https://github.com/maK-/parameth) | 1.4k | lists/ (backslash-powered-scanner, wordpress, typo3, symfony) |
| parameter-fuzz4bounty | [0xPugal/fuzz4bounty](https://github.com/0xPugal/fuzz4bounty) | 997 | discovery/parameter, parameters-names |
| parameter-fuzzdb | [fuzzdb-project/fuzzdb](https://github.com/fuzzdb-project/fuzzdb) | 9.0k | CommonDebugParamNames (parametri di debug) |
| parameter-top25 | [lutfumertceylan/top25-parameter](https://github.com/lutfumertceylan/top25-parameter) | 1.9k | top 25 parametri per SQLi, LFI, RCE, SSRF, XSS, open redirect |
| parameter-web-fuzzing-box | [gh0stkey/Web-Fuzzing-Box](https://github.com/gh0stkey/Web-Fuzzing-Box) | 2.8k | parametri per vulnerabilità (upload, jsonp, redirect, sqli) + Top100 |
| parameter-nu11pointer | [nu11pointer/fuzzlists](https://github.com/nu11pointer/fuzzlists) | 106 | Fuzzing/params, params_open_redirect |
| parameter-bruteforce-lists | [random-robbie/bruteforce-lists](https://github.com/random-robbie/bruteforce-lists) | 1.5k | params.txt |
| parameter-xajkep | [xajkep/wordlists](https://github.com/xajkep/wordlists) | 956 | discovery/parameters_mix, parameters_actions, user_field_names |
| parameter-bl4de | [bl4de/dictionaries](https://github.com/bl4de/dictionaries) | 256 | urlparams.txt |
| parameter-insightglacier | [insightglacier/Dictionary-Of-Pentesting](https://github.com/insightglacier/Dictionary-Of-Pentesting) | 2.1k | HTTP/parameter.txt |
| parameter-emadshanab | [emadshanab/DIR-WORDLISTS](https://github.com/emadshanab/DIR-WORDLISTS) | 52 | params, parameters_h1 |
| parameter-ffw-content-discovery | [koaj/ffw-content-discovery](https://github.com/koaj/ffw-content-discovery) | 14 | parameters.txt (~34k) |
| parameter-nuclei | [projectdiscovery/nuclei-templates](https://github.com/projectdiscovery/nuclei-templates) | 13.6k | `helpers/wordlists/params.txt` (~98k) |
| parameter-custom | cartella `custom/parameter/` | – | le tue liste, pinnate a easy/medium/hard |

> Non aggiunte perché copie: **OctaYus**, **orwagodfather** e **bl4de `urlparams_medium`** (= Arjun large); **bl4de `urlparams_large`** (= samlists lowercase); **HacktivistRO** e **whiteknight7** (= lista backslash-powered-scanner di parameth); **7dog7/bottleneckOsmosis** (= insightglacier `parameter.txt`). Scartate per il contenuto: **OneListForAll `parameters_*`** (file con dati binari, URL e dork), **insightglacier `httparchive_parameters`** (versione 2020 di quella Assetnote), **fuzzDicts `dir/js/php.txt`** (nomi di file e cartelle).

### Mode `username` (login web, SSH, Active Directory)

Maiuscole e minuscole restano distinte (`ADMIN` su IPMI e `PlcmSpIp` sui telefoni Polycom sono utenti
veri). Le repo con molte liste fatte con gli stessi nomi votano una volta sola (`count`): altrimenti i
nomi di persona riempirebbero da soli easy, lasciando fuori `docker`, `ansible` o `www-data`.

| YAML | Repo | ★ | cosa prende |
|---|---|---:|---|
| username-seclists | [danielmiessler/SecLists](https://github.com/danielmiessler/SecLists) | 75.5k | `Usernames` (xato da 8,3M per frequenza, honeypot, nomi, default di CIRT/SAP/MSSQL) + utenti di default di 232 marche di router, di Oracle EBS e dalle coppie `utente:password` (servizi, honeypot 2019) |
| username-statistically-likely | [insidetrust/statistically-likely-usernames](https://github.com/insidetrust/statistically-likely-usernames) | 1.5k | `john.smith`, `jsmith`, `johns`, `jjs`… in ordine di probabilità (censimento USA e Facebook), account di servizio, di test, luoghi; `count: source` = 36 liste degli stessi nomi, un voto |
| username-trontastic | [nyxgeek/trontastic_usernames](https://github.com/nyxgeek/trontastic_usernames) | 19 | nomi e account di servizio trovati davvero su Azure (2025), per frequenza |
| username-nyxgeek | [nyxgeek/username-lists](https://github.com/nyxgeek/username-lists) | 241 | `nome.cognome` top 5000, nomi top 100, cognomi top 50 + `asmith`… dalle e-mail (solo la parte prima della `@`, peso 0) |
| username-anarchy | [urbanadventurer/username-anarchy](https://github.com/urbanadventurer/username-anarchy) | 1.5k | nomi utente dei forum (69k) e nomi/cognomi di Facebook, per frequenza; `count: folder` |
| username-beeswax | [really-gabagool/beeswax](https://github.com/really-gabagool/beeswax) | 1 | 4.461 utenti provati dai bot su honeypot SSH e Telnet (novembre-dicembre 2026), per frequenza |
| username-honeypot-2026 | [mr-r3b00t/honeypot_usersnames](https://github.com/mr-r3b00t/honeypot_usersnames) | 1 | 31.769 utenti provati su honeypot (gennaio 2026) |
| username-metasploit | [rapid7/metasploit-framework](https://github.com/rapid7/metasploit-framework) | 39.9k | `data/wordlists`, 11 file singoli via HTTP: default di servizi, Unix, HTTP, Tomcat, Postgres, DB2, IPMI, iDRAC, Mirai, telecamere |
| username-nmap | [nmap/nmap](https://github.com/nmap/nmap) | 14.3k | `nselib/data/usernames.lst` (script `*-brute`) |
| username-hydra | [vanhauser-thc/thc-hydra](https://github.com/vanhauser-thc/thc-hydra) | 12.7k | `dpl4hydra_full.csv`, colonna utente (~1.400 utenti di default di apparati; repo archiviata) |
| username-defaultcreds | [ihebski/DefaultCreds-cheat-sheet](https://github.com/ihebski/DefaultCreds-cheat-sheet) | 6.9k | colonna utente del CSV (~1.100 utenti di default) |
| username-nuclei | [projectdiscovery/nuclei-templates](https://github.com/projectdiscovery/nuclei-templates) | 13.6k | `helpers/wordlists`: user-list, ssh-users, wp-users, mysql-users |
| username-probable | [berzerk0/Probable-Wordlists](https://github.com/berzerk0/Probable-Wordlists) | 9.4k | `Username_Default_ProbWL.txt` (utenti tecnici e di default) |
| username-fuzzdb | [fuzzdb-project/fuzzdb](https://github.com/fuzzdb-project/fuzzdb) | 9.0k | `wordlists-user-passwd`: utenti di default HTTP, Oracle, DB2, Postgres, Tomcat, Unix |
| username-fuzzdicts | [TheKingOfDuck/fuzzDicts](https://github.com/TheKingOfDuck/fuzzDicts) | 8.4k | `userNameDict` (senza i 930k nomi generati) + utenti di Tomcat, FTP, MySQL, SSH e degli apparati IoT (`lotDict`) |
| username-wfuzz | [xmendez/wfuzz](https://github.com/xmendez/wfuzz) | 6.6k | `wordlist/others/names.txt` |
| username-web-fuzzing-box | [gh0stkey/Web-Fuzzing-Box](https://github.com/gh0stkey/Web-Fuzzing-Box) | 2.8k | `Brute`: top 20 e top 500, 18 servizi (FTP, SSH, SMTP, RDP…), nomi cinesi in pinyin |
| username-kkrypt0nn | [kkrypt0nn/wordlists](https://github.com/kkrypt0nn/wordlists) | 2.4k | `wordlists/usernames`, `wordlists/names`, utenti delle macchine HTB e dei server Apache (`apache_user_enum`) |
| username-brutex | [1N3/BruteX](https://github.com/1N3/BruteX) | 2.3k | utenti semplici e di default per servizio; `count: source` |
| username-insightglacier | [insightglacier/Dictionary-Of-Pentesting](https://github.com/insightglacier/Dictionary-Of-Pentesting) | 2.1k | `Username`: top 20 e 500, caselle di posta cinesi, MQTT |
| username-jeanphorn | [jeanphorn/wordlist](https://github.com/jeanphorn/wordlist) | 1.9k | `usernames/admin.txt` (varianti di admin) |
| username-duyet | [duyet/bruteforce-database](https://github.com/duyet/bruteforce-database) | 1.8k | `38650-username-sktorrent.txt` (nomi utente veri di un forum) |
| username-auto-wordlists | [carlospolop/Auto_Wordlists](https://github.com/carlospolop/Auto_Wordlists) | 1.4k | `usernames_default.txt` |
| username-bl4de | [bl4de/dictionaries](https://github.com/bl4de/dictionaries) | 256 | 17_usernames, 2105_usernames |
| username-nu11pointer | [nu11pointer/fuzzlists](https://github.com/nu11pointer/fuzzlists) | 106 | `Others/default_users.txt` |
| username-strupo | [strupo/usernames](https://github.com/strupo/usernames) | 18 | formati aziendali (`first.last`, `flast`, `lastf`…) e nomi generici; `count: source` |
| username-common-ad | [crypt0rr/common-ad-usernames](https://github.com/crypt0rr/common-ad-usernames) | 7 | account di servizio visti in Active Directory |
| username-onelistforall | [six2dez/OneListForAll](https://github.com/six2dez/OneListForAll) | 3.3k | `dict/usernames_short` (6,9M, il 99,5% già nelle altre, soprattutto xato); `weight: 0`: aggiunge parole, non voti |
| username-custom | cartella `custom/username/` | – | le tue liste, pinnate a easy/medium/hard |

> Non aggiunte perché copie: **HacktivistRO `common-usernames`** (= xato di SecLists, spezzata); **lurescope/top-attack-lists** (la versione da 1000 è già in SecLists). Scartate per il contenuto: **attackdebris/kerberos_enum_userlists** (tutta in maiuscolo: `A.SMITH`); **duyet** e **jeanphorn `usernames.txt`** (dizionari di inglese); **fuzzDicts `ChinaUserName.txt`** (930k nomi generati); **insightglacier `CEH_Usernames`** e **`faithwriters`** (password); le liste di e-mail; **twitter-usernames-wordlist** (212 MB di account social).
