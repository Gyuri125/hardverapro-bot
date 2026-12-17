"""Új funkciók és hibajavítások tesztjei."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

import pytest
import requests

from dealradar import cli, notify
from dealradar.benchmarks import Benchmarks, BenchResult
from dealradar.config import (
    Config,
    MarketCompare,
    Profile,
    ProfileSpecs,
    Settings,
    VisionConfig,
    Watch,
    WatchedFilters,
)
from dealradar.models import Hit, Listing, Specs
from dealradar.parse import enrich, parse_detail_page, parse_negative_rating
from dealradar.rules import best_hit, score
from dealradar.specs import extract, strip_boilerplate
from dealradar.state import MarketPriceHistory, SeenState
from dealradar.vision import VisionClient, VisionResult, parse_response


# --------------------------------------------------------------------------
#  specs: képernyő, billentyűzet, hibák, TGP/VRAM, boilerplate
# --------------------------------------------------------------------------


def test_screen_size_new_formats():
    assert extract("Dell Precision 5570 - 15,6 FHD+ i7-12800H").screen_inch == 15.6
    assert extract("Hp Victus 16,1 colos gamer laptop").screen_inch == 16.1
    assert extract("Asus TUF Gaming FA507NV-LP061 gamer laptop").screen_inch == 15.6
    assert extract("Asus TUF FA607NUG laptop").screen_inch == 16.0
    assert extract("MSI Katana 15HX i7-14650HX RTX 5060 2K165Hz").screen_inch == 15.0
    assert extract("Dell 14 Latitude 7450 Touch 2in1 Ultra5 135U").screen_inch == 14.0
    assert extract("Új Lenovo 14 Yoga Slim7 WUXGA OLED Ultra7 155H").screen_inch == 14.0
    assert extract("ÚJ DELL Alienware 16 Aurora Ultra 7 240H RTX 5060").screen_inch == 16.0


def test_refresh_storage_ram_and_warranty_edge_cases():
    specs = extract(
        "FULLBOX! MSI Cyborg A13 - 15.6\" iPS 2K165Hz / RTX 4060-8 / i7-13620, 16DD5 / 1T SSD 2027-06gar"
    )
    assert specs.refresh_hz == 165
    assert specs.ram_gb == 16
    assert specs.memory_gen == 5
    assert specs.storage_gb == 1024
    assert specs.gpu_vram_gb == 8
    assert "garancia 2027.06-ig" in specs.notes


def test_keyboard_hun_and_new_markers():
    assert extract("Lenovo Legion 5 RTX 4060 HUN").keyboard == "hu"
    assert extract("Asus TUF F16 RTX 4050 magyar vbill gar").keyboard == "hu"
    assert extract("Dell XPS 15 EU kiosztás RTX 4060").keyboard == "foreign"
    assert extract("Lenovo LOQ 15 QWERTY billentyűzet RTX 4060").keyboard == "foreign"


def test_defects_and_negations():
    assert any("karcos" in n.lower() for n in extract("A fedlap enyhén karcos.").notes)
    assert any("beégés" in n.lower() for n in extract("OLED kijelzőn enyhe beégés látszik.").notes)
    assert any("pixelhiba" in n.lower() for n in extract("Egy apró pixelhiba a sarokban.").notes)
    # Tagadott vagy -mentes alakok ne kerüljenek be hibaként
    clean = extract("Karcmentes, sérülésmentes, beégésmentes gyönyörű állapot, nem foltos.")
    assert not any(
        w in " ".join(clean.notes).lower() for w in ("karc", "sérül", "beégés", "folt")
    )


def test_boilerplate_and_negated_oled():
    title = "Dell Precision 7670 FHD+ IPS i7-12600HX 16GB DDR5"
    desc = (
        "Szép állapotú munkaállomás, nem OLED kijelzős, 512GB SSD.\n\n"
        "További gépeink készletről:\n"
        "Asus Zenbook OLED, Lenovo Legion RTX 4090, MacBook Pro 16"
    )
    assert "További gépeink" not in strip_boilerplate(desc)
    specs = extract(f"{title} {desc}", title)
    assert specs.oled is False

    listing = Listing(uadid="1", title=title, url="https://x", price=330_000, description=desc)
    listing.specs = specs
    oled_profile = Profile(
        name="OLED",
        all_keywords=["oled"],
        min_price=100_000,
        max_price=450_000,
    )
    assert score(listing, oled_profile, MarketCompare(enabled=False), None) is None


def test_gpu_vram_tgp_and_low_tgp_scoring():
    high = extract("Lenovo LOQ 15IAX9 (12600HX, RTX4060 8GB 115W, 16GB DDR5, 1TB SSD)")
    assert high.gpu_vram_gb == 8
    assert high.gpu_tgp_w == 115
    assert high.low_tgp_model is False

    # A 230W-os töltő ne legyen GPU TGP!
    charger = extract("Lenovo Legion 5 RTX 4060 8GB, 230W töltővel, 16GB RAM")
    assert charger.gpu_tgp_w is None

    low = extract("MSI Cyborg 15 A13V i7-13620H RTX 4060 8GB 16GB DDR5 1TB SSD")
    assert low.low_tgp_model is True

    profile = Profile(
        name="RTX 4060",
        min_price=100_000,
        max_price=450_000,
        deal_price=350_000,
        specs=ProfileSpecs(gpu_any=["4060"]),
    )
    l_high = Listing(uadid="1", title="LOQ", url="https://x/1", price=330_000, specs=high)
    l_low = Listing(uadid="2", title="Cyborg", url="https://x/2", price=330_000, specs=low)
    hit_high = score(l_high, profile, MarketCompare(enabled=False), None)
    hit_low = score(l_low, profile, MarketCompare(enabled=False), None)
    assert hit_high is not None and hit_low is not None
    assert hit_high.score > hit_low.score


# --------------------------------------------------------------------------
#  parse: negatív értékelés
# --------------------------------------------------------------------------


def test_parse_negative_rating():
    assert parse_negative_rating("18 pozitív, 2 negatív értékelés") == 2
    assert parse_negative_rating("+50 / -3") == 3
    assert parse_negative_rating("18 pozitív értékelés") == 0

    html = """
    <div class="uad-time-location">
      <span>18 pozitív, 1 negatív értékelés</span>
    </div>
    """
    detail = parse_detail_page(html)
    assert detail["seller_negative"] == 1
    listing = Listing(uadid="1", title="T", url="https://x")
    enrich(listing, detail)
    assert listing.seller_negative == 1


# --------------------------------------------------------------------------
#  vision: header auth, generationConfig, sticker & condition_note, +3 pont
# --------------------------------------------------------------------------


def test_gemini_uses_header_not_query_param(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-secret-key")
    seen_calls: list[tuple[str, dict, dict]] = []

    class RecordingSession:
        def get(self, url, timeout=None, headers=None):
            seen_calls.append(("GET", {"url": url, "headers": headers or {}}, {}))

            class Resp:
                status_code = 200
                content = b"\xff\xd8\xff\xe0jpg"
                headers = {"Content-Type": "image/jpeg"}
                text = ""

            return Resp()

        def post(self, url, json=None, headers=None, timeout=None):
            seen_calls.append(("POST", {"url": url, "headers": headers or {}}, json or {}))

            class Resp:
                status_code = 200
                text = "{}"

                def json(self):
                    return {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": (
                                                '{"layout":"hu","confidence":0.95,'
                                                '"sticker":true,"condition_note":"szép, dobozos",'
                                                '"evidence":"matricás ékezetek"}'
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    }

            return Resp()

    client = VisionClient(
        VisionConfig(provider="gemini", model="gemini-3.8-flash", api_key_env="GEMINI_API_KEY"),
        session=RecordingSession(),
    )
    ok, _ = client.check_model()
    assert ok is True
    assert "AIza-secret-key" not in seen_calls[0][1]["url"]
    assert seen_calls[0][1]["headers"].get("x-goog-api-key") == "AIza-secret-key"

    result = client.analyze(["https://img/1.jpg"])
    assert result is not None
    assert result.layout == "hu"
    assert result.sticker is True
    assert result.condition_note == "szép, dobozos"

    post_call = [c for c in seen_calls if c[0] == "POST"][0]
    assert "AIza-secret-key" not in post_call[1]["url"]
    assert post_call[1]["headers"].get("x-goog-api-key") == "AIza-secret-key"
    assert post_call[2]["generationConfig"]["temperature"] == 0
    assert post_call[2]["generationConfig"]["responseMimeType"] == "application/json"


def test_parse_response_extended_fields():
    res = parse_response(
        '{"layout":"hu","confidence":0.9,"sticker":true,"condition_note":"karcos fedlap","evidence":"ok"}'
    )
    assert res is not None
    assert res.sticker is True
    assert res.condition_note == "karcos fedlap"


def test_refine_keyboards_adds_score_bonus_sticker_and_note(monkeypatch, tmp_path):
    class Stub:
        def analyze(self, urls):
            return VisionResult("hu", 0.92, "í és ű", sticker=True, condition_note="szép állapot")

    monkeypatch.setattr(cli, "build_client", lambda cfg: Stub())
    listing = Listing(uadid="1", title="Laptop", url="https://x", price=300_000, images=["https://a/1.jpg"])
    hit = Hit(listing=listing, profile="p", score=70)
    cfg = Config(settings=Settings(state_file=str(tmp_path / "seen.json")), vision=VisionConfig(enabled="on"))

    kept, excluded = cli.refine_keyboards(cfg, [hit])
    assert len(kept) == 1 and not excluded
    assert hit.score == 73
    assert hit.listing.specs.keyboard_note == "matricás"
    assert any("fotó: szép állapot" in n for n in hit.listing.specs.notes)


# --------------------------------------------------------------------------
#  state: excluded nem kerül napi összefoglalóba, watched árcsökkenés, piaci medián
# --------------------------------------------------------------------------


def test_excluded_hits_are_skipped_in_daily_summary(monkeypatch, tmp_path):
    state = SeenState(tmp_path / "seen.json")
    hit_ok = Hit(
        listing=Listing(uadid="1", title="Jó gép", url="https://x/1", price=300_000),
        profile="p",
        score=80,
    )
    hit_excl = Hit(
        listing=Listing(uadid="2", title="Külföldi gép", url="https://x/2", price=280_000),
        profile="p",
        score=95,
    )
    state.mark(hit_ok)
    state.mark(hit_excl, excluded=True)

    captured: list[list[dict]] = []
    monkeypatch.setattr(cli, "send_summary", lambda wh, day, items, dry_run=False: captured.append(items) or len(items))

    cfg = Config(settings=Settings(daily_summary=True, daily_summary_hour=0))
    cli.maybe_send_summary(cfg, state, "https://discord.com/api/webhooks/1/a", dry_run=False)
    assert len(captured) == 1
    assert [i["title"] for i in captured[0]] == ["Jó gép"]


def test_watched_price_drop_tracking(tmp_path):
    path = tmp_path / "seen.json"
    state = SeenState(path)
    state.record_watched("99", 400_000, 45, "Lenovo Legion")
    state.save()

    reloaded = SeenState(path)
    reloaded.load()
    assert reloaded.watched_price_drop("99", 340_000, 10) == (400_000, 15.0)
    assert reloaded.watched_price_drop("99", 380_000, 10) is None

    # Markolás után kikerül a watched-ből
    reloaded.mark(
        Hit(listing=Listing(uadid="99", title="Lenovo Legion", url="https://x", price=340_000), profile="p", score=70)
    )
    assert "99" not in reloaded.watched


def test_market_price_history_persists_medians(tmp_path):
    path = tmp_path / "market_prices.json"
    hist = MarketPriceHistory(path)
    for i in range(10):
        hist.observe(str(i), "rtx 4060", 300_000 + i * 10_000)
    hist.save()

    again = MarketPriceHistory(path)
    again.load()
    medians = again.medians(min_samples=10)
    assert medians["rtx 4060"] == 345_000


def test_benchmark_persistent_cache(tmp_path):
    cache_path = tmp_path / "benchmarks_cache.json"

    class CountingFetcher:
        def __init__(self):
            self.calls = 0

        def get(self, url, use_cache=False):
            self.calls += 1
            return "<h1>Intel Core i7-14700HX</h1>Average CPU Mark: 36,314"

    f1 = CountingFetcher()
    b1 = Benchmarks(f1, cache_path=cache_path)
    r1 = b1.cpu("i7-14700HX")
    assert r1 is not None and r1.score == 36314
    assert f1.calls == 1
    b1.save_cache()

    f2 = CountingFetcher()
    b2 = Benchmarks(f2, cache_path=cache_path)
    r2 = b2.cpu("i7-14700HX")
    assert r2 is not None and r2.score == 36314
    assert f2.calls == 0


# --------------------------------------------------------------------------
#  cli: okos lapozás, watch-izoláció, fail-fast webhook
# --------------------------------------------------------------------------


def test_collect_skips_promoted_page_budget(monkeypatch):
    pages_fetched: list[str] = []

    class DummyFetcher:
        def get(self, url, use_cache=False):
            pages_fetched.append(url)
            return url

    def fake_parse(html, url=""):
        if "offset=100" in html:
            return [Listing(uadid=f"o{i}", title="Organic", url=f"https://x/o{i}", promoted=False) for i in range(30)]
        return [Listing(uadid=f"p{i}", title="Promoted", url=f"https://x/p{i}", promoted=True) for i in range(30)]

    monkeypatch.setattr(cli, "parse_list_page", fake_parse)
    cfg = Config(
        watches=[Watch(name="W", url="https://hardverapro.hu/aprok/notebook/index.html", max_pages=1, filters=WatchedFilters(exclude_promoted=True))]
    )
    items = cli.collect(cfg, DummyFetcher(), cache=False)
    # 1. oldal 100% promótált -> nem fogyasztja el az organikus keretet, letölti a 2. oldalt is
    assert len(pages_fetched) == 2
    assert any(x.uadid == "o0" and x.watch_name == "W" for x in items)


def test_prepare_respects_watch_scoped_filters():
    w1 = Watch(name="Cheap", url="https://x/1", filters=WatchedFilters(max_price=200_000))
    w2 = Watch(name="Expensive", url="https://x/2", filters=WatchedFilters(min_price=300_000, max_price=500_000))
    cfg = Config(settings=Settings(deep_scan=False), watches=[w1, w2])

    # A "Cheap" figyelőből jött 400k-s gép NE csússzon át az "Expensive" szűrőjén!
    l_from_w1 = Listing(uadid="1", title="Laptop", url="https://x/a", price=400_000, watch_name="Cheap")
    l_from_w2 = Listing(uadid="2", title="Laptop", url="https://x/b", price=400_000, watch_name="Expensive")
    result = cli.prepare(cfg, None, [l_from_w1, l_from_w2], cache=False)
    assert [x.uadid for x in result] == ["2"]


def test_run_fails_fast_without_webhook(monkeypatch, tmp_path):
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        """
watches:
  - name: W
    url: https://hardverapro.hu/aprok/notebook/index.html
profiles:
  - name: P
    any_keywords: [rtx]
""",
        encoding="utf-8",
    )
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(cli, "load_dotenv", lambda: False)
    called = {"collect": False}
    monkeypatch.setattr(cli, "collect", lambda *a, **kw: called.__setitem__("collect", True) or [])

    args = argparse.Namespace(
        config=str(cfg_path),
        dry_run=False,
        cache=False,
        max_pages=1,
        watch=None,
        show_all=False,
        self_check=False,
        test_webhook=False,
        verbose=False,
    )
    with pytest.raises(cli.ConfigError):
        cli.run(args)
    assert called["collect"] is False


# --------------------------------------------------------------------------
#  notify: thumbnail, 3-oszlopos rács, TGP, negatív értékelés, hálózati retry
# --------------------------------------------------------------------------


def test_embed_thumbnail_tgp_negative_seller_and_grid():
    listing = Listing(
        uadid="1",
        title="MSI Cyborg 15 RTX 4060 8GB 45W",
        url="https://hardverapro.hu/apro/teszt/friss.html",
        price=320_000,
        seller="Teszt",
        seller_rating=10,
        seller_negative=2,
        images=["https://cdn.rios.hu/dl/uad/1/photo.jpg"],
    )
    listing.specs = extract("MSI Cyborg 15 15.6\" 144Hz 100% sRGB RTX 4060 8GB 45W")
    hit = Hit(
        listing=listing,
        profile="p",
        score=75,
        gamut_delta_pct=61.0,
        reference_srgb=62,
        gpu_bench=BenchResult("GeForce RTX 4060 Laptop GPU", 17306, "https://gpu", "gpu"),
    )
    embed = notify.build_embed(hit)
    assert embed["thumbnail"] == {"url": "https://cdn.rios.hu/dl/uad/1/photo.jpg"}

    fields = {f["name"]: f for f in embed["fields"]}
    assert fields["Kijelző"]["inline"] is False
    assert "sRGB-dhez képest" in fields["Kijelző"]["value"]
    assert "8 GB" in fields["Videokártya"]["value"]
    assert "45W" in fields["Videokártya"]["value"]
    assert "alacsony TGP" in fields["Videokártya"]["value"]
    assert "2 negatív értékelés" in fields["Eladó"]["value"]


def test_post_handles_request_exception(monkeypatch):
    monkeypatch.setattr(notify.time, "sleep", lambda _: None)

    class BrokenSession:
        def __init__(self):
            self.calls = 0

        def post(self, *args, **kwargs):
            self.calls += 1
            raise requests.Timeout("timed out")

    session = BrokenSession()
    with pytest.raises(RuntimeError, match="Discord hálózati hiba"):
        notify._post(session, "https://discord.com/api/webhooks/1/a", {"embeds": []})
    assert session.calls == 3


def test_fetcher_503_backoff_and_no_trailing_sleep(monkeypatch):
    from dealradar import fetch

    sleeps: list[float] = []
    monkeypatch.setattr(fetch.time, "sleep", lambda s: sleeps.append(s))

    class Resp:
        def __init__(self, code, text="ok"):
            self.status_code = code
            self.headers = {}
            self.encoding = "utf-8"
            self.text = text

    # 3x 503 után 4. próbára sikerül
    codes = iter([503, 503, 503, 200])
    f = fetch.Fetcher("ua", delay=0, retries=4)
    monkeypatch.setattr(f.session, "get", lambda url, timeout=None: Resp(next(codes), "<html>ok</html>"))
    assert f.get("https://hardverapro.hu/test") == "<html>ok</html>"
    assert sleeps == [4.0, 8.0, 16.0]

    # Ha mind a 3 próba 503, az utolsó után NE aludjon feleslegesen
    sleeps.clear()
    f2 = fetch.Fetcher("ua", delay=0, retries=3)
    monkeypatch.setattr(f2.session, "get", lambda url, timeout=None: Resp(503))
    with pytest.raises(fetch.FetchError, match="HTTP 503"):
        f2.get("https://hardverapro.hu/test")
    assert sleeps == [4.0, 8.0]
