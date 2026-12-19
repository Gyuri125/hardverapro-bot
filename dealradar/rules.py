"""Szűrés, profil-illesztés, piaci medián és pontozás."""

from __future__ import annotations

import re
import statistics

from .config import MarketCompare, Profile, SweetSpotConfig, WatchedFilters
from .models import Hit, Listing, Specs
from .specs import brand as detect_brand
from .specs import norm, strip_boilerplate


def _clean_text(listing: Listing) -> str:
    desc = strip_boilerplate(listing.description)
    return norm(f"{listing.title} {desc}".strip())


# --------------------------------------------------------------------------
#  watch szűrők
# --------------------------------------------------------------------------


def filter_reason(listing: Listing, filters: WatchedFilters, *, final: bool = False) -> str | None:
    """Az első szűrési ok, amiért kiesik a hirdetés, vagy None, ha átmegy.

    `final=False`: a cím alapján döntünk, a leírás még nem ismert.
    `final=True`:  a részoldal már beolvasva, ilyenkor az ismeretlen
                   képernyőméret is kizárható.
    """
    if listing.price is None:
        return "no_price"
    if listing.price < filters.min_price:
        return "price_low"
    if listing.price > filters.max_price:
        return "price_high"
    if filters.exclude_promoted and listing.promoted:
        return "promoted"
    if not filters.allow_business and listing.is_business:
        return "business"
    if filters.min_seller_rating is not None and listing.seller_rating < filters.min_seller_rating:
        return "seller_rating"
    if listing.intent and "keres" in norm(listing.intent):
        return "intent_wanted"
    if filters.keyboard == "hu" and listing.specs.keyboard == "foreign":
        return "keyboard_foreign"

    if filters.min_screen_inch:
        screen = listing.specs.screen_inch
        if screen is None:
            if final and filters.screen_unknown == "reject":
                return "screen_unknown"
        elif screen < filters.min_screen_inch:
            return "screen_small"

    if filters.min_cpu_year:
        year = listing.specs.cpu_year
        if year is None:
            if final and filters.cpu_year_unknown == "reject":
                return "cpu_year_unknown"
        elif year < filters.min_cpu_year:
            return "cpu_old"

    if filters.min_memory_gen and listing.specs.memory_gen is not None:
        if listing.specs.memory_gen < filters.min_memory_gen:
            return "ddr_old"

    text = _clean_text(listing)
    if filters.include_keywords and not any(norm(k) in text for k in filters.include_keywords):
        return "include_keyword"
    if any(norm(k) in text for k in filters.exclude_keywords):
        return "exclude_keyword"

    if filters.locations:
        location = norm(listing.location)
        if not any(norm(loc) in location for loc in filters.locations):
            return "location"

    return None


def passes_filters(listing: Listing, filters: WatchedFilters, *, final: bool = False) -> bool:
    """Kemény szűrők: ár, tiltott szavak, eladó, hely, hirdetés típusa."""
    return filter_reason(listing, filters, final=final) is None


# --------------------------------------------------------------------------
#  profil illesztés
# --------------------------------------------------------------------------


def _keyword_matches(listing: Listing, text: str, keyword: str) -> bool:
    nk = norm(keyword)
    if nk == "oled":
        return listing.specs.oled
    return nk in text


def _contains_any(listing: Listing, text: str, keywords: list[str]) -> bool:
    return any(_keyword_matches(listing, text, keyword) for keyword in keywords)


def _gpu_matches(listing: Listing, wanted: list[str]) -> bool:
    if not wanted:
        return True
    if not listing.specs.gpus:
        return False
    # Csak az első (hirdetett) GPU számít: bolt-leírásokban több gép is szerepel.
    primary = norm(listing.specs.gpus[0])
    return any(norm(w) in primary for w in wanted)


def _cpu_matches(listing: Listing, wanted: list[str]) -> bool:
    if not wanted:
        return True
    cpu = norm(listing.specs.cpu or "")
    if not cpu:
        return False
    return any(norm(w) in cpu for w in wanted)


def _min_ok(actual: int | None, required: int, strict: bool) -> bool:
    """minimum-kritérium; ismeretlen érték strict módban elutasít."""
    if not required:
        return True
    if actual is None:
        return not strict
    return actual >= required


def match_profile(listing: Listing, profile: Profile) -> tuple[bool, list[str]]:
    """Illeszkedik-e a hirdetés a profilra? Visszaadja az okokat is."""
    if listing.price is None:
        return False, []
    upper = profile.max_price
    if profile.stretch_max_price is not None and profile.stretch_max_price > upper:
        upper = profile.stretch_max_price
    if not (profile.min_price <= listing.price <= upper):
        return False, []

    text = _clean_text(listing)
    if profile.none_keywords and _contains_any(listing, text, profile.none_keywords):
        return False, []
    if profile.all_keywords and not all(_keyword_matches(listing, text, k) for k in profile.all_keywords):
        return False, []
    if profile.any_keywords and not _contains_any(listing, text, profile.any_keywords):
        return False, []

    specs = profile.specs
    if not _gpu_matches(listing, specs.gpu_any):
        return False, []
    if not _cpu_matches(listing, specs.cpu_any):
        return False, []

    if not _min_ok(listing.specs.ram_gb, specs.min_ram_gb, specs.strict):
        return False, []
    if not _min_ok(listing.specs.storage_gb, specs.min_storage_gb, specs.strict):
        return False, []
    if not _min_ok(listing.specs.refresh_hz, specs.min_refresh_hz, specs.strict):
        return False, []

    reasons: list[str] = []
    if profile.any_keywords:
        reasons.append("egyezik: " + ", ".join(profile.any_keywords[:3]))
    if specs.gpu_any:
        reasons.append("GPU: " + ", ".join(listing.specs.gpus[:2]).upper())
    return True, reasons


def matches_any_profile(listing: Listing, profiles: list[Profile]) -> bool:
    return any(match_profile(listing, p)[0] for p in profiles)


# --------------------------------------------------------------------------
#  piaci medián
# --------------------------------------------------------------------------


def market_key(listing: Listing, compare: MarketCompare) -> str | None:
    if compare.group_by == "gpu":
        return norm(listing.specs.gpus[0]) if listing.specs.gpus else None
    if compare.group_by == "cpu":
        return norm(listing.specs.cpu) if listing.specs.cpu else None
    return detect_brand(listing.title)


def compute_market_medians(listings: list[Listing], compare: MarketCompare) -> dict[str, int]:
    """Csoportonkénti medián ár a MOST látott hirdetésekből."""
    if not compare.enabled:
        return {}
    groups: dict[str, list[int]] = {}
    for listing in listings:
        if listing.price is None or listing.price <= 0:
            continue
        key = market_key(listing, compare)
        if not key:
            continue
        groups.setdefault(key, []).append(listing.price)

    medians: dict[str, int] = {}
    for key, prices in groups.items():
        if len(prices) >= compare.min_samples:
            medians[key] = int(statistics.median(prices))
    return medians


# --------------------------------------------------------------------------
#  pontozás
# --------------------------------------------------------------------------


def _spec_points(listing: Listing) -> tuple[int, list[str]]:
    specs = listing.specs
    points = 0
    reasons: list[str] = []

    if specs.ram_gb and specs.ram_gb >= 32:
        points += 6
        reasons.append(f"{specs.ram_gb} GB RAM")
    elif specs.ram_gb and specs.ram_gb >= 16:
        points += 3
        reasons.append(f"{specs.ram_gb} GB RAM")

    if specs.storage_gb and specs.storage_gb >= 1024:
        points += 5
        reasons.append(f"{specs.storage_gb // 1024} TB SSD")
    elif specs.storage_gb and specs.storage_gb >= 512:
        points += 3

    if specs.refresh_hz and specs.refresh_hz >= 165:
        points += 4
        reasons.append(f"{specs.refresh_hz} Hz")
    elif specs.refresh_hz and specs.refresh_hz >= 120:
        points += 2

    tier = specs.gpu_tier
    if tier >= 4:
        points += 5
    elif tier == 3:
        points += 3
    elif tier == 2:
        points += 1

    if specs.is_new:
        points += 4
        reasons.append("új / bontatlan")
    if specs.warranty:
        points += 4
        reasons.append("garanciás")
    if specs.oled:
        points += 3
        reasons.append("OLED")
    if specs.keyboard == "hu":
        points += 3
        reasons.append("magyar billentyűzet")

    if specs.gpu_tgp_w and specs.gpu_tgp_w >= 100:
        points += 2
        reasons.append(f"{specs.gpu_tgp_w}W GPU")
    elif specs.low_tgp_model:
        points -= 3
        reasons.append(
            f"alacsony TGP ({specs.gpu_tgp_w}W)" if specs.gpu_tgp_w else "alacsony TGP széria"
        )

    return max(-3, min(points, 20)), reasons


def _price_points(price: int, target: int) -> tuple[int, float]:
    """0..45 pont. A célár körül is ad pontot, hogy ne legyen szakadék."""
    if target <= 0:
        return 0, 0.0
    ratio = (target - price) / target
    scaled = (ratio + 0.10) / 0.30
    return int(min(max(scaled, 0.0), 1.0) * 45), ratio


_STRONG_CPU_RE = re.compile(
    r"^(?:ryzen\s+(?:ai\s+)?[79]\b|i[79][-\s](?:1[2-4]\d{3}(?!\d*u\b))|"
    r"i5[-\s](?:1[2-4][5-9]\d0h|1[34]450hx)\b|"
    r"(?:core\s+)?ultra\s+[79]\b|core\s+[79]\b)"
)
_MID_CPU_RE = re.compile(
    r"^(?:i7[-\s]1[2-4]\d{2,3}u\b|i5[-\s]1[2-4]\d{2,3}|"
    r"ryzen\s+(?:ai\s+)?5\b|(?:core\s+)?ultra\s+5\b|core\s+5\b)"
)


def sweet_spot_keyboard_points(specs: Specs) -> int:
    if specs.keyboard == "hu":
        return 6 if specs.keyboard_note == "matricás" else 10
    if specs.keyboard == "foreign":
        return 0
    return 2


def _sweet_spot_points(
    listing: Listing,
    sweet: SweetSpotConfig,
    over_budget: bool,
) -> tuple[int, list[str]]:
    """Valódi 0..100 pontos skála a felhasználó álomgépéhez mérve.

    100/100 = 8+ GB VRAM dGPU (nem alacsony TGP) + 32+ GB DDR5 + 8c/16t+ CPU
              + 16" OLED + gyári magyar billentyűzet + <= keret (450–500e Ft).
    """
    specs = listing.specs
    reasons: list[str] = []
    missing: list[str] = []

    # 1) GPU (max 25 pont)
    gpu_pts = 0
    vram = specs.estimated_vram_gb
    tier = specs.gpu_tier
    if specs.gpus and not specs.gpus[0].startswith(("iris", "uhd")):
        if tier >= 4 or (tier >= 3 and (vram or 0) >= 8):
            gpu_pts = 25
            reasons.append(f"{vram} GB GPU" if vram else specs.gpus[0].upper())
        elif (vram or 0) >= sweet.min_vram_gb or tier >= 2:
            gpu_pts = 22 if (vram or 0) >= sweet.min_vram_gb else 18
            reasons.append(f"{vram} GB GPU" if vram else specs.gpus[0].upper())
            if (vram or 0) < 8:
                missing.append("8+ GB VRAM")
        else:
            gpu_pts = 10
            missing.append(f"{sweet.min_vram_gb}–8 GB VRAM")

        if specs.gpu_tgp_w and specs.gpu_tgp_w >= 100:
            reasons.append(f"{specs.gpu_tgp_w}W GPU")
        elif specs.low_tgp_model:
            gpu_pts = max(0, gpu_pts - 4)
            reasons.append(
                f"alacsony TGP ({specs.gpu_tgp_w}W)" if specs.gpu_tgp_w else "alacsony TGP széria"
            )
    else:
        missing.append("dedikált GPU")

    # 2) RAM (max 20 pont)
    ram_pts = 0
    if specs.ram_gb and specs.ram_gb >= sweet.min_ram_gb:
        if specs.memory_gen is None or specs.memory_gen >= sweet.min_memory_gen:
            ram_pts = 20
            reasons.append(f"{specs.ram_gb} GB DDR{specs.memory_gen or 5}")
        else:
            ram_pts = 14
            reasons.append(f"{specs.ram_gb} GB DDR{specs.memory_gen}")
            missing.append("DDR5")
    elif specs.ram_gb and specs.ram_gb >= 24:
        ram_pts = 14
        reasons.append(f"{specs.ram_gb} GB RAM")
        missing.append(f"{sweet.min_ram_gb} GB RAM")
    elif specs.ram_gb and specs.ram_gb >= 16:
        ram_pts = 10
        reasons.append(f"{specs.ram_gb} GB RAM")
        missing.append(f"{sweet.min_ram_gb} GB RAM")
    else:
        missing.append(f"{sweet.min_ram_gb} GB DDR5")

    # 3) CPU (max 15 pont)
    cpu_pts = 0
    cpu_norm = norm(specs.cpu or "")
    if (
        (specs.cpu_cores and specs.cpu_cores >= sweet.min_cpu_cores)
        and (specs.cpu_threads is None or specs.cpu_threads >= sweet.min_cpu_threads)
    ) or (specs.cpu_threads and specs.cpu_threads >= sweet.min_cpu_threads):
        cpu_pts = 15
        if specs.cpu_cores and specs.cpu_threads:
            reasons.append(f"{specs.cpu_cores} mag / {specs.cpu_threads} szál")
        else:
            reasons.append(f"{specs.cpu_cores or '?'} magos CPU")
    elif specs.cpu_cores is not None:
        cpu_pts = 9 if specs.cpu_cores >= 6 else 5
        missing.append(f"{sweet.min_cpu_cores} mag / {sweet.min_cpu_threads} szál")
    elif _STRONG_CPU_RE.search(cpu_norm):
        cpu_pts = 15
        reasons.append("8+ mag / 16+ szál osztály")
    elif _MID_CPU_RE.search(cpu_norm):
        cpu_pts = 9
        missing.append(f"{sweet.min_cpu_cores} mag / {sweet.min_cpu_threads} szál")
    elif cpu_norm:
        cpu_pts = 5
        missing.append(f"{sweet.min_cpu_cores} mag / {sweet.min_cpu_threads} szál")
    else:
        missing.append("erős CPU")

    # 4) Kijelző: 16" OLED az ideális (max 18 pont)
    scr_pts = 0
    inch = specs.screen_inch
    is_target_size = inch is not None and (sweet.target_screen_inch - 0.5) <= inch <= (sweet.target_screen_inch + 0.5)
    is_big = inch is not None and inch >= 15.0
    if specs.oled and is_target_size:
        scr_pts = 18
        reasons.append(f'{inch:g}" OLED')
    elif specs.oled and (is_big or inch is None):
        scr_pts = 15
        reasons.append("OLED")
        if inch is not None:
            missing.append(f'{sweet.target_screen_inch:g}"')
    elif is_big and ((specs.refresh_hz or 0) >= 165 or (specs.gamut and "100%" in specs.gamut)):
        scr_pts = 9
        if specs.refresh_hz:
            reasons.append(f"{specs.refresh_hz} Hz")
        missing.append("OLED")
    elif is_big:
        scr_pts = 6
        missing.append("OLED")
    else:
        missing.append(f'{sweet.target_screen_inch:g}" OLED')

    # 5) Magyar billentyűzet (max 10 pont)
    kb_pts = sweet_spot_keyboard_points(specs)
    if specs.keyboard == "hu":
        if specs.keyboard_note == "matricás":
            reasons.append("magyar matrica")
            missing.append("gyári HU bill.")
        else:
            reasons.append("magyar billentyűzet")
    elif specs.keyboard is None:
        missing.append("HU bill. (kérdéses)")

    # 6) Ár (max 12 pont)
    if not over_budget and listing.price is not None and listing.price <= sweet.max_price:
        price_pts = 12
    elif listing.price is not None:
        price_pts = 6
    else:
        price_pts = 0

    total = max(0, min(100, gpu_pts + ram_pts + cpu_pts + scr_pts + kb_pts + price_pts))
    if total == 100:
        reasons.insert(0, "100/100 SWEET SPOT")
    elif missing:
        reasons.append("hiányzik: " + ", ".join(missing[:4]))

    return total, reasons


def score(
    listing: Listing,
    profile: Profile,
    compare: MarketCompare,
    median: int | None,
    sweet_spot: SweetSpotConfig | None = None,
) -> Hit | None:
    matched, reasons = match_profile(listing, profile)
    if not matched or listing.price is None:
        return None

    over_budget = bool(
        profile.stretch_max_price
        and listing.price is not None
        and listing.price > profile.max_price
    )

    if sweet_spot and sweet_spot.enabled:
        points, ss_reasons = _sweet_spot_points(listing, sweet_spot, over_budget)
        reasons = ss_reasons + [r for r in reasons if r.startswith("egyezik:")]
        if over_budget:
            reasons.insert(
                0,
                f"keret felett: {listing.price:,} Ft (keret {profile.max_price:,} Ft)".replace(",", " "),
            )
    else:
        points = 40
        spec_points, spec_reasons = _spec_points(listing)
        points += spec_points
        reasons.extend(spec_reasons)
        if over_budget:
            points -= 5
            reasons.insert(
                0,
                f"keret felett: {listing.price:,} Ft (keret {profile.max_price:,} Ft)".replace(",", " "),
            )

    targets: list[int] = []
    if profile.deal_price:
        targets.append(profile.deal_price)
    if compare.enabled and median:
        market_target = int(median * (1 - compare.good_deal_discount))
        targets.append(market_target)
    target = max(targets) if targets else None

    if target:
        price_points, ratio = _price_points(listing.price, target)
        if not (sweet_spot and sweet_spot.enabled):
            points += price_points
        if ratio > 0:
            reasons.insert(
                0,
                f"ár {ratio * 100:.0f}%-kal a célár alatt "
                f"({listing.price:,} Ft / {target:,} Ft)".replace(",", " "),
            )
        elif ratio > -0.10:
            reasons.insert(
                0,
                f"ár a célár körül ({listing.price:,} Ft / {target:,} Ft)".replace(",", " "),
            )

    if median and listing.price <= median * (1 - compare.good_deal_discount):
        reasons.append(f"piaci medián {median:,} Ft".replace(",", " "))

    suspicious = bool(
        compare.enabled
        and median
        and listing.price is not None
        and listing.price <= median * compare.cheap_threshold
    )
    if suspicious:
        reasons.append("gyanúsan olcsó a piaci mediánhoz képest")

    points = max(0, min(100, points))
    return Hit(
        listing=listing,
        profile=profile.name,
        score=points,
        reasons=reasons,
        target_price=target,
        market_median=median,
        over_budget=over_budget,
        budget=profile.max_price,
        suspiciously_cheap=suspicious,
    )


def best_hit(
    listing: Listing,
    profiles: list[Profile],
    compare: MarketCompare,
    medians: dict[str, int],
    sweet_spot: SweetSpotConfig | None = None,
) -> Hit | None:
    """A legjobb pontszámú profil-találat egy hirdetésre."""
    key = market_key(listing, compare)
    median = medians.get(key) if key else None
    hits = [h for p in profiles if (h := score(listing, p, compare, median, sweet_spot)) is not None]
    if not hits:
        return None
    return max(hits, key=lambda h: h.score)
