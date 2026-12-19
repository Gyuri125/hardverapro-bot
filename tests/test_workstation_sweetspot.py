"""Workstation / Quadro GPU, üzleti képernyőméret és 100/100 sweet spot tesztek."""

from __future__ import annotations

from pathlib import Path

from dealradar import cli
from dealradar.benchmarks import gpu_queries
from dealradar.config import (
    Config,
    MarketCompare,
    Profile,
    ProfileSpecs,
    Settings,
    SweetSpotConfig,
    VisionConfig,
    load_config,
)
from dealradar.models import Hit, Listing, Specs
from dealradar.notify import build_embed
from dealradar.rules import best_hit, score
from dealradar.specs import extract
from dealradar.vision import VisionResult

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
#  workstation GPU-k és tier / VRAM / PassMark
# --------------------------------------------------------------------------


def test_workstation_gpu_extraction():
    assert extract("Dell Precision 5570 i7-12800H RTX A2000 8GB").gpus == ["rtx a2000"]
    assert extract("HP ZBook Studio 16 RTX 2000 Ada 8GB").gpus == ["rtx 2000 ada"]
    assert extract("ThinkPad P16 Gen 2 RTX 3500 Ada 12GB").gpus == ["rtx 3500 ada"]
    assert extract("Precision 7680 RTX PRO 2000 8GB").gpus == ["rtx pro 2000"]
    assert extract("HP ZBook 17 G5 i7-8850H Quadro P3200").gpus == ["quadro p3200"]
    assert extract("ThinkPad P15 Quadro RTX 3000 6GB").gpus == ["quadro rtx 3000"]
    assert extract("ThinkPad P14s Gen 3 i7-1260P NVIDIA T550 4GB").gpus == ["nvidia t550"]


def test_workstation_gpu_vram_extraction():
    specs = extract("HP ZBook Studio 16 RTX 2000 Ada 8GB 32GB DDR5")
    assert specs.gpu_vram_gb == 8
    assert specs.estimated_vram_gb == 8

    # Ismert modell VRAM becslése explicit jelzés nélkül
    assert extract("Lenovo Legion 5 RTX 4060 16GB").estimated_vram_gb == 8
    assert extract("Acer Nitro RTX 4050 16GB").estimated_vram_gb == 6
    assert extract("Dell Precision RTX 3000 Ada").estimated_vram_gb == 8


def test_workstation_gpu_tiers():
    assert Specs(gpus=["rtx a1000"]).gpu_tier == 1
    assert Specs(gpus=["rtx a2000"]).gpu_tier == 2
    assert Specs(gpus=["rtx a3000"]).gpu_tier == 3
    assert Specs(gpus=["rtx a4000"]).gpu_tier == 4
    assert Specs(gpus=["rtx a5000"]).gpu_tier == 5
    assert Specs(gpus=["rtx 2000 ada"]).gpu_tier == 3
    assert Specs(gpus=["rtx 3500 ada"]).gpu_tier == 4
    assert Specs(gpus=["rtx 4000 ada"]).gpu_tier == 5
    assert Specs(gpus=["quadro rtx 3000"]).gpu_tier == 2
    assert Specs(gpus=["nvidia t550"]).gpu_tier == 1


def test_workstation_passmark_queries():
    assert gpu_queries("rtx a2000")[0] == "RTX A2000 Laptop GPU"
    assert gpu_queries("rtx 2000 ada")[0] == "RTX 2000 Ada Generation Laptop GPU"
    assert gpu_queries("rtx pro 2000")[0] == "RTX PRO 2000 Laptop GPU"
    assert gpu_queries("quadro rtx 3000")[0] == "Quadro RTX 3000 Laptop GPU"
    assert gpu_queries("nvidia t550")[0] == "T550 Laptop GPU"


# --------------------------------------------------------------------------
#  üzleti / workstation képernyőméretek és CPU mag/szál
# --------------------------------------------------------------------------


def test_business_screen_size_heuristics():
    assert extract("Dell Precision 5570 i7-12800H RTX A2000").screen_inch == 15.6
    assert extract("Dell Precision 3571 i9-12900H RTX A2000").screen_inch == 15.6
    assert extract("Dell Precision 7670 i7-12600HX").screen_inch == 16.0
    assert extract("Dell Precision 7770 i9-12950HX").screen_inch == 17.3
    assert extract("Dell Latitude 7440 i7-1365U").screen_inch == 14.0
    assert extract("Dell Latitude 7340 i5-1345U").screen_inch == 13.3
    assert extract("Lenovo ThinkPad P16 Gen 2 RTX 2000 Ada").screen_inch == 16.0
    assert extract("Lenovo ThinkPad P15v Gen 3").screen_inch == 15.6
    assert extract("Lenovo ThinkPad P17 Gen 2").screen_inch == 17.3
    assert extract("Lenovo ThinkPad P14s Gen 3").screen_inch == 14.0
    assert extract("Lenovo ThinkPad P1 Gen 6").screen_inch == 16.0
    assert extract("HP EliteBook 840 G10 i7-1360P").screen_inch == 14.0
    assert extract("HP EliteBook 860 G10").screen_inch == 16.0
    assert extract("HP ProBook 650 G9 i5-1235U").screen_inch == 15.6
    assert extract("HP ZBook Firefly 16 G10").screen_inch == 16.0
    assert extract("HP ZBook Fury 17 G8").screen_inch == 17.0


def test_cpu_cores_and_threads_extraction():
    s1 = extract("Ryzen 7 8845HS 8 mag 16 szálas gamer laptop")
    assert s1.cpu_cores == 8
    assert s1.cpu_threads == 16

    s2 = extract("CoreUltra7-155H 8/16mag 22szál")
    assert s2.cpu_cores == 16
    assert s2.cpu_threads == 22

    s3 = extract("i7-13700H 14C/20T 32GB DDR5")
    assert s3.cpu_cores == 14
    assert s3.cpu_threads == 20


# --------------------------------------------------------------------------
#  100/100 Sweet Spot pontozás
# --------------------------------------------------------------------------


def test_sweet_spot_dream_machine_scores_100():
    cfg = load_config(ROOT / "config.yaml")
    title = (
        'Lenovo Legion Pro 5 16" OLED RTX 5060 8GB '
        "Ryzen 7 8845HS 8 mag 16 szál 32GB DDR5 1TB SSD magyar billentyűzet"
    )
    listing = Listing(uadid="1", title=title, url="https://x/1", price=480_000)
    listing.specs = extract(title)
    hit = best_hit(listing, cfg.profiles, MarketCompare(enabled=False), {}, cfg.sweet_spot)
    assert hit is not None
    assert hit.score == 100
    assert any("100/100 SWEET SPOT" in r for r in hit.reasons)


def test_sweet_spot_ranking_near_misses():
    cfg = load_config(ROOT / "config.yaml")

    def eval_title(title: str, price: int) -> int:
        listing = Listing(uadid="1", title=title, url="https://x/1", price=price)
        listing.specs = extract(title)
        hit = best_hit(listing, cfg.profiles, MarketCompare(enabled=False), {}, cfg.sweet_spot)
        assert hit is not None
        return hit.score

    dream = eval_title(
        'Lenovo Legion 5 16" OLED RTX 5060 8GB Ryzen 7 8845HS 32GB DDR5 1TB SSD magyar billentyűzet',
        480_000,
    )
    workstation_dream = eval_title(
        'HP ZBook Studio 16" OLED RTX 2000 Ada 8GB i7-13800H 32GB DDR5 1TB SSD magyar billentyűzet',
        490_000,
    )
    no_oled = eval_title(
        'Lenovo Legion 5 16" IPS 165Hz RTX 5060 8GB Ryzen 7 8845HS 32GB DDR5 1TB SSD magyar billentyűzet',
        450_000,
    )
    low_tgp = eval_title(
        'MSI Cyborg 15 15.6" IPS 144Hz RTX 5060 8GB Core 7 240H 32GB DDR5 1TB SSD magyar billentyűzet',
        390_000,
    )
    weak_ram = eval_title(
        'Lenovo LOQ 15 15.6" IPS 144Hz RTX 4060 8GB Ryzen 5 220 16GB DDR5 512GB SSD',
        330_000,
    )

    assert dream == 100
    assert workstation_dream == 100
    assert no_oled < dream
    assert low_tgp < no_oled
    assert weak_ram < low_tgp


def test_workstation_listing_matches_workstation_profile():
    cfg = load_config(ROOT / "config.yaml")
    title = "Dell Precision 5570 i7-12800H / RTX A2000 8GB / 32GB DDR5 / 512GB SSD / magyar billentyűzet"
    listing = Listing(uadid="1", title=title, url="https://x/1", price=450_000)
    listing.specs = extract(title)
    hit = best_hit(listing, cfg.profiles, MarketCompare(enabled=False), {}, cfg.sweet_spot)
    assert hit is not None
    assert "Workstation" in hit.profile
    assert hit.score >= 85


def test_vision_bonus_lifts_unknown_dream_machine_to_100(monkeypatch, tmp_path):
    class Stub:
        def analyze(self, urls):
            return VisionResult("hu", 0.99, "gyári magyar kiosztás")

    monkeypatch.setattr(cli, "build_client", lambda cfg: Stub())
    title = 'Lenovo Legion 5 16" OLED RTX 5060 8GB Ryzen 7 8845HS 32GB DDR5 1TB SSD'
    listing = Listing(uadid="1", title=title, url="https://x/1", price=475_000, images=["https://a/1.jpg"])
    listing.specs = extract(title)
    cfg = Config(
        settings=Settings(state_file=str(tmp_path / "seen.json")),
        vision=VisionConfig(enabled="on"),
        sweet_spot=SweetSpotConfig(enabled=True),
        profiles=[
            Profile(
                name="P",
                max_price=500_000,
                specs=ProfileSpecs(gpu_any=["5060"]),
            )
        ],
    )
    hit = score(listing, cfg.profiles[0], MarketCompare(enabled=False), None, cfg.sweet_spot)
    assert hit is not None
    assert hit.score == 92

    kept, _ = cli.refine_keyboards(cfg, [hit])
    assert kept[0].score == 100
    assert any("100/100 SWEET SPOT" in r for r in kept[0].reasons)


def test_embed_shows_estimated_vram_and_cores():
    title = 'HP ZBook Studio 16" OLED RTX 2000 Ada Ryzen 7 8845HS 8 mag 16 szál 32GB DDR5'
    listing = Listing(uadid="1", title=title, url="https://x/1", price=480_000)
    listing.specs = extract(title)
    embed = build_embed(Hit(listing=listing, profile="Workstation", score=92))
    fields = {f["name"]: f["value"] for f in embed["fields"]}
    assert "8 mag / 16 szál" in fields["Processzor"]
    assert "~8 GB" in fields["Videokártya"]


def test_external_oled_monitor_is_not_laptop_oled():
    desc = "Végig külső OLED monitorra kötve, a saját kijelzője 17.3\" QHD IPS 240 Hz."
    assert extract(desc).oled is False
    assert extract("OLED monitorral együtt eladó").oled is False
    assert extract("16\" 2.5K OLED 240Hz kijelző").oled is True
