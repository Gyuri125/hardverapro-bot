"""Parancssori belépési pont és a futás vezérlése."""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

from .benchmarks import Benchmarks
from .config import Config, ConfigError, load_config, load_dotenv
from .fetch import FetchError, Fetcher
from .models import Hit, Listing
from .notify import format_huf, send, send_summary, send_test
from .parse import enrich, page_url, parse_detail_page, parse_list_page
from .rules import (
    best_hit,
    compute_market_medians,
    market_key,
    passes_filters,
    sweet_spot_keyboard_points,
)
from .specs import extract, norm, strip_boilerplate
from .state import MarketPriceHistory, SeenState
from .vision import VisionCache, build_client, image_key

log = logging.getLogger("dealradar")

USER_AGENT = "apro-deal-radar/1.0 (+https://github.com/Gyuri125/hardverapro-bot)"


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )


def _ci_error(title: str, message: str) -> None:
    """GitHub Actions annotáció, hogy a hiba okát ne a logban kelljen keresni."""
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::error title={title}::{message}", flush=True)


def _ci_notice(message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice::{message}", flush=True)


# --------------------------------------------------------------------------
#  begyűjtés
# --------------------------------------------------------------------------


def collect(config: Config, fetcher: Fetcher, *, cache: bool, max_pages: int | None = None) -> list[Listing]:
    listings: dict[str, Listing] = {}
    failed = 0

    for watch in config.watches:
        target_pages = max_pages or watch.max_pages
        # Ha a promótált hirdetéseket kizárjuk, egy szinte teljesen promótált
        # kezdőoldal ne vegye el a teljes organikus oldalkeretet (max +2 tartalék).
        max_requests = target_pages + 2 if watch.filters.exclude_promoted else target_pages
        organic_pages = 0

        for page_index in range(max_requests):
            if organic_pages >= target_pages:
                break
            url = page_url(watch.url, page_index)
            try:
                html = fetcher.get(url, use_cache=cache)
            except FetchError as exc:
                failed += 1
                log.error("Nem sikerült letölteni: %s (%s)", url, exc)
                break
            found = parse_list_page(html, url)
            if not found:
                break
            organic_count = sum(1 for item in found if not item.promoted)
            if not watch.filters.exclude_promoted or organic_count >= 20:
                organic_pages += 1
            else:
                log.info(
                    "%s – %d. oldal főleg kiemelt (%d/%d organikus), lapozás folytatása",
                    watch.name,
                    page_index + 1,
                    organic_count,
                    len(found),
                )
            log.info("%s – %d. oldal: %d hirdetés", watch.name, page_index + 1, len(found))
            for listing in found:
                listing.watch_name = watch.name
                listing.specs = extract(listing.text, listing.title)
                listings.setdefault(listing.uadid, listing)

    if failed and not listings:
        raise FetchError("Egyetlen oldalt sem sikerült letölteni.")

    return list(listings.values())


# --------------------------------------------------------------------------
#  feldolgozás
# --------------------------------------------------------------------------


def _watches_for(listing: Listing, config: Config, by_name: dict) -> list:
    if listing.watch_name and listing.watch_name in by_name:
        return [by_name[listing.watch_name]]
    return config.watches


def prepare(
    config: Config,
    fetcher: Fetcher,
    listings: list[Listing],
    *,
    cache: bool,
) -> list[Listing]:
    """Watch szűrők + opcionális részoldal-letöltés (deep scan)."""
    candidates: list[Listing] = []
    seen_urls: set[str] = set()
    watches_by_name = {w.name: w for w in config.watches}

    for listing in listings:
        if listing.uadid in seen_urls:
            continue
        applicable = _watches_for(listing, config, watches_by_name)
        if any(passes_filters(listing, watch.filters) for watch in applicable):
            seen_urls.add(listing.uadid)
            candidates.append(listing)

    if not config.settings.deep_scan or not candidates:
        return candidates

    # Csak azokat a jelölteket töltjük le, amelyek vagy illeszkednek valamelyik
    # profilra, vagy a címből nem derült ki a GPU (lehet, hogy a leírásban van).
    interesting = [
        c
        for c in candidates
        if best_hit(c, config.profiles, config.market, {}, config.sweet_spot) is not None
        or not c.specs.gpus
    ]
    # A legígéretesebbeket dolgozzuk fel először: előbb a profilra illeszkedők,
    # aztán amelyeknél a címből nem derült ki a GPU, végül a többi.
    def scan_priority(candidate: Listing) -> tuple[int, int]:
        if best_hit(candidate, config.profiles, config.market, {}, config.sweet_spot) is not None:
            return (0, candidate.price or 0)
        if not candidate.specs.gpus:
            return (1, candidate.price or 0)
        return (2, candidate.price or 0)

    interesting.sort(key=scan_priority)
    batch = interesting[: config.settings.deep_scan_limit]

    if batch:
        log.info("Részoldalak letöltése: %d db", len(batch))
    enriched: dict[str, Listing] = {}
    for listing in batch:
        try:
            html = fetcher.get(listing.url_abs, use_cache=cache)
        except FetchError as exc:
            log.warning("Részoldal kihagyva (%s): %s", listing.url_abs, exc)
            continue
        detail = parse_detail_page(html)
        enrich(listing, detail)
        listing.specs = extract(listing.text, listing.title)
        enriched[listing.uadid] = listing

    # A deep scan után a leírásban talált tiltott szavak és a képernyőméret
    # is számítanak. A szűrést minden jelöltre alkalmazzuk: ha a méret nem
    # derült ki (mert nem került sorra a deep scanben), az is kiesik.
    result: list[Listing] = []
    for listing in candidates:
        applicable = _watches_for(listing, config, watches_by_name)
        if not any(passes_filters(listing, watch.filters, final=True) for watch in applicable):
            log.debug("Kiszűrve a leírás/méret alapján: %s", listing.title)
            continue
        result.append(listing)
    return result


def collect_market_medians(
    config: Config,
    listings: list[Listing],
    history: MarketPriceHistory,
    *,
    persist: bool,
) -> dict[str, int]:
    """Piaci mediánok a teljes gyűjtésből + tartós ár-történetből."""
    if not config.market.enabled:
        return {}

    watches_by_name = {w.name: w for w in config.watches}
    current: dict[str, tuple[str, int]] = {}
    for listing in listings:
        if listing.price is None or listing.price <= 0:
            continue
        if listing.intent and "keres" in norm(listing.intent):
            continue
        applicable = _watches_for(listing, config, watches_by_name)
        if any(w.filters.exclude_promoted and listing.promoted for w in applicable):
            continue
        clean = norm(f"{listing.title} {strip_boilerplate(listing.description)}")
        if any(
            any(norm(k) in clean for k in w.filters.exclude_keywords) for w in applicable
        ):
            continue
        key = market_key(listing, config.market)
        if not key:
            continue
        current[listing.uadid] = (key, listing.price)
        if persist:
            history.observe(listing.uadid, key, listing.price)

    return history.medians(config.market.min_samples, extra=current)


def evaluate(
    config: Config,
    listings: list[Listing],
    medians: dict[str, int] | None = None,
) -> list[Hit]:
    hits, _ = evaluate_partitioned(config, listings, medians=medians)
    return hits


def evaluate_partitioned(
    config: Config,
    listings: list[Listing],
    medians: dict[str, int] | None = None,
) -> tuple[list[Hit], list[Hit]]:
    """Küszöb feletti és küszöb alatti profil-találatok különválogatva."""
    if medians is None:
        medians = compute_market_medians(listings, config.market)
    if medians:
        log.info("Piaci medián csoportok: %s", ", ".join(f"{k}={format_huf(v)}" for k, v in sorted(medians.items())))

    hits: list[Hit] = []
    below: list[Hit] = []
    for listing in listings:
        hit = best_hit(listing, config.profiles, config.market, medians, config.sweet_spot)
        if not hit:
            continue
        if hit.score >= config.settings.min_score:
            hits.append(hit)
        else:
            below.append(hit)

    hits.sort(key=lambda h: (-h.score, h.listing.price or 0))
    return hits, below


# --------------------------------------------------------------------------
#  kimenet
# --------------------------------------------------------------------------


def refine_keyboards(config: Config, hits: list[Hit]) -> tuple[list[Hit], list[Hit]]:
    """Fotó alapján pontosítja a billentyűzet-kiosztást.

    Csak azokra a találatokra fut, ahol a szövegből nem derült ki a kiosztás,
    és csak akkor, ha van beállított API-kulcs. Visszaadja a megtartott és a
    fotó alapján kizárt találatokat.
    """
    client = build_client(config.vision)
    if client is None:
        return hits, []

    cache = VisionCache(Path(config.settings.state_file).parent / "vision_cache.json")
    cache.load()
    cache.prune()

    kept: list[Hit] = []
    excluded: list[Hit] = []
    checks = 0

    for hit in hits:
        specs = hit.listing.specs
        if specs.keyboard is not None or not hit.listing.images:
            kept.append(hit)
            continue
        if checks >= config.vision.max_checks_per_run:
            kept.append(hit)
            continue

        key = image_key(hit.listing.images)
        result = cache.get(key)
        if result is None:
            result = client.analyze(hit.listing.images[: config.vision.max_images])
            checks += 1
            if result is not None:
                cache.put(key, result)

        if result is None:
            kept.append(hit)
            continue

        if result.condition_note:
            photo_note = f"fotó: {result.condition_note}"
            if photo_note not in specs.notes:
                specs.notes = (specs.notes + [photo_note])[:5]

        if result.layout == "hu" and result.confidence >= config.vision.min_confidence:
            old_kb_pts = sweet_spot_keyboard_points(specs)
            specs.keyboard = "hu"
            specs.keyboard_source = "photo"
            if result.sticker:
                specs.keyboard_note = "matricás"
                hit.reasons.append("magyar matrica (fotó alapján)")
            else:
                specs.keyboard_note = "fotó alapján"
                hit.reasons.append("magyar billentyűzet (fotó alapján)")
            if config.sweet_spot.enabled:
                delta = sweet_spot_keyboard_points(specs) - old_kb_pts
                hit.score = max(0, min(100, hit.score + delta))
                hit.reasons = [
                    r for r in hit.reasons
                    if r != "hiányzik: HU bill. (kérdéses)"
                ]
                hit.reasons = [
                    r.replace(", HU bill. (kérdéses)", "").replace("HU bill. (kérdéses), ", "")
                    for r in hit.reasons
                ]
                if hit.score == 100 and "100/100 SWEET SPOT" not in hit.reasons:
                    hit.reasons.insert(0, "100/100 SWEET SPOT")
            else:
                hit.score = min(100, hit.score + 3)
            log.info("Fotó alapján magyar billentyűzet: %s", hit.listing.title[:60])
            kept.append(hit)
        elif (
            result.layout == "foreign"
            and result.confidence >= config.vision.min_confidence
            and config.vision.exclude_foreign
        ):
            specs.keyboard = "foreign"
            specs.keyboard_source = "photo"
            specs.keyboard_note = result.evidence[:120]
            log.info(
                "Fotó alapján külföldi billentyűzet, kihagyva: %s (%s)",
                hit.listing.title[:60],
                result.evidence[:80],
            )
            excluded.append(hit)
        else:
            specs.keyboard_note = "fotó alapján nem derült ki"
            kept.append(hit)

    kept.sort(key=lambda h: (-h.score, h.listing.price or 0))
    cache.save()
    return kept, excluded


def attach_benchmarks(
    fetcher: Fetcher,
    hits: list[Hit],
    *,
    cache_path: str | Path | None = None,
) -> Benchmarks:
    """PassMark CPU Mark / G3D Mark pontszámok a találatokhoz (best effort)."""
    bench = Benchmarks(fetcher, cache_path=cache_path)
    for hit in hits:
        specs = hit.listing.specs
        hit.cpu_bench = bench.cpu(specs.cpu)
        hit.gpu_bench = bench.gpu(specs.gpus[0] if specs.gpus else None)
        # Csupasz típusszámnál a PassMark-találat adja a márkát (i5-12600HX)
        if hit.cpu_bench and specs.cpu and specs.cpu[:1].isdigit():
            match = re.search(r"(i[3579]-\w+)", hit.cpu_bench.name, re.I)
            if match:
                specs.cpu = match.group(1)
        log.debug(
            "benchmark: %s -> CPU %s, GPU %s",
            hit.listing.title[:40],
            hit.cpu_bench.score if hit.cpu_bench else "nincs",
            hit.gpu_bench.score if hit.gpu_bench else "nincs",
        )
    return bench


def attach_comparison(config: Config, bench: Benchmarks, hits: list[Hit]) -> None:
    """A hirdetett CPU összevetése a felhasználó referenciagépével."""
    reference = config.comparison.reference_cpu
    if not reference:
        return

    ref = bench.cpu(reference)
    if ref is None or not ref.score:
        log.warning("Az összehasonlítás alap-CPU nem található: %s", reference)
        return

    for hit in hits:
        if hit.cpu_bench is None or not hit.cpu_bench.score:
            continue
        hit.cpu_delta_pct = (hit.cpu_bench.score - ref.score) / ref.score * 100.0
        hit.reference_cpu = reference
        hit.reference_score = ref.score

    log.info("Összehasonlítás: %s (%d CPU Mark)", reference, ref.score)


def attach_screen_comparison(config: Config, hits: list[Hit]) -> None:
    """Fényerő- és színhűség-összehasonlítás a saját gép kijelzőjéhez."""
    ref_nits = config.comparison.reference_screen_nits
    ref_srgb = config.comparison.reference_screen_srgb

    for hit in hits:
        specs = hit.listing.specs

        if ref_nits and specs.nits:
            hit.screen_delta_pct = (specs.nits - ref_nits) / ref_nits * 100.0
            hit.reference_nits = ref_nits

        if ref_srgb and specs.gamut:
            match = re.search(r"(\d{2,3})%\s*srgb", specs.gamut, re.I)
            if match:
                coverage = int(match.group(1))
                hit.gamut_delta_pct = (coverage - ref_srgb) / ref_srgb * 100.0
                hit.reference_srgb = ref_srgb


def self_check(config: Config) -> int:
    """Környezet ellenőrzése: konfiguráció, Discord webhook, Hardverapró."""
    problems = 0
    log.info("Önellenőrzés indul")

    log.info(
        "Konfiguráció: %d figyelő, %d profil, min_score=%d",
        len(config.watches),
        len(config.profiles),
        config.settings.min_score,
    )
    _ci_notice(f"Konfiguráció rendben: {len(config.watches)} figyelő, {len(config.profiles)} profil")

    client = build_client(config.vision)
    if client is None:
        if config.vision.enabled == "off":
            vision_state = "kikapcsolva"
        elif os.environ.get(config.vision.api_key_env):
            vision_state = "bekapcsolva, de a kliens nem indul"
        else:
            vision_state = "nincs API-kulcs, kihagyva"
        log.info("Billentyűzet-vision: %s", vision_state)
        _ci_notice(f"Billentyűzet-vision: {vision_state}")

        # Diagnosztika: melyik változó látszik egyáltalán? (Értéket nem írunk ki.)
        key_names = (
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "GOOGLE_GENAI_API_KEY",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
        )
        summary_lines = ["| Változó | Állapot |", "|---|---|"]
        for name in key_names:
            value = os.environ.get(name)
            status = f"beállítva ({len(value)} karakter)" if value else "nincs"
            log.info("  %s: %s", name, status)
            _ci_notice(f"{name}: {status}")
            summary_lines.append(f"| `{name}` | {status} |")

        summary_path = (
            os.environ.get("GITHUB_STEP_SUMMARY")
            if os.environ.get("GITHUB_ACTIONS")
            else None
        )
        if summary_path:
            try:
                with open(summary_path, "a", encoding="utf-8") as handle:
                    handle.write("### API-kulcsok\n\n" + "\n".join(summary_lines) + "\n")
            except OSError:  # pragma: no cover
                pass
    else:
        ok, message = client.check_model()
        if ok:
            log.info(
                "Billentyűzet-vision: aktív (%s, %s)", config.vision.provider, config.vision.model
            )
            _ci_notice(f"Billentyűzet-vision: aktív ({config.vision.provider}, {message})")
        else:
            log.warning("Billentyűzet-vision modell hiba: %s", message)
            _ci_error(
                "Vision modell hiba",
                f"{message}. Ellenőrizd a keyboard_vision.model és api_key_env beállítást.",
            )

    # --- Discord webhook ---
    webhook = config.settings.webhook_url
    if not webhook:
        log.error("A %s környezeti változó nincs beállítva", config.settings.webhook_env)
        _ci_error(
            "Hiányzó webhook secret",
            f"A(z) {config.settings.webhook_env} secret nem érhető el. "
            "Settings -> Secrets and variables -> Actions -> Secrets.",
        )
        problems += 1
    elif not webhook.startswith("https://discord.com/api/webhooks/"):
        log.error("A webhook URL formátuma hibás")
        _ci_error(
            "Hibás webhook URL",
            "A secret értéke nem https://discord.com/api/webhooks/... formátumú.",
        )
        problems += 1
    else:
        try:
            response = requests.get(webhook, timeout=10)
        except requests.RequestException as exc:
            log.error("A Discord nem elérhető: %s", exc)
            _ci_error("Discord nem elérhető", f"Hálózati hiba: {exc}")
            problems += 1
        else:
            if response.status_code == 200:
                data = response.json()
                log.info(
                    "Webhook rendben: %s (csatorna: %s)",
                    data.get("name") or "(névtelen)",
                    data.get("channel_id"),
                )
                _ci_notice("A Discord webhook érvényes")
            else:
                log.error("A webhook ellenőrzése HTTP %s", response.status_code)
                _ci_error(
                    "Érvénytelen webhook",
                    f"A Discord HTTP {response.status_code}-at adott. "
                    "Lehet, hogy törölték vagy újragenerálták.",
                )
                problems += 1

    # --- Hardverapró ---
    fetcher = Fetcher(
        user_agent=USER_AGENT,
        delay=config.settings.request_delay,
        timeout=config.settings.timeout,
        retries=max(config.settings.retries, 4),
    )
    try:
        html = fetcher.get(config.watches[0].url)
    except FetchError as exc:
        log.error("A Hardverapró nem elérhető: %s", exc)
        _ci_error(
            "Hardverapró nem elérhető",
            f"{exc}. A GitHub runner IP-címét blokkolhatja az oldal, vagy hálózati hiba van.",
        )
        problems += 1
    else:
        found = parse_list_page(html)
        if found:
            log.info("Hardverapró rendben: %d hirdetés az első oldalon", len(found))
            _ci_notice(f"Hardverapró rendben: {len(found)} hirdetés az első oldalon")
        else:
            log.error("Az oldal letöltődött, de nem találtam hirdetést")
            _ci_error(
                "Üres oldal",
                "A Hardverapró válaszolt, de a parser nem talált hirdetést. "
                "Valószínűleg megváltozott a HTML.",
            )
            problems += 1

    if problems:
        log.error("Önellenőrzés: %d probléma", problems)
        return 1

    log.info("Önellenőrzés: minden rendben")
    return 0


def print_table(hits: list[Hit], limit: int = 25) -> None:
    if not hits:
        print("Nincs a pontszám-küszöböt elérő találat.")
        return
    print()
    print(f"{'PONT':>5}  {'ÁR':>13}  {'CPU':>7}  {'PROFIL':<34}  CÍM")
    print("-" * 128)
    for hit in hits[:limit]:
        price = format_huf(hit.listing.price)
        cpu = str(hit.cpu_bench.score) if hit.cpu_bench else "–"
        score = f"{hit.score}{'!' if hit.over_budget else ''}"
        print(f"{score:>5}  {price:>13}  {cpu:>7}  {hit.profile[:34]:<34}  {hit.listing.title[:56]}")
    if any(hit.over_budget for hit in hits[:limit]):
        print("  ! = a beállított árkeret felett, csak kiemelkedő deal esetén")
    if len(hits) > limit:
        print(f"... és további {len(hits) - limit} találat")
    print()


# --------------------------------------------------------------------------
#  main
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dealradar",
        description="Hardverapró deal radar – jó használt laptopok keresése és Discord értesítés.",
    )
    parser.add_argument("--config", default="config.yaml", help="a YAML konfiguráció (alap: config.yaml)")
    parser.add_argument("--dry-run", action="store_true", help="ne küldjön Discordra, csak listázza")
    parser.add_argument("--cache", action="store_true", help="a letöltött oldalak cache-elése a .cache mappába")
    parser.add_argument("--max-pages", type=int, default=None, help="oldalak felülírása figyelőnként")
    parser.add_argument("--watch", default=None, help="csak azok a figyelők, amelyek nevében szerepel ez a szöveg")
    parser.add_argument("--show-all", action="store_true", help="az összes találat kiírása a küszöb alattiakkal együtt")
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="környezet ellenőrzése (konfiguráció, webhook, Hardverapró), hirdetéskeresés nélkül",
    )
    parser.add_argument(
        "--test-webhook",
        action="store_true",
        help="csak egy tesztüzenetet küld a Discord webhookra, majd kilép",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="részletes napló")
    return parser


def maybe_send_summary(
    config: Config, state: SeenState, webhook: str | None, *, dry_run: bool
) -> None:
    """Naponta egyszer, a beállított óra után összefoglalót küld."""
    if not config.settings.daily_summary or not webhook:
        return

    now = datetime.now(timezone.utc)
    if now.hour < config.settings.daily_summary_hour:
        return

    today = now.date().isoformat()
    if state.meta.get("last_summary") == today:
        return

    items = [
        item
        for item in state.items.values()
        if not item.get("excluded") and (item.get("notified_at") or "").startswith(today)
    ]
    if not items:
        return

    send_summary(webhook, today, items, dry_run=dry_run)
    log.info("Napi összefoglaló elküldve (%d találat)", len(items))
    if not dry_run:
        state.meta["last_summary"] = today
        state.dirty = True


def run(args: argparse.Namespace) -> int:
    _setup_logging(args.verbose)

    # Helyi fejlesztéshez: a .env fájlból is beolvassa a webhookot.
    # GitHubon nincs .env, ott a Secretből jön.
    if load_dotenv():
        log.debug(".env betöltve")

    config = load_config(args.config)

    webhook = config.settings.webhook_url
    if args.test_webhook:
        if not webhook and not args.dry_run:
            raise ConfigError(f"Hiányzik a {config.settings.webhook_env} környezeti változó.")
        if webhook:
            send_test(webhook, dry_run=args.dry_run)
            log.info("Teszt üzenet elküldve.")
        return 0

    if args.self_check:
        return self_check(config)

    if not webhook:
        if args.dry_run:
            log.warning("Nincs %s környezeti változó – dry-run módban maradunk.", config.settings.webhook_env)
        else:
            raise ConfigError(
                f"Hiányzik a {config.settings.webhook_env} környezeti változó "
                f"(Discord webhook URL). Dry-runhoz add meg a --dry-run kapcsolót."
            )

    if args.watch:
        needle = args.watch.lower()
        available = [w.name for w in config.watches]
        config.watches = [w for w in config.watches if needle in w.name.lower()]
        if not config.watches:
            raise ConfigError(f"Nincs '{args.watch}' nevű figyelő. Elérhetők: {available}")

    dry = args.dry_run or not webhook
    cache_dir = Path(".cache") if args.cache else None
    fetcher = Fetcher(
        user_agent=USER_AGENT,
        delay=config.settings.request_delay,
        timeout=config.settings.timeout,
        retries=config.settings.retries,
        cache_dir=cache_dir,
    )

    state_dir = Path(config.settings.state_file).parent
    state = SeenState(config.settings.state_file, config.settings.state_retention_days)
    state.load()
    removed = state.prune()
    if removed:
        log.info("State: %d régi bejegyzés törölve", removed)

    market_history = MarketPriceHistory(state_dir / "market_prices.json")
    market_history.load()
    market_history.prune()

    log.info("Indulás: %d figyelő, %d profil", len(config.watches), len(config.profiles))
    listings = collect(config, fetcher, cache=args.cache, max_pages=args.max_pages)
    log.info("Összes egyedi hirdetés: %d", len(listings))

    candidates = prepare(config, fetcher, listings, cache=args.cache)
    log.info("Szűrők után: %d", len(candidates))

    medians = collect_market_medians(config, listings, market_history, persist=not dry)
    hits, below_hits = evaluate_partitioned(config, candidates, medians=medians)
    log.info("Küszöb feletti találat: %d", len(hits))

    if not dry:
        for bhit in below_hits:
            state.record_watched(
                bhit.listing.uadid,
                bhit.listing.price,
                bhit.score,
                bhit.listing.title,
            )

    new_hits: list[Hit] = []
    for hit in hits:
        uadid = hit.listing.uadid
        if state.is_new(uadid):
            watched_drop = state.watched_price_drop(
                uadid, hit.listing.price, config.settings.renotify_price_drop_percent
            )
            if watched_drop:
                hit.previous_price, hit.price_drop_pct = watched_drop
            new_hits.append(hit)
            continue
        drop = state.price_drop(
            uadid, hit.listing.price, config.settings.renotify_price_drop_percent
        )
        if drop:
            hit.previous_price, hit.price_drop_pct = drop
            new_hits.append(hit)

    skipped = len(hits) - len(new_hits)
    if skipped:
        log.info("%d találat már ismert, kihagyva", skipped)

    excluded: list[Hit] = []
    if new_hits:
        new_hits, excluded = refine_keyboards(config, new_hits)
        if excluded and not dry:
            for hit in excluded:
                state.mark(hit, excluded=True)

    new_hits = new_hits[: config.settings.max_notifications]
    if new_hits:
        bench_cache = state_dir / "benchmarks_cache.json"
        bench = attach_benchmarks(fetcher, new_hits, cache_path=bench_cache)
        attach_comparison(config, bench, new_hits)
        attach_screen_comparison(config, new_hits)
        if not dry:
            bench.save_cache()

    if excluded:
        excluded_ids = {id(hit) for hit in excluded}
        hits = [hit for hit in hits if id(hit) not in excluded_ids]

    print_table(hits if args.show_all else new_hits)

    sent: set[str] = set()
    if new_hits:
        sent = send(webhook or "", new_hits, dry_run=dry)
        if not dry:
            for hit in new_hits:
                if hit.listing.uadid in sent:
                    state.mark(hit)

    maybe_send_summary(config, state, webhook, dry_run=dry)

    if not dry:
        state.save()
        market_history.save()
    log.info("Kész. Elküldve: %d, state mérete: %d", len(sent), len(state))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (ConfigError, FetchError) as exc:
        log.error("%s", exc)
        _ci_error("Hiba", str(exc))
        return 1
    except RuntimeError as exc:
        # pl. Discord hiba / rate limit
        log.error("%s", exc)
        _ci_error("Hiba", str(exc))
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
