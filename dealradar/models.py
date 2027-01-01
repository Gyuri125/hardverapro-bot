"""Adatmodellek."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # csak típusellenőrzéshez, futásidőben nem kell importálni
    from .benchmarks import BenchResult


@dataclass
class Specs:
    """A hirdetés szövegéből kinyert hardver-információk.

    Minden mező lehet None / üres, ha nem sikerült felismerni.
    """

    gpus: list[str] = field(default_factory=list)
    gpu_vram_gb: int | None = None
    gpu_tgp_w: int | None = None
    low_tgp_model: bool = False
    cpu: str | None = None
    cpu_cores: int | None = None
    cpu_threads: int | None = None
    cpu_tdp_w: int | None = None
    ram_gb: int | None = None
    storage_gb: int | None = None
    refresh_hz: int | None = None
    screen_inch: float | None = None
    oled: bool = False
    memory_gen: int | None = None  # 4 = DDR4, 5 = DDR5
    cpu_year: int | None = None  # a processzor platformjának éve (kb.)
    nits: int | None = None  # kijelző fényereje
    gamut: str | None = None  # pl. "100% sRGB"
    ports: list[str] = field(default_factory=list)  # pl. ["USB-C (PD)", "USB-A", "RJ45", "HDMI"]
    notes: list[str] = field(default_factory=list)  # fontos részletek a leírásból
    keyboard: str | None = None  # "hu" | "foreign" | None (ismeretlen)
    keyboard_source: str | None = None  # "text" | "photo"
    keyboard_note: str | None = None  # pl. "matricás", "fotó alapján"
    is_new: bool = False
    warranty: bool = False
    warranty_type: str | None = None  # "gyári" | "bolti" | None

    def summary(self) -> str:
        """Rövid, emberi összefoglaló a Discord üzenethez."""
        parts: list[str] = []
        if self.cpu:
            parts.append(self.cpu)
        if self.gpus:
            parts.append(self.gpus[0].upper().replace("RTX", "RTX").replace("GTX", "GTX"))
        if self.ram_gb:
            parts.append(f"{self.ram_gb} GB RAM")
        if self.storage_gb:
            parts.append(f"{self.storage_gb} GB SSD" if self.storage_gb < 1024 else f"{self.storage_gb // 1024} TB SSD")
        if self.screen_inch:
            parts.append(f"{self.screen_inch:g}\"")
        if self.refresh_hz:
            parts.append(f"{self.refresh_hz} Hz")
        if self.oled:
            parts.append("OLED")
        if self.is_new:
            parts.append("ÚJ")
        if self.warranty:
            parts.append("garanciás")
        if self.keyboard == "hu":
            parts.append("magyar billentyűzet")
        elif self.keyboard == "foreign":
            parts.append("NEM magyar billentyűzet")
        return " · ".join(parts)

    def details(self) -> str:
        """Rövid felsorolás a Discord leíráshoz (CPU/GPU/kijelző külön mező)."""
        parts: list[str] = []
        if self.ram_gb:
            parts.append(f"{self.ram_gb} GB RAM")
        if self.storage_gb:
            parts.append(
                f"{self.storage_gb} GB SSD" if self.storage_gb < 1024 else f"{self.storage_gb // 1024} TB SSD"
            )
        if self.memory_gen:
            parts.append(f"DDR{self.memory_gen}")
        if self.is_new:
            parts.append("ÚJ")
        if self.warranty:
            parts.append(
                f"{self.warranty_type} garancia" if self.warranty_type else "garanciás"
            )
        return " · ".join(parts)

    def screen_line(self) -> str:
        """Kijelző-adatok: méret, frissítés, panel, fényerő, színhűség."""
        parts: list[str] = []
        if self.screen_inch:
            parts.append(f"{self.screen_inch:g}\"")
        if self.refresh_hz:
            parts.append(f"{self.refresh_hz} Hz")
        if self.oled:
            parts.append("OLED")
        if self.nits:
            parts.append(f"{self.nits} nit")
        if self.gamut:
            parts.append(self.gamut)
        return " · ".join(parts)

    @property
    def estimated_vram_gb(self) -> int | None:
        """Explicit VRAM vagy ismert laptop GPU VRAM."""
        if self.gpu_vram_gb is not None:
            return self.gpu_vram_gb
        if not self.gpus:
            return None
        return _gpu_vram(self.gpus[0])

    @property
    def gpu_tier(self) -> int:
        """0-5 közötti kategória a GPU modellszámából (durva közelítés)."""
        return max((_gpu_tier(gpu) for gpu in self.gpus), default=0)


_GENERATION_TABLE: dict[int, dict[int, int]] = {
    50: {90: 5, 80: 5, 70: 4, 60: 3, 50: 3},
    40: {90: 5, 80: 5, 70: 4, 60: 3, 50: 2},
    30: {90: 4, 80: 4, 70: 3, 60: 2, 50: 1},
    20: {90: 3, 80: 3, 70: 2, 60: 1, 50: 1},
    16: {60: 1, 50: 1},
    10: {80: 1, 70: 1},
}

_WORKSTATION_TIERS: dict[str, int] = {
    "rtx a5000": 5,
    "rtx a4500": 4,
    "rtx a4000": 4,
    "rtx a3000": 3,
    "rtx a2000": 2,
    "rtx a1000": 1,
    "rtx a500": 1,
    "rtx 5000 ada": 5,
    "rtx 4000 ada": 5,
    "rtx 3500 ada": 4,
    "rtx 3000 ada": 4,
    "rtx 2000 ada": 3,
    "rtx 1000 ada": 2,
    "rtx 500 ada": 1,
    "rtx pro 5000": 5,
    "rtx pro 4000": 5,
    "rtx pro 3000": 4,
    "rtx pro 2000": 3,
    "rtx pro 1000": 2,
    "rtx pro 500": 1,
    "quadro rtx 5000": 4,
    "quadro rtx 4000": 3,
    "quadro rtx 3000": 2,
    "quadro p5200": 2,
    "quadro p4200": 2,
    "quadro p3200": 1,
    "quadro t2000": 1,
    "quadro t1200": 1,
    "quadro t1000": 1,
    "quadro t600": 1,
    "quadro t550": 1,
    "nvidia t2000": 1,
    "nvidia t1200": 1,
    "nvidia t1000": 1,
    "nvidia t600": 1,
    "nvidia t550": 1,
    "rtx 5000": 4,
    "rtx 4000": 3,
    "rtx 3000": 2,
    "rtx 2000": 2,
    "rtx 1000": 1,
}

_KNOWN_VRAM_GB: dict[str, int] = {
    "rtx 5090": 24,
    "rtx 5080": 16,
    "rtx 5070": 8,
    "rtx 5060": 8,
    "rtx 5050": 8,
    "rtx 4090": 16,
    "rtx 4080": 12,
    "rtx 4070": 8,
    "rtx 4060": 8,
    "rtx 4050": 6,
    "rtx 3080": 8,
    "rtx 3070": 8,
    "rtx 3060": 6,
    "rtx 3050": 4,
    "rtx a5000": 16,
    "rtx a4500": 16,
    "rtx a4000": 8,
    "rtx a3000": 6,
    "rtx a2000": 4,
    "rtx a1000": 4,
    "rtx 5000 ada": 16,
    "rtx 4000 ada": 12,
    "rtx 3500 ada": 12,
    "rtx 3000 ada": 8,
    "rtx 2000 ada": 8,
    "rtx 1000 ada": 6,
    "rtx 500 ada": 4,
    "rtx pro 5000": 24,
    "rtx pro 4000": 16,
    "rtx pro 3000": 12,
    "rtx pro 2000": 8,
    "rtx pro 1000": 8,
    "rtx pro 500": 6,
    "quadro rtx 5000": 16,
    "quadro rtx 4000": 8,
    "quadro rtx 3000": 6,
    "quadro p5200": 16,
    "quadro p4200": 8,
    "quadro p3200": 6,
    "quadro t2000": 4,
    "quadro t1200": 4,
    "quadro t1000": 4,
    "quadro t600": 4,
    "quadro t550": 4,
    "nvidia t2000": 4,
    "nvidia t1200": 4,
    "nvidia t1000": 4,
    "nvidia t600": 4,
    "nvidia t550": 4,
    "rtx 5000": 16,
    "rtx 4000": 8,
    "rtx 3000": 6,
    "rtx 2000": 8,
    "rtx 1000": 6,
}


def _gpu_vram(gpu: str) -> int | None:
    return _KNOWN_VRAM_GB.get(gpu.strip().lower())


def _gpu_tier(gpu: str) -> int:
    """'rtx 4060' -> 3, 'rtx 5090' -> 5, 'rtx 2000 ada' -> 3, ismeretlen -> 0."""
    low = gpu.strip().lower()
    if low in _WORKSTATION_TIERS:
        return _WORKSTATION_TIERS[low]
    if low.startswith("iris"):
        return 1
    if low.startswith("uhd"):
        return 0

    model = low.split()[-1]

    if low.startswith("radeon"):
        # Integrált Radeon (890M, 880M, 780M, 760M)
        return {"890m": 3, "880m": 2, "780m": 2, "760m": 1, "740m": 1, "680m": 1}.get(model, 0)

    digits = "".join(ch for ch in model if ch.isdigit())
    if not digits:
        return 0
    number = int(digits)

    if low.startswith("rx"):
        if number >= 7900:
            return 5
        if number >= 7800:
            return 4
        if number >= 7600:
            return 3
        if number >= 6600:
            return 2
        return 1
    if low.startswith("arc"):
        return 2

    generation, klass = divmod(number, 100)
    tier = _GENERATION_TABLE.get(generation, {}).get(klass)
    if tier is not None:
        return tier
    # ismeretlen modellszám: generáció alapján óvatos becslés
    if 40 <= generation <= 59:
        return 2
    if 30 <= generation < 40:
        return 1
    return 0


@dataclass
class Listing:
    """Egy hirdetés (listaoldalról, opcionálisan részoldallal kiegészítve)."""

    uadid: str
    title: str
    url: str
    price: int | None = None
    seller: str = ""
    seller_rating: int = 0
    seller_negative: int = 0
    seller_new: bool = False
    seller_meta: str = ""
    watch_name: str = ""
    is_business: bool = False
    location: str = ""
    posted: str = ""
    ribbons: list[str] = field(default_factory=list)
    promoted: bool = False
    condition: str = ""
    intent: str = ""
    description: str = ""
    shipping: bool = False
    images: list[str] = field(default_factory=list)

    specs: Specs = field(default_factory=Specs)

    @property
    def text(self) -> str:
        return f"{self.title} {self.description}".strip()

    @property
    def url_abs(self) -> str:
        if self.url.startswith("http"):
            return self.url
        return "https://hardverapro.hu" + self.url


@dataclass
class Hit:
    """Egy értesítésre érdemes találat."""

    listing: Listing
    profile: str
    score: int
    reasons: list[str] = field(default_factory=list)
    target_price: int | None = None
    market_median: int | None = None
    over_budget: bool = False
    budget: int | None = None
    previous_price: int | None = None
    price_drop_pct: float | None = None
    suspiciously_cheap: bool = False
    cpu_delta_pct: float | None = None
    reference_cpu: str | None = None
    reference_score: int | None = None
    screen_delta_pct: float | None = None
    reference_nits: int | None = None
    gamut_delta_pct: float | None = None
    reference_srgb: int | None = None
    cpu_bench: BenchResult | None = None
    gpu_bench: BenchResult | None = None
