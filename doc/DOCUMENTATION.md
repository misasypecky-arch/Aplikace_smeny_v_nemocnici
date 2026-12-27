# Plánování směn v malé nemocnici – dokumentace

| | |
|---|---|
| Název projektu | Plánování směn v malé nemocnici |
| Autor (kód, dokumentace, diagramy) | Michal Sypecký |
| Typ | školní programátorský projekt |
| Datum, verze | 25. 12. 2026, 1.0 |

## 1. Specifikace požadavků
- Sestavit rozpisy 12hodinových denních (D) a nočních (N) služeb lékařů pro libovolný počet dní, lékařů a pravidel (univerzální pro různé nemocnice).
- Pevná pravidla: počet lékařů ve službě, atestovaný lékař ve službě, dovolená, nedostupnost, nejvyšší počet služeb, nejvyšší počet dní v řadě, žádné dvě služby těsně po sobě (24 h v kuse), zakázané dvojice ve službě i při předávání služby. Preference volna jsou měkké: ovlivní jen pořadí hledání.
- Výpočet běží **paralelně v několika procesech**; jejich počet se zadává před startem.
- Režimy hledání: BEZ OMEZENÍ (všechna řešení), LIMIT N (N řešení), TIMEOUT X (X sekund).
- Výpočet se nespouští sám. Za běhu jde zapnout, zobrazit stav, pozastavit, obnovit, restartovat a ukončit celou aplikaci. Další užitečné funkce: kontrola pravidel a uložení rozpisu do Excelu.
- Jednoduché okno, logování činnosti jednotlivých procesů, srozumitelné chyby, bez externích knihoven.

## 2. Struktura projektu
```
smeny/
├── src/       model.py  solver.py  engine.py  gui.py   (vlastní kód)
├── lib/       místo pro převzatý kód (nepoužito)
├── config/    config.json                              (lékaři a pravidla)
├── test/      test_scheduler.py
├── runs/      vzniká za běhu: logy a nalezené rozpisy (není v Gitu)
└── README.md  .gitignore
```

## 3. Datový model
- **Služba (slot):** `1D` = denní služba 1. dne, `1N` = noční služba 1. dne, `2D`… Interně číslo 0, 1, 2…
- **Rozpis:** seznam služeb v pořadí; každá služba je n-tice jmen lékařů.
- **Lékař:** jméno, atestace, nejvyšší počet služeb, dovolená (dny), nedostupnost a přání volna (služby jako `3N`).

Konfigurace `config/config.json`:

| Klíč | Význam |
|---|---|
| `days` | počet dní (1–62) |
| `workers` | počet procesů (1–32) |
| `mode`, `limit`, `timeout` | režim hledání (`all`/`limit`/`timeout`), počet rozpisů, sekundy |
| `max_consecutive_days` | nejvýš tolik dní služby po sobě |
| `require_attested` | v každé službě je atestovaný lékař |
| `doctors_per_shift` | počet lékařů ve službě D a N |
| `doctors` | `name`, `attested`, `max_shifts`, volitelně `vacation`, `unavailable`, `prefer_off` |
| `forbidden_together` | dvojice, které nesmí sloužit spolu |
| `forbidden_successive` | dvojice, které si nesmí předávat službu |
| `_author` | zástupné pole pro autora (program ho ignoruje) |

## 4. Architektura a běh aplikace

```mermaid
graph LR
  U[Uživatel] --> G[gui.py okno]
  C[config.json] --> D[model.py]
  D --> G
  G --> E[engine.py]
  E -->|fronta úkolů| W[pracovní procesy]
  W --> S[solver.py]
  W -->|fronta řešení| E
  E --> R[(runs/: logy a rozpisy)]
```

```mermaid
sequenceDiagram
  participant U as Uživatel
  participant H as Hlavní proces
  participant W as Pracovní procesy
  U->>H: Spustit hledání
  H->>W: úkoly (začátky rozpisů)
  W-->>H: nalezené rozpisy
  U->>H: Pozastavit / Pokračovat
  H->>W: událost run
  H->>W: událost stop (limit, čas, ukončení)
  W-->>H: konec
```

```mermaid
stateDiagram-v2
  [*] --> Připraveno
  Připraveno --> Běží: Spustit hledání
  Běží --> Pozastaveno: Pozastavit
  Pozastaveno --> Běží: Pokračovat
  Běží --> Ukončeno: hotovo / limit / čas / zastavení
  Ukončeno --> Běží: Spustit hledání / Začít znovu
  Běží --> Běží: Začít znovu
```

**Hledání:** backtracking obsazuje služby po pořadí (1D, 1N, 2D…). Pro každou službu `options` určí přípustné týmy lékařů; když po obsazení nelze pokračovat, algoritmus se vrátí a zkusí jinou možnost. Slepé větve se ořezávají kontrolou, zda lékařům zbývá dost služeb.

**Paralelismus:** `multiprocessing` (procesy; kvůli GIL by vlákna nepočítala současně). `split` rozdělí prostor řešení na různé začátky rozpisů (úkoly, asi 8 na proces). Procesy si je berou z fronty, takže se práce neopakuje a rychlejší proces zvládne víc úkolů.

**Ovládání za běhu:** dvě sdílené události. `run` je smazaná při pauze (procesy ji kontrolují každých 200 kroků a čekají). `stop` ukončí hledání (limit, čas, uživatel). Čas pauzy se do časového limitu nepočítá.

**Proti uváznutí a ztrátě práce:** hlavní proces frontu výsledků vyprazdňuje, dokud některý proces žije; fronta má omezenou velikost a procesy při plné frontě čekají a kontrolují `stop`. Pokud se po 5 s hledání nezastaví, procesy se ukončí násilně. Řešení se průběžně ukládají do souboru, takže paměť neroste.

**Logování:** složka `runs/<čas>/` obsahuje `main.log` (start, konfigurace, výsledek), `worker_N.log` (začátek, konec a přerušení každého úkolu, chyby) a `solutions.jsonl` (jeden rozpis na řádek). Každý proces píše do vlastního souboru, takže se nezamyká.

## 5. Ovládání
Okno vysvětluje každé nastavení přímo u pole. Nastavení (počet dní, počet procesů, režim a podle režimu počet rozpisů nebo sekund) jde měnit jen mimo běh hledání.

| Tlačítko | Funkce |
|---|---|
| Spustit hledání | spustí výpočet podle nastavení |
| Pozastavit / Pokračovat | pozastaví a obnoví hledání |
| Začít znovu | ukončí hledání a spustí ho znovu od začátku |
| Zobrazit lékaře a pravidla | přehled konfigurace |
| Načíst jiný soubor s lékaři | načte jiný `.json` |
| Zkontrolovat pravidla | najde zjevné příčiny, proč rozpis nemusí existovat |
| Uložit vybraný rozpis do Excelu | export do CSV (oddělovač `;`) |
| Jak program funguje? | nápověda |
| Ukončit aplikaci | zastaví všechny procesy a zavře okno |

Stav hledání je napsán větou; činnost jednotlivých procesů je v rámečku „Podrobnosti o výpočtu“. Seznam ukazuje prvních 500 nalezených rozpisů, všechny jsou v `solutions.jsonl`.

## 6. Rozhraní, závislosti, licence
Okno používá `tkinter`. Další části používají `multiprocessing`, `json`, `csv`, `logging`, `itertools`. Vše je ve standardní knihovně Pythonu (licence PSF); na Linuxu může být potřeba balíček `python3-tk`. Převzatý kód projekt neobsahuje. Licence projektu: [např. MIT], © [JMÉNO PŘÍJMENÍ].

## 7. Instalace a spuštění bez IDE
1. Nainstaluj Python 3.9 nebo novější.
2. Rozbal projekt a otevři příkazový řádek ve složce `smeny`.
3. Spusť `python src/gui.py` (případně `python src/gui.py cesta/ke/konfiguraci.json`).
4. Testy: `python -m unittest discover test -v`.

Git: `git init`, `git add .`, `git commit -m "Verze 1.0"`.

## 8. Chybové stavy
| Situace | Reakce |
|---|---|
| chybná hodnota v poli | okno s popisem pole a povoleným rozsahem |
| chybný JSON nebo konfigurace | srozumitelná chyba, hledání se nespustí |
| rozpis nelze sestavit | 0 rozpisů; příčinu napoví „Zkontrolovat pravidla“ |
| export bez vybraného rozpisu | výzva, ať se nejdřív vybere rozpis |
| pád procesu | stav „chyba“, podrobnosti v `worker_N.log` |
| zavření okna / Ukončit aplikaci | zastavení všech procesů |
| změna nastavení za běhu | pole jsou zamčená |

## 9. Testování a ověření
`python -m unittest discover test -v` (10 testů; očekávaný výsledek: všechny projdou).

| Situace | Test | Ověřuje se |
|---|---|---|
| jednoduché plánování | `test_simple_no_24h` | nikdo neslouží dvě služby těsně po sobě |
| dostupnost, dovolená | `test_availability` | lékař na dovolené není v žádné službě |
| kvalifikace | `test_qualification` | v každé službě je atestovaný lékař |
| vztahy mezi lékaři | `test_forbidden_together` | zakázaná dvojice nesloužila spolu |
| změna období | `test_change_of_period` | při 3 dnech má rozpis 6 služeb |
| nedostatek personálu | `test_shortage`, `test_diagnose` | 0 řešení, diagnostika najde problém |
| neplatný vstup | `test_invalid_config` | konfigurace se odmítne |
| paralelismus | `test_parallel_matches_sequential` | více procesů najde stejně řešení jako jeden |
| režim LIMIT | `test_limit` | hledání skončí na požadovaném počtu |

Ruční ověření: režim „Najít všechny možné rozpisy“ → Spustit hledání → Pozastavit (počet prozkoumaných možností se přestane měnit) → Pokračovat → Začít znovu → Ukončit aplikaci (po zavření okna nezůstane žádný proces Pythonu).

## 10. Známé problémy a verze
- Počet řešení roste exponenciálně; režim „všechny rozpisy“ může trvat velmi dlouho a zabrat místo na disku.
- Kontrola pravidel odhalí jen zjevné příčiny.
- Pravidla nenavazují na předchozí období; nehlídá se minimum služeb ani spravedlivé rozdělení.
- Po pádu procesu se jeho úkol nepřiděluje znovu; výsledky pak nemusí být úplné.
- Ukončení nebo restart může trvat až několik sekund.
- Pořadí nalezených rozpisů se může mezi běhy lišit.
- Verze 1.0 (25. 12. 2026): první ucelená verze.
