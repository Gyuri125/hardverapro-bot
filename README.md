# hardverapro-bot

[![CI](https://github.com/Gyuri125/hardverapro-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Gyuri125/hardverapro-bot/actions/workflows/ci.yml)
[![Deal radar](https://github.com/Gyuri125/hardverapro-bot/actions/workflows/radar.yml/badge.svg)](https://github.com/Gyuri125/hardverapro-bot/actions/workflows/radar.yml)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Serverless laptop deal scanner for [Hardverapró](https://hardverapro.hu), the
largest Hungarian classifieds marketplace.

The bot runs on GitHub Actions every **3 hours (8 daily windows)**, scans both consumer
gaming laptops and business/workstation machines (`Quadro`, `RTX A`, `RTX Ada`,
`RTX PRO`), scores every candidate on a transparent **0–100** rubric against your
exact dream configuration, enriches matches with PassMark benchmarks and
optional vision-based keyboard checks, and posts rich embeds to Discord — all
with **zero servers, zero databases, and zero paid infrastructure**.

> 🇭🇺 Magyar nyelvű összefoglaló a dokumentum alján: [Magyar összefoglaló](#magyar-összefoglaló)

---

## Table of contents

- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Example Discord notification](#example-discord-notification)
- [Features](#features)
- [Configuration](#configuration)
- [Keyboard layout & condition from photos](#keyboard-layout--condition-from-photos)
- [Observability & logs](#observability--logs)
- [State files & public-repo safety](#state-files--public-repo-safety)
- [Local development & CLI reference](#local-development--cli-reference)
- [Testing](#testing)
- [Data sources & rate limits](#data-sources--rate-limits)
- [Design notes](#design-notes)
- [Limitations](#limitations)
- [License](#license)
- [Magyar összefoglaló](#magyar-összefoglaló)

---

## Quick start

Deploy your own instance in about 3 minutes:

1. **Fork** this repository.
2. **Create a Discord webhook** in your target channel (*Channel settings → Integrations → Webhooks*) and copy the URL.
3. **Add repository secret** (*Settings → Secrets and variables → Actions → New repository secret*):
   - `DISCORD_WEBHOOK_URL` — your Discord webhook URL *(required)*
   - `GEMINI_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` *(optional — enables photo-based keyboard & condition inspection)*
4. **Enable workflow write permissions** (*Settings → Actions → General → Workflow permissions → Read and write permissions*) so the bot can commit updated state and run logs.
5. **Tune [`config.yaml`](config.yaml)** to match your budget, screen size, profiles, and reference machine.
6. **Run manually once** (*Actions → Hardverapró deal radar → Run workflow*): start with `test_webhook = true`, then `dry_run = true`, and finally an empty run.

---

## How it works

```text
GitHub Actions (every 3h UTC + backup slot)
   │
   ├── fetch public category pages (organic paging) ... dealradar/fetch.py
   ├── parse listing cards ............................ dealradar/parse.py
   ├── pre-filter & reason tracking ................... dealradar/rules.py
   ├── deep scan shortlisted detail pages ............. dealradar/parse.py
   ├── extract specs (CPU, cores, GPU, VRAM, TGP,
   │   RAM, SSD, screen, OLED, KB, defects, notes) .... dealradar/specs.py
   ├── update rolling market medians .................. dealradar/state.py
   ├── match profiles & score 0–100 ................... dealradar/rules.py
   ├── de-duplicate + detect price drops .............. dealradar/state.py
   ├── inspect unknown keyboards via vision (opt.) .... dealradar/vision.py
   ├── enrich PassMark CPU/GPU (cached 30d) ........... dealradar/benchmarks.py
   ├── post Discord embeds + daily summary ............ dealradar/notify.py
   └── write redacted JSONL run log + Job Summary ..... dealradar/runlog.py
```

| Module | Responsibility |
| --- | --- |
| `cli.py` | CLI entrypoint, orchestration, `--self-check`, `--stats`, `--log-file`, GitHub Actions annotations & summary |
| `config.py` | YAML config loading, validation, dataclasses, and `.env` loader |
| `fetch.py` | Polite serial HTTP client (`1.5 s` delay, `4 s → 8 s → 16 s` backoff for `429`/`503`, optional HTML cache) |
| `parse.py` | Hardverapró list/detail HTML parsing (price, seller ratings & negatives, account age, shipping, images) |
| `specs.py` | Accent-insensitive Hungarian spec extraction, boilerplate stripping, workstation GPUs, business model-code screen sizes, VRAM/TGP, CPU cores/threads/TDP, ports (`USB-C`/`PD`/`Thunderbolt`/`USB-A`/`RJ45`/`HDMI`/`DP`/`SD`), factory vs. shop warranty, battery, defects |
| `models.py` | `Specs`, `Listing`, `Hit` dataclasses, workstation & consumer GPU tiers, known laptop VRAM map |
| `rules.py` | Canonical `filter_reason()` + `passes_filters()`, profile matching, market median helper, `sweet_spot` 0–100 rubric & classic fallback scorer |
| `state.py` | `SeenState` (notified, excluded, watched price-drop tracking) and `MarketPriceHistory` (rolling 30-day medians) |
| `benchmarks.py` | PassMark CPU Mark / G3D Mark lookup (correct workstation GPU queries) with 30-day persistent `BenchmarkCache` |
| `vision.py` | Optional OpenAI / Anthropic / Gemini vision client (header auth, structured JSON, sticker & condition note, image-hash cache) |
| `notify.py` | Discord embed builder (thumbnail, 3-column grid, VRAM/TGP warnings, negative rating warnings, message chunking, retry on network errors) & daily summary |
| `links.py` | Safe clickable search URLs for Intel/AMD product pages and laptop specification sheets |
| `runlog.py` | `RunLog` (JSONL), `RunRecord`, `format_stats()`, `format_step_summary()`, and `redact_secrets()` / `RedactingFilter` |

---

## Example Discord notification

```text
[thumbnail: first listing photo]

Lenovo Legion Pro 5 16" OLED / RTX 5060 / Ryzen 7 8845HS / 32 GB / 1 TB
32 GB RAM · 1 TB SSD · DDR5 · garanciás · használt · csomagküldés

Ár: 475 000 Ft            Célár: 460 000 Ft           Pontszám: 100/100

Processzor                Videokártya                 Billentyűzet
Ryzen 7 8845HS [1]        RTX 5060 [2] (8 GB · 115W)  magyar (fotó alapján)
8 mag / 16 szál           G3D Mark: 16 791            gyári kiosztás
CPU Mark: 28 168 [3]      1080p magas, AAA köz.–magas
+204% a te i5-1135G7-hez képest

Kijelző
16" · 165 Hz · OLED · 500 nit · 100% sRGB
+100% fényerő a te 250 nitedhez képest · +61% színtartomány a te 62% sRGB-dhez képest

Hely: Budapest, XI. ker.  Eladó: +22                  Specifikáció [4]
Megjegyzés: garancia 2028.05-ig · akku 96% · doboz + töltő + számla
Miért jó: 100/100 SWEET SPOT · 8 GB GPU · 115W GPU · 32 GB DDR5 · 8 mag / 16 szál · 16" OLED · magyar billentyűzet

[1] Intel / AMD product search   [2] PassMark GPU page (laptop variant)
[3] PassMark CPU page            [4] Model specification search
```

Warning banners automatically appear above the fields when relevant:

- **`KERET FELETT`** (purple) — listing sits inside the optional `stretch_max_price` band above `max_price`.
- **`ÁRCSÖKKENÉS`** — previously notified or watched below-threshold listing dropped by at least `renotify_price_drop_percent`.
- **`GYANÚSAN OLCSÓ`** (red) — price is at or below `cheap_threshold` × rolling market median (possible defect/scam).
- **Seller warnings** — `új fiók – fokozott óvatosság`, `nincs értékelés`, or `N negatív értékelés`.
- **Low-TGP warning** — flags 45W-class chassis (e.g. MSI Thin / Cyborg / GF63) and deducts points.

Keyboard layout states:

| Value | Meaning |
| --- | --- |
| `magyar (a hirdetés szerint)` | Explicitly Hungarian in ad text |
| `magyar (fotó alapján)` | Factory Hungarian keycaps recognised by vision model |
| `magyar matrica (nem gyári)` / `magyar matrica (fotó alapján)` | Applied Hungarian sticker overlay |
| `nem derül ki` | Not stated and not visible — ask the seller |
| `külföldi` / `külföldi (fotó alapján)` | Explicitly foreign — filtered out before delivery |

---

## Features

- **Consumer & workstation coverage.** Matches both gaming GPUs (`RTX 3050–5070`, `RX`, `Arc`) and professional workstation cards (`RTX A1000–A5000`, `RTX 1000–5000 Ada`, `RTX PRO 1000–5000`, `Quadro RTX 3000–5000`, `Quadro P/T`, `NVIDIA T550–T2000`) with accurate PassMark queries and VRAM estimates.
- **Exact `100/100` Sweet Spot scoring.** Directly measures every candidate against your dream spec (no inflated 100s on weak/cheap ads) and lists `hiányzik: ...` gaps right in the notification.
- **Business & gaming screen-size detection.** Parses explicit inches (`15,6"`, `16 colos`, `15,6 FHD+`), ASUS codes (`F15`, `FA507`, `FA607`), Lenovo codes (`15ACH6H`), brand-first titles (`Dell 14 Latitude`, `MSI 15 Cyborg`), and business model codes (`Dell Precision 3571/5570/7670/7770`, `Latitude`, `ThinkPad P14s/P15v/P16/P17/P1`, `HP EliteBook/ProBook 840/850/860`, `ZBook Firefly/Fury/Studio/Power`).
- **Organic-aware pagination.** When page 1 is dominated by promoted ads (`Előresorolva`), the collector automatically fetches extra pages (up to +2 reserve) so organic listings are never starved.
- **Noise & boilerplate resistance.** Accent-insensitive Hungarian normalization, shop catalog footer stripping (`strip_boilerplate`), negation guards (`karcmentes`, `nem OLED`, `"külső OLED monitor"`), and RAM-vs-VRAM disambiguation.
- **Rolling market medians & watched price drops.** Persists 30-day prices in `state/market_prices.json` and tracks below-threshold ads in `state/seen.json` (`watched`) so future price drops trigger alerts.
- **Persistent PassMark cache.** Stores CPU/GPU benchmark lookups in `state/benchmarks_cache.json` for 30 days to reduce latency and avoid Cloudflare friction.
- **Vision keyboard & condition inspection.** Optional single-call inspection via Gemini, OpenAI, or Anthropic (with header-based Gemini auth and structured JSON output), cached by image hash in `state/vision_cache.json`.
- **Self-check & structured observability.** `--self-check` validates config, webhook, vision model availability, and Hardverapró reachability; every scheduled run saves redacted JSONL telemetry (`state/runs.jsonl`), a GitHub Actions Job Summary, and a 14-day downloadable log artifact.

---

## Configuration

Everything lives in [`config.yaml`](config.yaml) (commented in Hungarian to match the marketplace terms).

### `settings`

| Key | Default (`config.yaml`) | Description |
| --- | --- | --- |
| `request_delay` | `1.5` | Seconds between HTTP requests (`robots.txt` asks for `1`) |
| `timeout` / `retries` | `20` / `4` | HTTP timeout and retry count (`4 s → 8 s → 16 s` backoff on `429`/`503`) |
| `webhook_env` | `DISCORD_WEBHOOK_URL` | Environment variable containing the Discord webhook |
| `min_score` | `50` | Minimum score to notify |
| `max_notifications` | `20` | Maximum alerts delivered per run (ranked highest first) |
| `daily_summary` / `daily_summary_hour` | `true` / `18` | Daily digest posted once after this UTC hour |
| `deep_scan` / `deep_scan_limit` | `true` / `80` | Download detail pages for shortlisted candidates |
| `state_file` | `state/seen.json` | Main state path (other state files live in the same directory) |
| `state_retention_days` | `60` | Retention window for seen & watched ads |
| `renotify_price_drop_percent` | `10` | Re-notify when a seen or watched ad drops by this percentage |

### `watches`

A watch defines a public category URL and hard pre/post filters (`min_price`, `max_price`, `exclude_keywords`, `include_keywords`, `keyboard: hu | any`, `min_screen_inch`, `screen_unknown: allow | reject`, `min_cpu_year`, `cpu_year_unknown`, `min_memory_gen`, `exclude_promoted`, `allow_business`, `min_seller_rating`, `locations`).

Each listing remembers its originating watch so multiple watches with different filters never bleed into each other.

### `profiles`

Profiles define what qualifies as a candidate (price band, optional `stretch_max_price`, `deal_price`, keyword rules, and `specs` requirements including `gpu_any`, `cpu_any`, `min_ram_gb`, `min_storage_gb`, `min_refresh_hz`, `strict`). The default configuration tracks:

- `RTX 5060 / 5070 – 500 alatt` (stretch: `520k`)
- `RTX 4070 / 4080 – 500 alatt` (stretch: `520k`)
- `Workstation / Quadro – 500 alatt` (stretch: `520k`)
- `RTX 5050 / 4060 – 450 alatt` (stretch: `480k`)
- `RTX 3060 / 3070 – 350 alatt`
- `RTX 4050 / 3050 – 320 alatt`
- `OLED bármilyen gép – 500 alatt` (stretch: `520k`)
- `Üzleti érték – 32 GB RAM + 1 TB SSD, 400 alatt` (`strict: true`)

### `sweet_spot` & Scoring

When `sweet_spot.enabled: true` is set in `config.yaml`, every matched listing is scored directly out of **100 points** against your exact target machine (`100/100` is awarded **only** when every criterion is met):

| Points | Criterion | Notes |
| --- | --- | --- |
| **0–25** | GPU (6–8+ GB VRAM) | `25` for strong 8+ GB dGPUs (`RTX 4060/4070/5050/5060/5070`, `RTX A2000 8GB`/`A3000+`/`2000+ Ada`/`PRO 2000+`), `22` for 6 GB (`RTX 4050/3060/1000 Ada`), `18` for mid/unknown-VRAM dGPUs (`A2000`), `10` for 4 GB entry; `-4` penalty for low-TGP chassis (`MSI Thin/Cyborg/GF63`) |
| **0–20** | RAM (32+ GB DDR5) | `20` for 32+ GB DDR5, `14` for 24 GB or 32 GB DDR4, `10` for 16 GB |
| **0–15** | CPU (8+ cores / 16+ threads) | `15` for explicit 8c/16t+ or strong H/HX/Ryzen 7–9/Ultra 7–9/Core 7–9 class, `9` for 6c / mid-tier, `5` for other known CPUs |
| **0–18** | Display (16" OLED) | `18` for 16" OLED, `15` for 15"/17" OLED, `9` for 15–17" non-OLED 165 Hz+ / 100% gamut, `6` for 15–17" standard IPS |
| **0–10** | Hungarian keyboard | `10` for factory HU (text or vision photo), `6` for sticker overlay, `2` for unknown (`0` foreign) |
| **0–12** | Price (`≤ 500 000 Ft`) | `12` within budget, `6` in `stretch_max_price` band |

When `sweet_spot` is disabled, the classic heuristic (`40` base + `45` price + `20` specs, clamped to `100`) is used.

### `comparison`

Set your current machine as a baseline (display-only, does not affect scoring):

```yaml
comparison:
  reference_cpu: "i5-1135G7"
  reference_screen_nits: 250
  reference_screen_name: "IdeaPad 3 15ITL6"
  reference_screen_srgb: 62
```

---

## Keyboard layout & condition from photos

Optional and automatically enabled (`enabled: auto`) whenever a supported API key is present in the environment.

| Provider | `provider` | Example `model` | Secret name |
| --- | --- | --- | --- |
| Google AI Studio | `gemini` | `gemini-3.8-flash` | `GEMINI_API_KEY` |
| OpenAI | `openai` | `gpt-4o-mini` | `OPENAI_API_KEY` |
| Anthropic | `anthropic` | `claude-3-5-haiku-latest` | `ANTHROPIC_API_KEY` |

For Gemini, the client downloads listing photos and sends them inline as base64 with the API key passed strictly in the `x-goog-api-key` HTTP header (never in the URL query string) and `responseMimeType: "application/json"`. A single prompt returns:

- `layout`: `hu` / `foreign` / `unclear`
- `confidence`: `0.0–1.0`
- `sticker`: whether Hungarian letters are aftermarket stickers
- `condition_note`: short Hungarian note if damage or original box/charger is clearly visible
- `evidence`: concise justification

When `sweet_spot` is active, confirming a factory Hungarian keyboard via photo upgrades the score by `+8` (from unknown `2` → `10`), and a sticker overlay by `+4` (`2` → `6`). Foreign layouts above `min_confidence` are dropped and marked `excluded: true` so they never appear in the daily summary.

---

## Observability & logs

The bot keeps lightweight, public-repo-safe operational logs at three levels:

1. **Structured run history (`state/runs.jsonl`)**
   - One compact JSON line per real run (capped at the newest **120 entries / 45 days**).
   - Tracks duration, status (`ok`/`error`), redacted error text, pages fetched, listings collected, deep-scan count, per-reason filter drops, vision checks/exclusions, alerts sent, active market median groups, and the top 5 new hits.
   - Query locally anytime with **no network access**:
     ```bash
     python -m dealradar --stats
     python -m dealradar --stats --stats-limit 20
     ```
2. **GitHub Actions Job Summary**
   - Every Actions run posts a Markdown pipeline funnel table, filter drop breakdown, and clickable top-hits table to the run summary page.
   - Guarded by `GITHUB_ACTIONS` so running `pytest` never pollutes the summary page.
3. **Downloadable full debug logs (14-day artifact)**
   - The scheduled workflow runs with `--log-file radar.log` (full `DEBUG` level) and uploads `radar-log-<run_number>` via `actions/upload-artifact@v4` with `if: always()` and `retention-days: 14`.
   - You can pass `--log-file path/to/run.log` locally as well.

---

## State files & public-repo safety

Because this repository is designed to run cleanly as a **public** GitHub repository:

- **No credentials are ever stored in git.** All webhooks and API keys come from GitHub Actions Secrets (or a gitignored `.env` locally).
- **Automatic log redaction.** `dealradar/runlog.py` runs `RedactingFilter` / `redact_secrets()` over file logs, `state/runs.jsonl` error fields, and Job Summaries, scrubbing Discord webhook URLs, Gemini `AIza...` keys, OpenAI/Anthropic `sk-...` keys, `Bearer` tokens, and `?key=` parameters.
- **Header-only Gemini auth.** API keys are never embedded in request URLs.
- **`.gitignore` protections.** `.env`, `.env.*`, `.cache/`, `config.local.yaml`, and `*.log` are excluded from version control.

Files persisted in `state/` (committed back by the workflow via `git pull --rebase origin main && git push`):

| File | Purpose | Retention |
| --- | --- | --- |
| `state/seen.json` | Notified ads, Vision-excluded ads (`excluded: true`), below-threshold price tracking (`watched`), and `meta.last_summary` | `60` days (`state_retention_days`) |
| `state/market_prices.json` | Rolling marketplace price observations per GPU/CPU/brand group | `30` days |
| `state/benchmarks_cache.json` | Cached PassMark CPU Mark and G3D Mark scores | `30` days |
| `state/vision_cache.json` | Image-hash cache of Vision keyboard/condition verdicts | `60` days |
| `state/runs.jsonl` | Compact structured telemetry for each real run | `120` runs / `45` days |

---

## Local development & CLI reference

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env    # Windows PowerShell: Copy-Item .env.example .env
# edit .env and paste your DISCORD_WEBHOOK_URL

python -m dealradar --self-check
python -m dealradar --dry-run --max-pages 1
python -m dealradar --dry-run --show-all --max-pages 2 --log-file local.log
python -m dealradar --stats
```

| Flag | Description |
| --- | --- |
| `--config PATH` | YAML configuration file (default: `config.yaml`) |
| `--dry-run` | Run pipeline and print matches without sending Discord messages or mutating state |
| `--show-all` | Show all threshold-passing hits, including already-seen ones |
| `--max-pages N` | Override `max_pages` per watch |
| `--watch NAME` | Run only watches whose name contains `NAME` |
| `--cache` | Cache downloaded HTML in `.cache/` for faster tuning |
| `--self-check` | Validate config, vision model availability, Discord webhook, and Hardverapró access |
| `--test-webhook` | Send a single test notification to Discord |
| `--log-file PATH` | Write redacted `DEBUG`-level log output to `PATH` |
| `--stats` | Display run history, success rate, filter drop stats, and recent runs from `state/runs.jsonl` |
| `--stats-limit N` | Number of recent runs shown by `--stats` (default: `10`) |
| `-v`, `--verbose` | Enable `DEBUG` logging on `stderr` |

---

## Testing

```bash
python -m pytest -q
```

All tests run completely offline using real Hardverapró HTML snapshots in `tests/fixtures/`, covering parsing, consumer & workstation GPU extraction, VRAM/TGP & CPU core/thread detection, business screen-size heuristics, boilerplate stripping, negation guards, `sweet_spot` 0–100 scoring, rolling market medians, persistent caches, Vision header auth & bonus scoring, Discord embed construction, HTTP 503 backoff, secret redaction, and `RunLog` / `--stats`.

---

## Data sources & rate limits

- **Hardverapró.** Public category pages only, obeying `crawl-delay: 1` (`request_delay: 1.5 s` default) and never touching disallowed search endpoints. Handles transient `429`/`503` responses with bounded exponential backoff (`4 s → 8 s → 16 s`).
- **PassMark.** Queried once per distinct unseen CPU/GPU and cached persistently for 30 days. Gracefully omitted if unavailable.
- **Vision (optional).** Sent only for qualifying ads with unknown keyboard layout and images, capped by `max_checks_per_run` and cached by image hash.
- **Specification links.** Google search links (no scraping of manufacturer sites).

---

## Design notes

- **Why GitHub Actions?** The workload is a few dozen polite HTTP requests per window. GitHub Actions schedules, runs, logs, and stores artifacts for free on public repositories.
- **Why JSON/JSONL in git instead of a database?** Total state is tiny, human-inspectable, diffable in git history, and survives ephemeral runner teardown without cache eviction re-sending old deals.
- **Why fixtures instead of live tests?** Selectors break silently; real HTML snapshots fail fast in CI whenever markup changes.
- **Why strict secret redaction?** On a public repository, logs, summaries, and committed JSONL must be provably safe by default.

---

## Limitations

- Selectors in `dealradar/parse.py` are tailored to Hardverapró's HTML layout (protected by fixtures).
- Hungarian-language marketplace only.
- Reads publicly visible pages only (no login/authentication).
- Scores rank listings against your configured criteria; always verify the ad, seller history, and hardware before purchasing.
- Not affiliated with Hardverapró or PROHARDVER Informatikai Kft.

---

## License

[MIT](LICENSE)

---

## Magyar összefoglaló

A **`hardverapro-bot`** egy szervermentes Hardverapró-figyelő, amely GitHub Actionsön fut **3 óránként (naponta 8 idősávban)** (tartalék futással), és Discordra küldi a beállított szempontok szerint legjobb laptopokat.

- **Gamer és üzleti/workstation gépek:** felismeri a fogyasztói RTX kártyák mellett a `Quadro`, `RTX A`, `RTX Ada` és `RTX PRO` GPU-kat, a VRAM/TGP adatokat (45W-os széria figyelmeztetéssel), a CPU mag/szál számát, valamint a `Precision`, `Latitude`, `ThinkPad`, `EliteBook`, `ProBook` és `ZBook` 15–17"-os típuskódjait.
- **Valódi 100/100 Sweet Spot pontozás:** a `config.yaml`-ban lévő `sweet_spot` blokk pontosan az álomgépedhez mér (pl. 6–8+ GB VRAM + 32 GB DDR5 + 8 mag/16 szál + 16" OLED + magyar billentyűzet ≤ 500 000 Ft), és a Discord kártyán a `hiányzik:` sorban azt is megmutatja, miben tér el a hirdetés.
- **Piaci medián, árkövetés és cache:** 30 napos piaci ár-történet (`state/market_prices.json`), küszöb alatti áresés-figyelés (`state/seen.json`), tartós PassMark cache (`state/benchmarks_cache.json`), és opcionális Gemini/OpenAI/Anthropic fotós billentyűzet- és állapotellenőrzés (`state/vision_cache.json`).
- **Nyilvános repóra kész naplózás:** strukturált `state/runs.jsonl` futási napló (`python -m dealradar --stats`), GitHub Actions Job Summary, 14 napig letölthető `radar.log` artifact, és automatikus titok-maszkolás (webhookok és API-kulcsok sosem kerülhetnek logba vagy gitbe).

Helyi futtatás: `.env` fájlba másolt `DISCORD_WEBHOOK_URL`, majd `python -m dealradar --dry-run` (vagy `python -m dealradar --stats` a futási statisztikákhoz).
