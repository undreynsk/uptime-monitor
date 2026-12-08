# Uptime Monitor

[English](README.md) | [Русский](README.ru.md) | **Deutsch**

> Die englische Version ([README.md](README.md)) ist massgebend. Die deutsche kann etwas hinterherhinken.

Asynchroner Dienst zur Verfügbarkeitsüberwachung von Websites, gebaut mit
**FastAPI** und **asyncio**.

Du registrierst Websites über eine REST-API. Ein Hintergrund-Scheduler prüft sie
danach alle nebenläufig in einem festen Intervall (über `httpx`) und speichert den
Verlauf jeder Prüfung - Statuscode, Antwortzeit und ob die Website erreichbar war.

> Ein MVP rund um echtes async I/O: nebenläufige Netzwerkprüfungen mit begrenzter
> Parallelität, eine Hintergrundaufgabe im Lifespan der Anwendung, eine geschichtete
> Architektur und Dependency Injection.

Darauf aufbauend beantwortet ein [LLM-Assistent](#llm-assistent) Fragen zu den
Monitoring-Daten in natürlicher Sprache. Hier auf den [Demodaten](#demodaten):

![Der Assistent beantwortet vier Fragen zu den Demodaten](assets/demo.gif)

---

## Technologie-Stack

| Bereich | Wahl |
| --- | --- |
| Sprache | Python 3.14 |
| Web-Framework | FastAPI + Uvicorn (ASGI) |
| API-Doku | Swagger UI / OpenAPI (automatisch generiert) |
| HTTP-Client | httpx (async) |
| Datenbank | SQLite über SQLAlchemy 2.0 (async) + aiosqlite |
| Validierung / Einstellungen | Pydantic v2, pydantic-settings |
| LLM-Assistent | LangChain (Tool-Calling-Agent) + Groq, Modell `openai/gpt-oss-120b` |
| Vorfallsuche (RAG) | Chroma, eingebettet; lokale Embeddings (all-MiniLM-L6-v2 über ONNX) |
| Tests | pytest, pytest-asyncio |
| Paketverwaltung | uv |
| Containerisierung | Docker |

---

## Projektstruktur

```
app/
  main.py            # FastAPI-App + Lifespan (startet den Hintergrund-Scheduler)
  config.py          # Einstellungen (per Umgebungsvariablen überschreibbar)
  database.py        # Async-Engine, Session-Factory, Fail-fast-DB-Prüfung
  models.py          # SQLAlchemy-Modelle: Site, CheckResult
  schemas.py         # Pydantic-Schemas (API-Ein-/Ausgabe)
  crud.py            # Datenbankoperationen (kennt kein HTTP)
  installation.py    # Einmalige Einrichtung: Tabellen anlegen oder Demodaten erzeugen
  demo.py            # Demodaten: 5 Websites, 60 Tage Prüfungen, Notizen zu Vorfällen
  routers/
    sites.py         # /sites-Endpunkte
  monitor/
    checker.py       # check_site(): prüft EINE Website (reines Netzwerk, keine DB)
    scheduler.py     # run_monitor(): Hintergrundschleife, nebenläufige Prüfungen
  assistant/
    tools.py         # Tools für das LLM: dünne Hüllen um crud
    agent.py         # ask(): Tool-Calling-Agent auf Groq
    incidents.py     # IncidentStore: Notizen zu früheren Vorfällen, Suche nach Bedeutung (Chroma)
tests/
  conftest.py        # In-Memory-Datenbank und HTTP-Client ohne Server für die Tests
  test_api.py        # /sites-Endpunkte: Liste, Prüfverlauf, Statistik
  test_checker.py    # check_site() mit gefälschtem Transport, ohne echtes Netzwerk
  test_database.py   # Tests für die Fail-fast-DB-Prüfung
  test_incidents.py  # der Vorfallspeicher und sein Tool, auf einem temporären Chroma-Speicher
  test_demo.py       # die Demodaten: geplante Vorfälle in den Prüfungen, Notizen passen dazu
  test_tools.py      # was get_checks_for_site über den abgedeckten Zeitraum meldet
scripts/
  bench_async.py         # 50 echte Websites: nacheinander vs. nebenläufig geprüft
  check_groq_key.py      # ist der Groq-API-Key in .env gültig
  probe_tool_calling.py  # welches Tool jedes Groq-Modell für Beispielfragen aufruft
  compare_models.py      # der Assistent auf zwei Modellen gegen bekannte Daten
  ask.py                 # Fragen an den Assistenten über die Kommandozeile (--demo: auf den Demodaten)
```

Die Schichten sind getrennt: `checker` kennt das Netzwerk, aber nicht die Datenbank;
`crud` kennt die Datenbank, aber nicht HTTP; und `scheduler` ist der einzige Ort, an
dem sie zusammentreffen.

---

## Einrichtung

Benötigt [uv](https://docs.astral.sh/uv/). Abhängigkeiten installieren:

```bash
uv sync
```

Das erstellt eine lokale virtuelle Umgebung (`.venv`) und installiert alles aus
`uv.lock`.

Optional, nur für den [LLM-Assistenten](#llm-assistent): `.env.example`
nach `.env` kopieren und dort einen kostenlosen Groq-API-Key eintragen
([console.groq.com/keys](https://console.groq.com/keys), keine Kreditkarte nötig).
Monitoring und Tests laufen ohne ihn. `.env` ist von git ausgeschlossen.

> **Führe alle Befehle aus dem Projektstammverzeichnis aus.** Der Datenbankpfad ist
> relativ; ein Start aus einem anderen Verzeichnis lässt die Anwendung die Datenbank
> am falschen Ort suchen - und sie verweigert den Start, statt eine leere anzulegen.

---

## Datenbank

Die Anwendung erstellt die Datenbank nie von selbst (fail-fast: fehlt die Datenbank,
verweigert sie den Start, statt still eine leere anzulegen). Erstelle sie einmalig
mit dem Installationsbefehl:

```bash
uv run python -m app.installation
```

Alle Tabellen löschen und neu anlegen (**löscht alle Daten**):

```bash
uv run python -m app.installation --force
```

Demodaten für den Assistenten landen in einer eigenen Datenbank und berühren
`monitor.db` nie: siehe [Demodaten](#demodaten).

---

## Server starten

```bash
uv run uvicorn app.main:app --reload
```

Danach die interaktive API-Doku (Swagger UI) öffnen:

```
http://127.0.0.1:8000/docs
```

Beim Start beginnt der Hintergrund-Scheduler, aktive Websites zu prüfen.
Zusammenfassungen pro Runde werden in der Konsole protokolliert, zum Beispiel:

```
Round done: 6 checked, 4 down, took 5.02s
```

---

## Mit Docker ausführen

Image bauen:

```bash
docker build -t uptime-monitor .
```

Die Datenbank einmalig anlegen - in einem gemounteten Volume, damit sie Neustarts übersteht:

```bash
docker run --rm -v ./data:/app/data uptime-monitor python -m app.installation
```

Den Dienst starten (Port 8000 und das Volume `./data` werden durchgereicht):

```bash
docker run -d -p 8000:8000 -v ./data:/app/data --restart unless-stopped --name uptime uptime-monitor
```

Öffne http://127.0.0.1:8000/docs. Logs mit `docker logs -f uptime`, stoppen mit
`docker stop uptime`. Die Datenbank liegt im Volume `./data` (über `DATABASE_URL`) und
übersteht so Neustart und Entfernen des Containers. Ein Named Volume
(`-v uptime-db:/app/data`) funktioniert genauso gut; der Bind-Mount ist hier
gewählt, damit die Datenbankdatei vom Host aus sichtbar bleibt.

### Unter Windows mit WSL2

Geprüft mit Docker Engine innerhalb einer WSL2-Distribution, ohne Docker Desktop:
Build, Dienst und das Schreiben des Schedulers in SQLite über den Bind-Mount
funktionieren, und der veröffentlichte Port ist aus Windows unter
`127.0.0.1:8000` erreichbar.

Eine Besonderheit: WSL2 fährt seine virtuelle Maschine herunter, sobald sie
niemand mehr nutzt, und der Container stoppt mit ihr. `--restart unless-stopped`
startet den Container wieder, sobald Distribution und `docker.service` erneut
laufen, es gehen also keine Daten verloren. Für den Dauerbetrieb lass eine
WSL-Sitzung offen.

---

## Konfiguration

Alle Einstellungen haben Standardwerte und lassen sich über Umgebungsvariablen
überschreiben:

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `CHECK_INTERVAL_SECONDS` | `30` | Pause zwischen den Prüfrunden |
| `REQUEST_TIMEOUT_SECONDS` | `5` | httpx-Timeout für eine Anfrage (pro Phase angewandt) |
| `MAX_CONCURRENT_CHECKS` | `20` | Maximale Anzahl gleichzeitiger Prüfungen |
| `CHECK_DEADLINE_SECONDS` | `15` | Harte Frist für eine Prüfung - Absicherung über dem httpx-Timeout |
| `ROUND_TIMEOUT_SECONDS` | `120` | Harte Frist für eine ganze Runde; bei Ablauf wird sie abgebrochen und der Scheduler macht weiter |
| `DATABASE_URL` | `sqlite+aiosqlite:///./monitor.db` | Verbindungszeichenfolge zur Datenbank |
| `GROQ_API_KEY` | keiner | API-Key für den LLM-Assistenten; nur der Assistent braucht ihn |
| `ASSISTANT_MODEL` | `openai/gpt-oss-120b` | Groq-Modell, das der Assistent verwendet |
| `ASSISTANT_TIMEOUT` | `30` | Timeout für eine LLM-Anfrage, in Sekunden |
| `INCIDENTS_PATH` | `./incidents` | Ordner des Chroma-Speichers mit Notizen zu früheren Vorfällen |

Neben echten Umgebungsvariablen werden die Einstellungen aus `.env` im
Projektverzeichnis gelesen. In Docker wird `.env` nie ins Image kopiert; sie wird
beim Start übergeben: `docker run --env-file .env ...`.

Beispiel (Windows PowerShell):

```powershell
$env:CHECK_INTERVAL_SECONDS = 10
uv run uvicorn app.main:app
```

---

## API

| Methode | Pfad | Beschreibung |
| --- | --- | --- |
| `POST` | `/sites` | Website hinzufügen: `{ "url": "...", "name": "..." }` |
| `GET` | `/sites` | Alle Websites auflisten, jeweils mit der letzten Prüfung |
| `GET` | `/sites/{id}` | Eine Website abrufen |
| `DELETE` | `/sites/{id}` | Eine Website samt Verlauf löschen |
| `GET` | `/sites/{id}/checks?limit=50` | Prüfverlauf, neueste zuerst (`limit` 1-500) |
| `GET` | `/sites/{id}/stats?hours=24` | Uptime und mittlere Antwortzeit über ein Zeitfenster (`hours` 1-720) |

Eine Website gilt als **erreichbar (up)**, wenn sie geantwortet hat und der Statuscode
unter 500 liegt. Ein `4xx` zählt weiterhin als erreichbar (der Server ist gesund, das
Problem liegt an der Anfrage); nur Timeouts, Verbindungsfehler und `5xx` gelten als
nicht erreichbar (down).

`/stats` liefert `uptime_percent`, `avg_response_time_ms`, `checks_total`,
`checks_failed` und `period_hours`. Enthält das Zeitfenster keine einzige Prüfung,
kommen beide Mittelwerte als `null` zurück und nicht als `0`: eine noch nie geprüfte
Website ist etwas anderes als eine, die das ganze Fenster über ausgefallen war.

`GET /sites` ergänzt jede Website um `last_check`: ihre neueste Prüfung, oder `null`,
wenn der Scheduler die Website noch nicht erreicht hat. Eine Anfrage beantwortet so
die Frage „welche Websites sind gerade nicht erreichbar“.

---

## Eine einzelne Prüfung ausprobieren

`checker.py` ist ein Bibliotheksmodul (kein Kommandozeilen-Einstiegspunkt). Um eine
Prüfung interaktiv auszuprobieren, nutze die Python-REPL:

```bash
uv run python
```

```python
import asyncio, httpx
from app.monitor.checker import check_site

async def try_url(url):
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        return await check_site(client, url)

asyncio.run(try_url("https://example.com"))
# CheckOutcome(is_up=True, status_code=200, response_time_ms=120.4, error=None)

asyncio.run(try_url("https://httpbin.org/status/500"))
# CheckOutcome(is_up=False, status_code=500, response_time_ms=310.0, error='http_500')
```

---

## Warum async

Eine Prüfung verbringt fast ihre ganze Zeit mit Warten: DNS, Verbindungsaufbau, TLS,
der Server bereitet die Antwort vor. Prüft man nacheinander, dauert eine Runde so lange
wie die Summe all dieser Wartezeiten. Prüft man nebenläufig, überlappen sich die
Wartezeiten, und die Runde dauert ungefähr so lange wie die langsamsten paar Websites.

`scripts/bench_async.py` misst genau das: 50 echte öffentliche Websites, das echte
`check_site`, die Standardeinstellungen (Timeout 5 s, höchstens 20 Prüfungen gleichzeitig):

| Modus | 50 Websites |
| --- | --- |
| Nacheinander | 35,3 s |
| Nebenläufig (`asyncio.gather` + Semaphore mit 20) | 3,4 s |

Etwa 10-mal schneller. Die sequenzielle Runde hängt an der Summe aller Antwortzeiten
(36,3 s in diesem Lauf), die nebenläufige an den langsamsten Antworten (2,2 s) plus
dem Warten auf einen freien Platz in der Semaphore. Der Gewinn kommt vom Warten auf
das Netzwerk, nicht vom Rechnen: CPU-lastige Arbeit würde durch async nicht schneller.

```bash
uv run python scripts/bench_async.py
```

Die Zahlen hängen vom Netzwerk ab; gemessen im Dezember 2026 über einen Heimanschluss.

---

## LLM-Assistent

Fragen zu den Monitoring-Daten in natürlicher Sprache: „welche Websites sind gerade
nicht erreichbar?“, „warum war der Shop letzte Nacht down - Timeouts oder
Serverfehler?“. Ein Tool-Calling-Agent (LangChain + Groq) entscheidet selbst, welche
Daten er braucht, ruft die vorhandenen Abfragen als Tools auf und antwortet
ausschließlich anhand ihrer Ergebnisse.

Das Modell greift nie auf die Datenbank zu. Es kann nur eines von vier Tools anfordern:

| Tool | Hülle um | Wofür |
| --- | --- | --- |
| `list_sites` | `crud.list_sites_with_last_check` | Site-ID nach Name oder URL finden, sehen, was gerade down ist |
| `get_stats_for_site` | `crud.get_stats_for_site` | Uptime und mittlere Antwortzeit über N Stunden |
| `get_checks_for_site` | `crud.get_checks_for_site` | letzte einzelne Prüfungen mit Fehlerkennungen |
| `search_past_incidents` | `IncidentStore.search` (Chroma) | Notizen zu früheren Vorfällen: „gab es das schon einmal?“ |

Die Tools liefern dasselbe JSON wie die REST-API (gebaut von denselben
Pydantic-Schemas), und eine unbekannte Website kommt als Fehlermeldung zurück, die
das Modell erklären kann, nicht als Absturz.

Fragen werden über die Kommandozeile gestellt, gegen die eigene `monitor.db` (aus jedem
Ordner: das Skript wechselt selbst ins Projektverzeichnis):

```bash
uv run python scripts/ask.py "Which sites are down right now?"
uv run python scripts/ask.py          # interaktiv: mehrere Fragen, leere Zeile beendet
```

```
  -> list_sites()
  -> get_checks_for_site(limit=3, site_id=8)

The site http-500 is down because its last checks all returned HTTP 500 ...

  [openai/gpt-oss-120b, 2.9s]
```

Die Zeilen mit `->` sind die Tool-Aufrufe, die der Agent vor der Antwort gemacht hat.
Fehlender Key, fehlende Datenbank, Rate Limit von Groq oder Timeout enden mit einer
klaren Zeile statt eines Tracebacks. Ebenso eine Frage, die mehr Daten braucht, als
der kostenlose Groq-Tarif in einer Anfrage annimmt (HTTP 413). Jede Frage, ihre
Tool-Aufrufe, die Antwort und jeder Fehler mit vollständigem Traceback landen in
`ask.log` im Projektverzeichnis (von git ausgeschlossen). Einen HTTP-Endpunkt für den
Assistenten gibt es bewusst nicht: Für einen einzelnen Nutzer reicht die
Kommandozeile, und der Kern des Agenten (`ask()`) ist dafür bereit, falls je eine
Oberfläche ihn braucht.

**Antwortet nur über das, was er gesehen hat.** Ein Tool-Ergebnis sagt, welchen
Zeitraum es abdeckt: `get_checks_for_site` liefert die Zeitspanne seiner Prüfungen
und ob es ältere gibt. Der Agent soll nur über diese Spanne antworten und sagen, was
er nicht sieht, statt die letzten Prüfungen für die ganze Geschichte zu halten. Das
ist eine Regel im Prompt: sie senkt das Risiko einer selbstsicheren falschen
Antwort, schließt es aber nicht aus.

**Warum `openai/gpt-oss-120b`.** `scripts/compare_models.py` füllt eine
In-Memory-Datenbank mit bekannten Daten, gibt die korrekten Zahlen aus und stellt
über die echte Agentenschleife sechs Fragen an zwei Modelle. Sowohl `gpt-oss-120b`
als auch `qwen3.8-27b` beantworteten 6 von 6 richtig, darunter eine Frage auf
Russisch und eine zu einer nicht existierenden Website. gpt-oss brauchte 1,6-3,7 s
pro Frage, Qwen 2,3-43 s: gleiche Genauigkeit, aber vorhersagbare Antwortzeit.

### Frühere Vorfälle: ein kleines RAG

Eine Notiz ist ein kurzer englischer Text über einen Vorfall einer Website: was
passiert ist, wann und warum. `search_past_incidents` liefert die Notizen, die der
Anfrage inhaltlich am nächsten sind; „certificate problem“ findet so „the TLS
certificate expired“, ohne ein gemeinsames Wort. Das ist der Retrieval-Teil, den Rest
erledigt der Agent: die gefundenen Notizen landen in seinem Kontext, und er schreibt
die Antwort auf ihrer Grundlage.

- **Kein zusätzlicher Dienst.** Chroma läuft im Prozess, der Speicher ist ein Ordner
  (`INCIDENTS_PATH`). Die Embeddings berechnet das eingebaute Modell von Chroma lokal
  (all-MiniLM-L6-v2 über ONNX, ohne PyTorch); es wird beim ersten Gebrauch einmal
  heruntergeladen, etwa 80 MB. Die anonyme Telemetrie von Chroma ist abgeschaltet.
- **Innen Englisch, außen jede Sprache.** Das eingebaute Modell versteht nur
  Englisch: eine russische Anfrage liegt von allen Notizen ungefähr gleich weit weg.
  Deshalb formuliert der Agent die Suchanfrage selbst auf Englisch, egal in welcher
  Sprache die Frage gestellt wurde.
- **„Nichts Ähnliches“ ist auch eine Antwort.** Eine Vektorsuche liefert immer die
  nächsten Notizen, auch wenn keine zur Frage passt. Treffer jenseits einer
  Distanzschwelle (`MAX_DISTANCE`, an Beispielnotizen gemessen) werden verworfen; der
  Agent bekommt eine leere Liste statt eines falschen Treffers.
- **Eine Notiz beschreibt die Vergangenheit.** Der Agent soll sagen, dass es ein
  früherer Fall ist, und den aktuellen Zustand mit den anderen Tools prüfen.

Vorerst hat nur die Demo Notizen. Der echte Speicher bleibt leer, bis es einen Weg
gibt, ihn zu füllen, und der Assistent antwortet, dass keine Notizen eingerichtet sind.

### Demodaten

Um den Assistenten in Aktion zu sehen, ohne wochenlang echte Websites zu überwachen:

```bash
uv run python -m app.installation --demo
uv run python scripts/ask.py --demo "Shop had timeouts at night last week. Has this happened before?"
```

```
  -> list_sites()
  -> search_past_incidents(query=timeouts at night, site_id=1)
  -> get_checks_for_site(limit=10, site_id=1)

Yes. A similar issue was recorded for the shop from 2026-10-27 to 2026-10-29: every
check between 03:00 and 03:15 UTC timed out because a nightly database backup locked
the orders tables. It was fixed by moving the backup to a read-replica. Recent checks
(last hour) show the site is up with normal response times.

  [openai/gpt-oss-120b, 11.3s]
```

Der erste Befehl baut `demo.db` und `demo-incidents/` von Grund auf: fünf erfundene
Websites auf `example.com`, 60 Tage Prüfungen alle 5 Minuten und Notizen zu vier von
fünf Vorfällen. Die Pfade sind in `app/demo.py` festgelegt, `DATABASE_URL` und
`INCIDENTS_PATH` wirken nicht auf sie: eine vergessene Umgebungsvariable kann keine
erfundenen Vorfälle in `monitor.db` schreiben. Die Demo-Websites sind inaktiv, ein
versehentlich auf der Demodatenbank gestarteter Server prüft sie also nicht. Die
Daten werden ab dem Moment der Erzeugung gerechnet; vor dem Vorführen neu erzeugen,
sonst verschiebt sich „letzte Woche“.

| Website | Was passiert ist | Notiz |
| --- | --- | --- |
| shop | Timeouts um 03:00-03:15, drei Nächte vor etwa 40 Tagen und drei Nächte letzte Woche | eine, zum ersten Mal: das nächtliche Datenbank-Backup |
| api | 3 Stunden nicht erreichbar, vor etwa 20 Tagen | das TLS-Zertifikat war abgelaufen |
| blog | 2 Stunden nicht erreichbar, vor etwa 10 Tagen | DNS-Einträge beim Umzug verloren |
| app | gestern 20 Minuten HTTP 502 | keine: ein frischer Fall, noch nicht aufgeschrieben |
| docs | zwei Tage lang Antworten von 3,5-4,8 s, weiter erreichbar | Suchindex wurde auf demselben Server neu aufgebaut |

Die Demo ist um den Shop herum gebaut: die Timeouts der letzten Woche haben keine
eigene Notiz, und der Agent verbindet sie über die Bedeutung mit der alten.

---

## Tests

```bash
uv run pytest
```

Kein Test greift auf `monitor.db` oder `demo.db` zu: `check_site` läuft gegen
`httpx.MockTransport`, die API-Tests gegen eine SQLite-Datenbank im Speicher, die
Vorfall-Tests gegen einen temporären Chroma-Speicher. Kein Test ruft das LLM auf: die
Tools werden direkt aufgerufen, so wie der Agent sie aufruft. Der einzige
Netzwerkzugriff ist das einmalige Herunterladen des Embedding-Modells beim ersten Lauf.

---

## Roadmap

- Ein Tool, das fehlgeschlagene Prüfungen zu Ausfällen zusammenfasst („down
  16:40-17:00, HTTP 502“), damit der Assistent auch jenseits der letzten 50 Prüfungen
  sagen kann, wann eine Website ausgefallen ist
- Der Agent schreibt Notizen nach einer Untersuchung selbst, mit Prüfungen im Code
  gegen Müllnotizen
