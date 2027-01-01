"""Ár/érték mutató, garancia típus, CPU TDP és port-kinyerés tesztek."""

from __future__ import annotations

from dealradar.benchmarks import BenchResult
from dealradar.models import Hit, Listing
from dealradar.notify import build_embed
from dealradar.specs import extract


def test_warranty_type_detection():
    s_factory = extract("Lenovo LOQ 15, 2 év gyári garancia, számla")
    assert s_factory.warranty is True
    assert s_factory.warranty_type == "gyári"
    assert "gyári garancia" in s_factory.details()

    s_premium = extract("ThinkPad P16, Premium Care 2028-ig garancia")
    assert s_premium.warranty is True
    assert s_premium.warranty_type == "gyári"

    s_alza = extract("ASUS TUF A16, garancia 2028.05 Alza")
    assert s_alza.warranty is True
    assert s_alza.warranty_type == "gyári"

    s_shop = extract("Dell Latitude 5540, 12 hó bolti garancia")
    assert s_shop.warranty is True
    assert s_shop.warranty_type == "bolti"
    assert "bolti garancia" in s_shop.details()

    s_neg = extract("6 hónap bolti gari, nem gyári garanciás")
    assert s_neg.warranty is True
    assert s_neg.warranty_type == "bolti"

    s_plain = extract("Laptop, garancia 2028-ig")
    assert s_plain.warranty is True
    assert s_plain.warranty_type is None
    assert "garanciás" in s_plain.details()

    s_none = extract("Laptop, garancia nélkül")
    assert s_none.warranty is False
    assert s_none.warranty_type is None


def test_cpu_tdp_extraction_avoids_charger_and_gpu_tgp():
    s1 = extract("i7-13700H 45W TDP, RTX 4060 115W TGP, 230W töltővel")
    assert s1.cpu_tdp_w == 45
    assert s1.gpu_tgp_w == 115

    s2 = extract("Ryzen 7 7840HS TDP: 54W, 16GB DDR5")
    assert s2.cpu_tdp_w == 54

    s3 = extract("Lenovo Legion 5 RTX 4060 140W, 230W töltővel")
    assert s3.cpu_tdp_w is None


def test_ports_extraction_and_negations():
    text = (
        "Csatlakozók: Thunderbolt 4, USB4, USB-C Power Delivery, "
        "2x USB-A 3.2, RJ45 Gigabit LAN, HDMI 2.1, DisplayPort, SD kártyaolvasó"
    )
    specs = extract(text)
    assert "Thunderbolt 4" in specs.ports
    assert "USB4" in specs.ports
    assert "USB-C (PD)" in specs.ports
    assert "USB-A" in specs.ports
    assert "RJ45" in specs.ports
    assert "HDMI 2.1" in specs.ports
    assert "DisplayPort" in specs.ports
    assert "SD olvasó" in specs.ports

    # "USB 3.2 Type-C" ne legyen tévesen USB-A!
    only_usbc = extract("Portok: 2x USB 3.2 Type-C, HDMI")
    assert "USB-C" in only_usbc.ports
    assert "USB-A" not in only_usbc.ports

    # Tagadott portokat ne vegye fel
    neg = extract("Nincs RJ45, Thunderbolt nélkül, 1x USB-C")
    assert "USB-C" in neg.ports
    assert "RJ45" not in neg.ports
    assert "Thunderbolt" not in neg.ports


def test_embed_shows_value_per_100k_tdp_ports_and_warranty_type():
    text = (
        "Lenovo Legion 5 16\" OLED RTX 4060 8GB 115W "
        "i7-13700H 14 mag / 20 szál 45W TDP 32GB DDR5 1TB SSD "
        "Thunderbolt 4, USB-C PD, USB-A, RJ45, HDMI 2.1, gyári garancia"
    )
    listing = Listing(uadid="1", title=text, url="https://hardverapro.hu/apro/x/friss.html", price=400_000)
    listing.specs = extract(text)
    hit = Hit(
        listing=listing,
        profile="RTX 5050 / 4060",
        score=90,
        cpu_bench=BenchResult("Intel Core i7-13700H", 28000, "https://cpu", "cpu"),
        gpu_bench=BenchResult("GeForce RTX 4060 Laptop GPU", 17200, "https://gpu", "gpu"),
    )
    embed = build_embed(hit)
    fields = {f["name"]: f["value"] for f in embed["fields"]}

    assert "gyári garancia" in embed["description"]
    assert "45W TDP" in fields["Processzor"]
    assert "Ár/érték" in fields
    assert "CPU: **7 000** / 100e Ft" in fields["Ár/érték"]
    assert "GPU: **4 300** / 100e Ft" in fields["Ár/érték"]
    assert "Portok" in fields
    assert "Thunderbolt 4" in fields["Portok"]
    assert "USB-C (PD)" in fields["Portok"]
    assert "RJ45" in fields["Portok"]
