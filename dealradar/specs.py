"""Hardver-adatok kinyerése a hirdetés szövegéből.

Szándékosan megengedő: ami nem ismerhető fel, az None marad, és a
szűrők ilyenkor nem utasítják el a hirdetést.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .models import Specs

RTX_PRO_RE = re.compile(r"\b(?:nvidia\s+)?rtx\s+pro\s+([1-5]000|500)\b", re.I)
RTX_ADA_RE = re.compile(
    r"\b(?:nvidia\s+)?rtx\s+([1-5][05]00|500)\s*ada(?:\s+generation)?\b", re.I
)
QUADRO_RE = re.compile(
    r"\bquadro\s+(?:(rtx)\s+([345]000)|([tp]\d{3,4}))\b", re.I
)
NVIDIA_T_RE = re.compile(r"\bnvidia\s+(t(?:550|600|1000|1200|2000))\b", re.I)
GPU_RE = re.compile(
    r"\b(?:nvidia\s+)?(?:geforce\s+)?(rtx|gtx|rx|arc)\s*(?:studio\s*)?-?\s*([a-z]?\d{3,4})\b",
    re.I,
)
CPU_CORES_SLASH_RE = re.compile(r"\b\d{1,2}\s*/\s*(\d{1,2})\s*mag\b", re.I)
CPU_CORES_RE = re.compile(r"\b(\d{1,2})\s*(?:-?\s*mag(?:os)?|c)\b", re.I)
CPU_THREADS_RE = re.compile(r"\b(\d{1,2})\s*(?:sz[áa]l(?:as)?|threads?|t)\b", re.I)
CPU_CT_PAIR_RE = re.compile(r"\b(\d{1,2})\s*c\s*/\s*(\d{1,2})\s*t\b", re.I)
CPU_ULTRA_RE = re.compile(r"\bcore\s*ultra\s*([579])[\s-]*(\d{3}[a-z]{0,2})\b", re.I)
# "Intel 7 240H" / "Ultra 7 240H" (a "Core" szó elhagyva)
CPU_ULTRA_SHORT_RE = re.compile(
    r"\b(?:intel\s+|core\s*)?ultra\s*([579])[\s-]*(\d{3}[a-z]{0,2})\b", re.I
)
CPU_INTEL_NUM_RE = re.compile(r"\bintel\s+([579])\s+(\d{3}[a-z]{0,2})\b", re.I)
# "Intel Core 7 240H" (Series 2, nem Ultra)
CPU_CORE_RE = re.compile(r"\bcore\s+([579])\s+(\d{3}[a-z]{0,2})\b", re.I)
# Csupasz típusszám: "12600HX", "1135G7", "12700H" (márkanév nélkül)
CPU_BARE_MODEL_RE = re.compile(r"\b(1[0-4]\d{3})(HX|HK|H|P|U|G\d)\b", re.I)
CPU_INTEL_RE = re.compile(
    r"\b(?:intel\s+)?core\s+([iI][3579])[-\s]?\(?(\d{4,5}[a-z]{0,3}\d{0,2})\b", re.I
)
CPU_INTEL_BARE_RE = re.compile(r"\b([iI][3579])[-\s]?\(?(\d{4,5}[a-zA-Z]{0,3}\d{0,2})\b")
CPU_RYZEN_RE = re.compile(r"\bryzen\s?([3579])\s+\(?(\d{3,4}[a-z]{0,3})\b", re.I)
# Rövidítés: "R7 5800H", "R5 5600H"
CPU_RYZEN_SHORT_RE = re.compile(r"\bR([3579])\s?[- ]?(\d{4}[A-Za-z]{0,3})\b")
CPU_RYZEN_AI_RE = re.compile(r"\bryzen\s+ai\s+([3579])\s+(hx\s+)?(\d{3}[a-z]{0,2})\b", re.I)

RAM_CTX_RE = re.compile(r"(\d{1,3})\s*GB\s*(?:DDR\d?|RAM)\b", re.I)
RAM_LABEL_RE = re.compile(r"\bRAM\b[^0-9]{0,12}(\d{1,3})\s*GB", re.I)

STORAGE_CTX_RE = re.compile(r"(\d{1,4})\s*(GB|TB)\b[^0-9]{0,10}(?:NVMe|SSD|M\.2|PCIe)", re.I)
STORAGE_LABEL_RE = re.compile(r"(?:NVMe|SSD|M\.2|PCIe)[^0-9]{0,10}(\d{1,4})\s*(GB|TB)\b", re.I)
TB_RE = re.compile(r"\b(\d{1,2})\s*TB\b", re.I)
GB_TOKEN_RE = re.compile(r"\b(\d{1,4})\s*(GB|TB)\b", re.I)

HZ_RE = re.compile(r"(?<![\d.])(\d{2,3})\s*Hz\b", re.I)
MEMORY_RE = re.compile(r"\b(?:lp)?ddr\s?([345])(?:x)?\b", re.I)
# Rövidített írásmód: "16G D5", "32G D4", "16DD5"
MEMORY_SHORT_RE = re.compile(r"\b\d{1,3}\s*(?:g\s*d|dd)([45])\b", re.I)
NITS_RE = re.compile(r"\b(\d{3,4})\s*(?:nit|nits|cd/m2|cd/m²)\b", re.I)
HDR_NITS_RE = re.compile(r"\bhdr\s*(\d{3,4})\b", re.I)
GAMUT_RE = re.compile(r"\b(\d{2,3})\s*%\s*(srgb|dci-?p3|adobe\s*rgb|ntsc)\b", re.I)
RAM_D5_RE = re.compile(r"\b(\d{1,3})\s*(?:g\s*d|dd|ddr)[45]\b", re.I)
WARRANTY_DATE_RE = re.compile(r"garanci\w*[^.\n]{0,40}?(20\d{2})[.\-/](\d{1,2})", re.I)
WARRANTY_YEAR_RE = re.compile(r"garanci\w*[^.\n]{0,30}?(20\d{2})\s*-?\s*ig\b", re.I)
WARRANTY_DATE_BEFORE_RE = re.compile(
    r"\b(20\d{2})[.\-/](\d{1,2})\s*(?:-?\s*ig\s*)?(?:garanci\w*|gari\b|gar\b)", re.I
)
WARRANTY_YEAR_BEFORE_RE = re.compile(
    r"\b(20\d{2})\s*-?\s*ig\s*(?:garanci\w*|gari\b|gar\b)", re.I
)
BATTERY_RE = re.compile(
    r"(?:akku|akkumul[áa]tor|battery)[^.\n]{0,30}?(\d{2,3}(?:[.,]\d)?)\s*%", re.I
)
DEFECT_RE = re.compile(
    r"[^.\n]{0,60}(horpad|karc(?:os|ok|ol|\b)|kop[áa]s|folt|reped|s[ée]r[üu]l|"
    r"pixel\s*hib|be[ée]g[ée]s|zsan[ée]r)[^.\n]{0,60}",
    re.I,
)
GPU_VRAM_GDDR_RE = re.compile(r"\b(\d{1,2})\s*GB\s*GDDR\d\w*\b", re.I)
GPU_VRAM_CTX_RE = re.compile(
    r"\b(?:rtx|gtx|rx)\s*(?:studio\s*|pro\s*)?-?\s*[a-z]?\d{3,4}\s*(?:ti|super|ada)?\s*"
    r"(?:[\(\-\s/]+)(\d{1,2})\s*(?:g(?:b)?\b|(?=\s|/|$))",
    re.I,
)
GPU_TGP_EXPLICIT_RE = re.compile(
    r"(?:\btgp\b[^0-9\n]{0,12}(\d{2,3})\s*w\b|\b(\d{2,3})\s*w\s*\btgp\b)", re.I
)
GPU_TGP_NEAR_RE = re.compile(
    r"\b(?:rtx|gtx|rx)\s*(?:studio\s*)?-?\s*[a-z]?\d{3,4}[^.\n]{0,30}?\b(\d{2,3})\s*w\b",
    re.I,
)
CPU_TDP_RE = re.compile(
    r"(?:\btdp\b[^0-9\n]{0,12}(\d{2,3})\s*w\b|\b(\d{2,3})\s*w\s*\btdp\b)", re.I
)
FACTORY_WARRANTY_RE = re.compile(
    r"\b(?:gyari|gyartoi|hivatalos)\s+(?:garanci|gari|jotallas)|"
    r"\b(?:garanci|gari|jotallas)\w*[^.,;\n]{0,20}\b(?:gyari|gyartoi|hivatalos)\b|"
    r"\b(?:premium\s+care|pro\s*support|on-?site\s+(?:garanci|gari)|"
    r"alza|media\s*markt|mediamarkt|euronics|ipon|pcx|aqua|emag|notebook\.hu|bestbyte)\b"
)
SHOP_WARRANTY_RE = re.compile(
    r"\b(?:bolti|uzleti|sajat|uzletunk|ceges)\s+(?:garanci|gari|jotallas)|"
    r"\b(?:garanci|gari|jotallas)\w*\s*[:\-]?\s*(?:bolti|uzleti|sajat|ceges)\b"
)
_THUNDERBOLT_RE = re.compile(r"\b(?:thunderbolt|tb)\s*([345])\b|\bthunderbolt\b")
_USB4_RE = re.compile(r"\busb\s*-?\s*4(?:\.0)?\b")
_USBC_RE = re.compile(r"\busb\s*-?\s*c\b|\btype\s*-?\s*c\b")
_USBA_RE = re.compile(
    r"\busb\s*-?\s*a\b|\busb\s*(?:3\.[012]|3\.x|2\.0)(?!\s*(?:type\s*-?\s*c|-?\s*c\b|gen\s*\d\s*(?:type\s*-?\s*c|-?\s*c\b)))"
)
_RJ45_RE = re.compile(
    r"\brj\s*-?\s*45\b|\bethernet\b|\bgigabit\s+lan\b|\blan\s+(?:port|csatlakozo)\b"
)
_HDMI_RE = re.compile(r"\bhdmi(?:\s*(2\.[01]))?\b")
_DP_RE = re.compile(r"\bdisplay\s*port\b|\bmini\s*-?\s*dp\b")
_SD_RE = re.compile(
    r"\b(?:micro\s*)?sd\s*(?:kartya)?\s*olvaso\b|\bsd\s+card\b|\bcard\s*reader\b"
)
LOW_TGP_CHASSIS_RE = re.compile(
    r"\bmsi\s+(?:\d{2}\s+)?(?:thin|cyborg|gf63)\b|"
    r"\b(?:thin\s+gf63|thin\s+15|thin\s+a15|cyborg\s+14|cyborg\s+15|cyborg\s+a1[345])\b",
    re.I,
)
BOILERPLATE_RE = re.compile(
    r"(?im)^\s*(?:tov[áa]bbi\s+(?:hirdet[ée]se|g[ée]pe|term[ée]ke|aj[áa]nlata|laptop)|"
    r"egy[ée]b\s+(?:hirdet[ée]se|g[ée]pe|term[ée]ke|laptop)|"
    r"k[íi]n[áa]latunk(?:ban)?\b|k[ée]szlet[üu]nk(?:[öo]n|ben)?\b|"
    r"hasonl[óo]\s+g[ée]pe|n[ée]zd\s+meg\s+a\s+t[öo]bbi)"
)

_INTEL_YEAR = {6: 2016, 7: 2017, 8: 2018, 9: 2019, 10: 2020, 11: 2021, 12: 2022, 13: 2023, 14: 2024}
_AMD_SERIES_YEAR = {3000: 2020, 4000: 2020, 5000: 2021, 6000: 2022, 7000: 2023, 8000: 2024}
_AMD_SHORT_YEAR = {4: 2020, 5: 2021, 7: 2023, 2: 2024, 3: 2025}

# A hirdetésekben gyakori ® ™ © jelek széttörik a mintákat ("Core™ i5-1240P")
_TRADEMARK_RE = re.compile(r"[®™©]")

# Integrált grafikák
IRIS_RE = re.compile(r"\biris\s*xe\b", re.I)
UHD_RE = re.compile(r"\b(?:intel\s+)?uhd\s+graphics\b", re.I)
RADEON_IGPU_RE = re.compile(r"\bradeon\s+(\d{3}m)\b", re.I)
SCREEN_RE = re.compile(
    r"(?<!\d)(\d{1,2}(?:[.,]\d)?)\s*(?:\"|”|''|'(?=\s|$)|inch\b|hüvelyk(?:es)?\b|col(?:os)?\b|-os\b)",
    re.I,
)
# Csupasz képernyőméret kijelző-kontextusban: "15,6 FHD+", "16 2.5K", "15.6 IPS"
SCREEN_DISPLAY_CTX_RE = re.compile(
    r"(?<!\d)(1[2-7](?:[.,]\d)?)\s+(?:fhd\+?|full\s*hd|qhd\+?|wqhd|wuxga|wqxga|"
    r"uhd|4k|2\.5k|2k|3k|ips|oled|mini[- ]?led|touch|érintő|kijelz)",
    re.I,
)

# Modellszámból kiolvasható méret: 15ACH6H, 16IRH8, 15ARH7 (Lenovo-jelölés).
# A kódban kell lennie számjegynek, különben a "16GB" is méretnek látszana.
MODEL_CODE_SIZE_RE = re.compile(r"\b(1[2-7])[A-Z]{2,}\d[A-Z]{0,2}\b", re.I)
# ASUS TUF modellkódok: FA507 / FX507 (15.6"), FA607 / FX607 (16"), FA707 / FX707 (17.3")
ASUS_TUF_SIZE_RE = re.compile(r"\b(?:FA|FX)([567])0\d[A-Z0-9]{0,3}\b", re.I)
# ASUS/ROG jelölés: F15, G15, A15, K15 (a betű és a szám egybe, vagy kötőjellel)
MODEL_LETTER_SIZE_RE = re.compile(r"\b[AFGKM]-?(1[2-7])\b", re.I)
# Családnév + méret: "Zenbook 14", "IdeaPad 5 15", "MacBook Air 13", "Katana 15HX"
_FAMILIES = (
    r"zenbook|vivobook|swift|aspire|ideapad|thinkbook|thinkpad|yoga|pavilion|victus|"
    r"macbook air|macbook pro|legion|loq|katana|cyborg|modern|prestige|stealth|raider|"
    r"zephyrus|strix|tuf|nitro|omen|envy|spectre|surface laptop|gram|expertbook|"
    r"probook|elitebook|zbook|firefly|fury|precision|latitude|vostro|inspiron|xps|"
    r"alienware|predator|helios|bravo|pulse|crosshair|vector|titan|thin|aorus|aero|"
    r"blade|gigabyte|rog|workstation"
)
# Üzleti / workstation modellkódokból méret (csak a címben!)
DELL_PRECISION_SIZE_RE = re.compile(r"\bprecision\s+(?:m)?([357])([4567])\d{2}\b", re.I)
DELL_LATITUDE_SIZE_RE = re.compile(r"\blatitude\s+([3579])([3456])\d{2}\b", re.I)
THINKPAD_SIZE_RE = re.compile(r"\b(?:thinkpad\s+)?(p1[34567]|t1[456]|l1[3456]|e1[456]|x13)[svge]?\b", re.I)
THINKPAD_P1_RE = re.compile(r"\bthinkpad\s+p1\b(?!\d)", re.I)
HP_BIZ_SIZE_RE = re.compile(r"\b(?:elitebook|probook)\s+(?:x360\s+)?(?:4|6|8|10)([3456])[05]\b", re.I)
ZBOOK_SIZE_RE = re.compile(
    r"\bzbook\s+(?:firefly|fury|studio|power)(?:\s+g\d{1,2})?\s+(1[4567])\b", re.I
)
FAMILY_SIZE_RE = re.compile(
    rf"\b(?:{_FAMILIES})\b(?:\s+(?:[a-z]{{1,8}}|\d{{1,2}})){{0,2}}\s+(1[2-7])(?:hx|hs|h|x)?\b",
    re.I,
)
# Márka + méret + család: "Dell 14 Latitude 7450", "Lenovo 14 Yoga Slim7", "MSI 15 Cyborg"
BRAND_SIZE_RE = re.compile(
    rf"\b(?:dell|lenovo|msi|hp|asus|acer|gigabyte|razer|samsung|lg|huawei)\s+"
    rf"(1[2-7](?:[.,]\d)?)\s+(?:{_FAMILIES})\b",
    re.I,
)

OLED_RE = re.compile(r"\boled\b", re.I)

# "külföldi / német / US billentyűzet" – ezt ki kell szűrni, ha magyar kell
FOREIGN_KB_RE = re.compile(
    r"(kulfoldi billentyu|nem magyar billentyu|nemet billentyu|us billentyu|"
    r"uk billentyu|angol billentyu|amerikai billentyu|amerikai kiosztas|"
    r"usa billentyu|eu billentyu|svajci billentyu|us layout|uk layout|english keyboard|"
    r"\b(?:angol|nemet|francia|olasz|spanyol|orosz|ukran|uk|us|de|eu|nordic|svajci|amerikai|usa)\s+(?:kiosztas|bill\.?\b)|"
    r"\bqwerty\b|"
    r"billentyuzet\s*[:\-]\s*(?:angol|nemet|us|uk|eu|nordic|svajci|francia|olasz|spanyol|orosz|amerikai)\b|"
    r"kiosztas\s*:\s*(?:us|uk|de|eu|nordic|nemet|angol|kulfoldi))"
)
HU_KB_RE = re.compile(
    r"(magyar billentyu|magyar kiosztas|magyar v?bill\.?\b|magyar keyboard|"
    r"hun billentyu|hu billentyu|hu kiosztas|hun kiosztas|"
    r"magyarra lezerezve|magyarra lezerezett|"
    r"\bhungarian keyboard\b|\bhungarian layout\b|\bhun\b)"
)
# "Magyar, háttérvilágításos billentyűzet" – a magyar szó a billentyűzet előtt
HU_NEAR_KB_RE = re.compile(r"\bmagyar\b[^.\n]{0,30}\bbillentyu")
# Önmagában álló "MAGYAR" csak a hirdetés végén jellemző (pl. "... - MAGYAR"),
# és csak a címben: a leírásban a "Windows 11 Pro - Magyar" az operációs rendszerre utal.
HU_BARE_RE = re.compile(r"\bmagyar\b\s*[.!]?\s*$")

# Csak a már felragasztott matrica számít. A "matricázható" / "matrica szett
# hozzá" NEM: az azt jelenti, hogy a billentyűzet idegen, a matrica külön jár.
HU_STICKER_RE = re.compile(r"\b(?:fel)?matricazott\b|\bmatricazva\b")


@dataclass
class KeyboardInfo:
    layout: str | None = None  # "hu" | "foreign" | None
    source: str | None = None  # "text" | "photo"
    note: str | None = None

STORAGE_VALUES = {120, 128, 240, 256, 320, 480, 500, 512, 640, 750, 1000, 1024, 2048, 4096}
RAM_VALUES = {4, 8, 12, 16, 20, 24, 32, 48, 64, 96, 128}


def norm(text: str) -> str:
    """Kisbetűs, ékezet nélküli, egységes szóközű alak."""
    text = text.lower()
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("đ", "d")
    return re.sub(r"\s+", " ", text).strip()


def strip_boilerplate(text: str) -> str:
    """Levágja a bolti hirdetések végén lévő 'további gépeink / kínálatunk' blokkot."""
    if not text:
        return ""
    match = BOILERPLATE_RE.search(text)
    if match and match.start() >= 40:
        return text[: match.start()].rstrip()
    return text


def _has_oled(text: str) -> bool:
    for match in OLED_RE.finditer(text):
        before = norm(text[max(0, match.start() - 18) : match.start()])
        after = norm(text[match.end() : match.end() + 18])
        if re.search(r"\b(nem|nincs|mentes|kulso)\b\s*$", before):
            continue
        if re.match(r"^\s*(?:monitor|tv|teve|televizio)\w*", after):
            continue
        return True
    return False


_VRAM_VALUES = {4, 6, 8, 12, 16, 24}


_VRAM_CTX_VALUES = {4, 6, 8, 12}


def _find_gpu_vram(text: str) -> int | None:
    match = GPU_VRAM_GDDR_RE.search(text)
    if match:
        value = int(match.group(1))
        if value in _VRAM_VALUES:
            return value
    for match in GPU_VRAM_CTX_RE.finditer(text):
        value = int(match.group(1))
        after = norm(text[match.end() : match.end() + 12])
        if re.match(r"^\s*(?:lp)?ddr|^\s*ram\b", after):
            continue
        if value in _VRAM_CTX_VALUES or re.match(r"^\s*(?:vram|gddr)", after):
            return value
    return None


def _find_gpu_tgp(text: str) -> int | None:
    for regex in (GPU_TGP_EXPLICIT_RE, GPU_TGP_NEAR_RE):
        for match in regex.finditer(text):
            raw = match.group(1) or (match.group(2) if match.lastindex and match.lastindex >= 2 else None)
            if not raw:
                continue
            after = norm(text[match.end() : match.end() + 20])
            if re.search(r"^\s*(?:tolto|tap|adapter|akku|wh\b|pd\b)", after):
                continue
            watts = int(raw)
            if 35 <= watts <= 185:
                return watts
    return None


def _is_low_tgp_model(text: str, gpus: list[str], tgp_w: int | None) -> bool:
    if not gpus or not gpus[0].startswith(("rtx", "gtx", "rx")):
        return False
    if tgp_w is not None:
        return tgp_w <= 55
    return bool(LOW_TGP_CHASSIS_RE.search(text))


def _find_gpus(text: str, limit: int = 3) -> list[str]:
    matches: list[tuple[int, int, str]] = []
    used: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in used)

    # 1) Workstation GPU-k először (hogy a "RTX 2000 Ada" / "RTX PRO 2000" ne törjön el)
    for m in RTX_PRO_RE.finditer(text):
        matches.append((m.start(), m.end(), f"rtx pro {m.group(1)}"))
        used.append((m.start(), m.end()))
    for m in RTX_ADA_RE.finditer(text):
        matches.append((m.start(), m.end(), f"rtx {m.group(1)} ada"))
        used.append((m.start(), m.end()))
    for m in QUADRO_RE.finditer(text):
        if m.group(1):
            label = f"quadro rtx {m.group(2)}"
        else:
            label = f"quadro {m.group(3).lower()}"
        matches.append((m.start(), m.end(), label))
        used.append((m.start(), m.end()))
    for m in NVIDIA_T_RE.finditer(text):
        if not _overlaps(m.start(), m.end()):
            matches.append((m.start(), m.end(), f"nvidia {m.group(1).lower()}"))
            used.append((m.start(), m.end()))

    # 2) Általános RTX / GTX / RX / Arc / RTX A-széria
    for m in GPU_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        gpu = f"{m.group(1).lower()} {m.group(2).lower()}"
        matches.append((m.start(), m.end(), gpu))

    matches.sort(key=lambda item: item[0])
    found: list[str] = []
    for _, _, gpu in matches:
        if gpu not in found:
            found.append(gpu)
    found = found[:limit]

    # Integrált grafikák (Iris Xe, UHD, Radeon 780M)
    if not found:
        if IRIS_RE.search(text):
            found.append("iris xe")
        elif UHD_RE.search(text):
            found.append("uhd graphics")
        else:
            match = RADEON_IGPU_RE.search(text)
            if match:
                found.append(f"radeon {match.group(1).lower()}")

    return found


def _find_cpu(text: str) -> str | None:
    """A legkorábban előforduló CPU-jelöltet adja vissza.

    Sorrend helyett pozíció számít: egy bolt-hirdetés leírásában sok gép
    szerepel, és az első említés a hirdetett gép.
    """
    candidates: list[tuple[int, str]] = []

    match = (
        CPU_ULTRA_RE.search(text)
        or CPU_ULTRA_SHORT_RE.search(text)
    )
    if match:
        candidates.append((match.start(), f"ultra {match.group(1)} {match.group(2).upper()}"))

    match = CPU_CORE_RE.search(text)
    if match:
        candidates.append((match.start(), f"core {match.group(1)} {match.group(2).upper()}"))

    match = CPU_INTEL_NUM_RE.search(text)
    if match:
        candidates.append((match.start(), f"core {match.group(1)} {match.group(2).upper()}"))

    match = CPU_RYZEN_AI_RE.search(text)
    if match:
        hx = (match.group(2) or "").strip()
        model = match.group(3).upper()
        label = f"ryzen ai {match.group(1)} {hx + ' ' if hx else ''}{model}".strip()
        candidates.append((match.start(), label))

    match = CPU_INTEL_RE.search(text)
    if match:
        candidates.append((match.start(), f"{match.group(1).lower()}-{match.group(2).upper()}"))

    match = CPU_INTEL_BARE_RE.search(text)
    if match:
        candidates.append((match.start(), f"{match.group(1).lower()}-{match.group(2).upper()}"))

    match = CPU_RYZEN_RE.search(text)
    if match:
        candidates.append((match.start(), f"ryzen {match.group(1)} {match.group(2).upper()}"))

    match = CPU_RYZEN_SHORT_RE.search(text)
    if match:
        candidates.append((match.start(), f"ryzen {match.group(1)} {match.group(2).upper()}"))

    if not candidates:
        match = CPU_BARE_MODEL_RE.search(text)
        if match:
            candidates.append((match.start(), f"{match.group(1)}{match.group(2).upper()}"))

    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]


def _context_ok(text: str, start: int, end: int) -> bool:
    """Kiszűri a 'max 32 GB-ig bővíthető' típusú csapdákat."""
    before = norm(text[max(0, start - 25) : start])
    after = norm(text[end : end + 14])
    if re.search(r"(bovithet|tamogat|max|maximum)[^0-9]{0,12}$", before):
        return False
    if re.search(r"^\s*-?\s*ig\b", after):
        return False
    return True


def _find_ram(text: str, title: str) -> int | None:
    # "16G D5" / "32G D4" – a memória típusa egyértelműsíti
    match = RAM_D5_RE.search(text)
    if match:
        value = int(match.group(1))
        if 4 <= value <= 256:
            return value
    for regex in (RAM_CTX_RE, RAM_LABEL_RE):
        for match in regex.finditer(text):
            if not _context_ok(text, match.start(), match.end()):
                continue
            value = int(match.group(1))
            if 1 <= value <= 256:
                return value
    # tartalék: "16GB / 512GB" típusú címek
    tokens = [
        (int(m.group(1)), m.group(2).upper(), m.start(), m.end())
        for m in GB_TOKEN_RE.finditer(title)
    ]
    tokens = [t for t in tokens if _context_ok(title, t[2], t[3])]
    for value, unit, _, _ in tokens:
        if unit == "GB" and value in RAM_VALUES:
            # ha van mellette nagyobb tároló token, ez a RAM
            if any(u == "TB" or (u == "GB" and v >= 240) for v, u, _, _ in tokens):
                return value
    return None


def _find_storage(text: str, title: str) -> int | None:
    for regex in (STORAGE_CTX_RE, STORAGE_LABEL_RE, TB_RE):
        for match in regex.finditer(text):
            if not _context_ok(text, match.start(), match.end()):
                continue
            value = int(match.group(1))
            unit = match.group(2).upper() if match.lastindex and match.lastindex >= 2 else "TB"
            return value * 1024 if unit == "TB" else value
    # tartalék: címben "32GB 1TB" vagy "16GB/512GB"
    tokens = [
        (int(m.group(1)), m.group(2).upper(), m.start(), m.end())
        for m in GB_TOKEN_RE.finditer(title)
    ]
    tokens = [t for t in tokens if _context_ok(title, t[2], t[3])]
    for value, unit, _, _ in tokens:
        if unit == "TB":
            return value * 1024
    for value, unit, _, _ in tokens:
        if unit == "GB" and value in STORAGE_VALUES and value >= 240:
            return value
    # rövidítés: "512G", "1T", "2T" (csak tárolásra jellemző méretnél)
    for match in re.finditer(r"\b([1248])\s?t\b", title, re.I):
        if _context_ok(title, match.start(), match.end()):
            return int(match.group(1)) * 1024
    for match in re.finditer(r"\b(\d{2,4})\s?g\b", title, re.I):
        value = int(match.group(1))
        if value in STORAGE_VALUES and value >= 240:
            return value
    return None


def _find_cores_threads(text: str) -> tuple[int | None, int | None]:
    cores: int | None = None
    threads: int | None = None

    pair = CPU_CT_PAIR_RE.search(text)
    if pair:
        c, t = int(pair.group(1)), int(pair.group(2))
        if 2 <= c <= 32 and c <= t <= 64:
            return c, t

    slash = CPU_CORES_SLASH_RE.search(text)
    if slash:
        c = int(slash.group(1))
        if 2 <= c <= 32:
            cores = c
    if cores is None:
        m = CPU_CORES_RE.search(text)
        if m:
            c = int(m.group(1))
            if 2 <= c <= 32:
                cores = c

    mt = CPU_THREADS_RE.search(text)
    if mt:
        t = int(mt.group(1))
        if 4 <= t <= 64:
            threads = t

    return cores, threads


def _find_screen(text: str, allow_model_heuristics: bool = True) -> float | None:
    # 1) kifejezett hüvelyk: 15,6", 14 col, 16 colos, 16 hüvelykes, 14"-os
    for match in SCREEN_RE.finditer(text):
        raw = match.group(1).replace(",", ".")
        try:
            value = float(raw)
        except ValueError:  # pragma: no cover
            continue
        if 10.0 <= value <= 20.0:
            return value

    # 1b) csupasz méret kijelző-kontextusban: "15,6 FHD+", "16 2.5K", "15.6 IPS"
    for match in SCREEN_DISPLAY_CTX_RE.finditer(text):
        raw = match.group(1).replace(",", ".")
        try:
            value = float(raw)
        except ValueError:  # pragma: no cover
            continue
        if 12.0 <= value <= 18.0:
            return value

    # A modell-alapú tippek (15ACH6H, F15, "MacBook Pro 15") csak a címre
    # érvényesek: egy bolt leírásában más gyártók gépei is szerepelnek.
    if not allow_model_heuristics:
        return None

    # 2) Lenovo-szerű modellszám: 15ACH6H, 16IRH8
    match = MODEL_CODE_SIZE_RE.search(text)
    if match:
        return float(match.group(1))

    # 3) ASUS/ROG betű+szám: F15, G15, A15
    match = MODEL_LETTER_SIZE_RE.search(text)
    if match:
        return float(match.group(1))

    # 3b) ASUS TUF modellkód: FA507 / FX507 (15.6"), FA607 (16"), FA707 (17.3")
    match = ASUS_TUF_SIZE_RE.search(text)
    if match:
        return {"5": 15.6, "6": 16.0, "7": 17.3}[match.group(1)]

    # 4) márka + méret + család: "Dell 14 Latitude", "Lenovo 14 Yoga", "MSI 15 Cyborg"
    match = BRAND_SIZE_RE.search(text)
    if match:
        return float(match.group(1).replace(",", "."))

    # 4b) üzleti / workstation modellkódok: Dell Precision/Latitude, ThinkPad, HP EliteBook/ProBook/ZBook
    match = ZBOOK_SIZE_RE.search(text)
    if match:
        return float(match.group(1))

    match = DELL_PRECISION_SIZE_RE.search(text)
    if match:
        return {"4": 14.0, "5": 15.6, "6": 16.0, "7": 17.3}[match.group(2)]

    match = DELL_LATITUDE_SIZE_RE.search(text)
    if match:
        return {"3": 13.3, "4": 14.0, "5": 15.6, "6": 16.0}[match.group(2)]

    match = THINKPAD_SIZE_RE.search(text)
    if match:
        return {"13": 13.3, "14": 14.0, "15": 15.6, "16": 16.0, "17": 17.3}[
            match.group(1)[1:]
        ]

    if THINKPAD_P1_RE.search(text):
        return 16.0

    match = HP_BIZ_SIZE_RE.search(text)
    if match:
        return {"3": 13.3, "4": 14.0, "5": 15.6, "6": 16.0}[match.group(1)]

    # 5) családnév + méret: "Zenbook 14", "IdeaPad 5 15", "Katana 15HX"
    match = FAMILY_SIZE_RE.search(text)
    if match:
        return float(match.group(1))

    return None


def _find_refresh(text: str) -> int | None:
    values = [int(m) for m in HZ_RE.findall(text)]
    values = [v for v in values if 30 <= v <= 540]
    return max(values) if values else None


def _has_warranty(text: str) -> bool:
    n = norm(text)
    if not re.search(r"garanci|(?:^|\W)gari\b", n):
        return False
    return not re.search(r"(garanci\w*|gari)\s*nelkul", n)


def _warranty_type(text: str, has_warranty: bool) -> str | None:
    if not has_warranty:
        return None
    n = norm(text)
    for match in FACTORY_WARRANTY_RE.finditer(n):
        before = n[max(0, match.start() - 10) : match.start()]
        if re.search(r"\b(nem|nincs)\s*$", before):
            continue
        if re.search(r"\b(nem|nincs)\s+(?:gyari|gyartoi|hivatalos)", match.group(0)):
            continue
        return "gyári"
    if SHOP_WARRANTY_RE.search(n):
        return "bolti"
    return None


def _find_cpu_tdp(text: str) -> int | None:
    for match in CPU_TDP_RE.finditer(text):
        raw = match.group(1) or (
            match.group(2) if match.lastindex and match.lastindex >= 2 else None
        )
        if not raw:
            continue
        before = norm(text[max(0, match.start() - 20) : match.start()])
        after = norm(text[match.end() : match.end() + 20])
        if re.search(r"\b(gpu|rtx|gtx|rx|tgp|vga)\b", before):
            continue
        if re.search(r"^\s*(?:tolto|tap|adapter|akku|wh\b|pd\b)", after):
            continue
        watts = int(raw)
        if 9 <= watts <= 115:
            return watts
    return None


def _is_negated_port(n: str, start: int, end: int) -> bool:
    before = n[max(0, start - 14) : start]
    after = n[end : end + 14]
    if re.search(r"\b(nincs|nem|hianyzik|no)\b\s*$", before):
        return True
    if re.match(r"^\s*nelkul\b", after):
        return True
    return False


def _find_ports(text: str) -> list[str]:
    n = norm(text)
    ports: list[str] = []

    tb = _THUNDERBOLT_RE.search(n)
    if tb and not _is_negated_port(n, tb.start(), tb.end()):
        ver = tb.group(1)
        ports.append(f"Thunderbolt {ver}" if ver else "Thunderbolt")

    usb4 = _USB4_RE.search(n)
    if usb4 and not _is_negated_port(n, usb4.start(), usb4.end()):
        ports.append("USB4")

    for usbc in _USBC_RE.finditer(n):
        if _is_negated_port(n, usbc.start(), usbc.end()):
            continue
        window = n[max(0, usbc.start() - 10) : usbc.end() + 28]
        if re.search(r"\b(?:pd|power\s*delivery)\b", window):
            ports.append("USB-C (PD)")
        else:
            ports.append("USB-C")
        break

    for usba in _USBA_RE.finditer(n):
        if _is_negated_port(n, usba.start(), usba.end()):
            continue
        ports.append("USB-A")
        break

    rj45 = _RJ45_RE.search(n)
    if rj45 and not _is_negated_port(n, rj45.start(), rj45.end()):
        ports.append("RJ45")

    hdmi = _HDMI_RE.search(n)
    if hdmi and not _is_negated_port(n, hdmi.start(), hdmi.end()):
        ver = hdmi.group(1)
        ports.append(f"HDMI {ver}" if ver else "HDMI")

    dp = _DP_RE.search(n)
    if dp and not _is_negated_port(n, dp.start(), dp.end()):
        ports.append("DisplayPort")

    sd = _SD_RE.search(n)
    if sd and not _is_negated_port(n, sd.start(), sd.end()):
        ports.append("SD olvasó")

    return ports


def _is_new(text: str) -> bool:
    n = norm(text)
    if "bontatlan" in n or "vadonatuj" in n or "uj, bontatlan" in n:
        return True
    if "uj ara" in n or "ujkori ar" in n:
        return False
    return bool(re.search(r"\buj\b", n))


def _find_keyboard(text: str, title: str | None = None) -> KeyboardInfo:
    n = norm(text)
    # 1) Kifejezetten magyar billentyűzet
    if HU_KB_RE.search(n) or HU_NEAR_KB_RE.search(n):
        return KeyboardInfo("hu", "text")
    # 2) Felragasztott magyar matrica (a "matricázható" nem számít)
    if HU_STICKER_RE.search(n):
        return KeyboardInfo("hu", "text", "matricás")
    # 3) Kifejezetten külföldi – erősebb, mint a leírásban szereplő "magyar"
    #    (pl. "Windows 11 Pro - Magyar" mellett "Billentyűzet: UK")
    if FOREIGN_KB_RE.search(n):
        return KeyboardInfo("foreign", "text")
    # 4) Önmagában "MAGYAR" csak a cím végén számít
    if title and HU_BARE_RE.search(norm(title)):
        return KeyboardInfo("hu", "text")
    return KeyboardInfo()


def _memory_gen(text: str) -> int | None:
    gens = [int(value) for value in MEMORY_RE.findall(text)]
    gens += [int(value) for value in MEMORY_SHORT_RE.findall(text)]
    return max(gens) if gens else None


def _cpu_year(cpu: str | None) -> int | None:
    """A processzor platformjának hozzávetőleges éve (DDR5 korszak >= 2022)."""
    if not cpu:
        return None
    n = norm(cpu)

    if n.startswith("ultra"):
        match = re.search(r"\b(\d{3})", n)
        if match:
            return {1: 2024, 2: 2025, 3: 2026}.get(int(match.group(1)[0]))
        return None

    if n.startswith("core"):
        match = re.search(r"\b(\d{3})", n)
        if match:
            return {1: 2024, 2: 2025, 3: 2026}.get(int(match.group(1)[0]))
        return None

    # Csupasz típusszám: "12600HX" -> 12. generáció
    match = re.match(r"^(\d{4,5})", n)
    if match:
        digits = match.group(1)
        if len(digits) >= 5 or digits.startswith("1"):
            generation = int(digits[:2])
        else:
            generation = int(digits[0])
        return _INTEL_YEAR.get(generation)

    if n.startswith(("i3", "i5", "i7", "i9")):
        match = re.search(r"i[3579][-\s]?(\d{4,5}[a-z]{0,3}\d{0,2})", n)
        if not match:
            return None
        lead = re.match(r"\d+", match.group(1))
        if not lead:
            return None
        digits = lead.group(0)
        if len(digits) >= 5 or digits.startswith("1"):
            generation = int(digits[:2])
        else:
            generation = int(digits[0])
        return _INTEL_YEAR.get(generation)

    if n.startswith("ryzen"):
        if "ai" in n:
            return 2025
        numbers = re.findall(r"\d{3,4}", n)
        if not numbers:
            return None
        number = int(numbers[0])
        if number >= 1000:
            return _AMD_SERIES_YEAR.get((number // 1000) * 1000)
        return _AMD_SHORT_YEAR.get(int(str(number)[0]))

    return None


def _find_notes(text: str) -> list[str]:
    """Fontos részletek a leírásból: garancia, akku, hibák, tartozékok."""
    notes: list[str] = []

    warranty = WARRANTY_DATE_RE.search(text) or WARRANTY_DATE_BEFORE_RE.search(text)
    if warranty:
        notes.append(f"garancia {warranty.group(1)}.{int(warranty.group(2)):02d}-ig")
    else:
        w_year = WARRANTY_YEAR_RE.search(text) or WARRANTY_YEAR_BEFORE_RE.search(text)
        if w_year:
            notes.append(f"garancia {w_year.group(1)}-ig")

    battery = BATTERY_RE.search(text)
    if battery:
        notes.append(f"akku {battery.group(1).replace(',', '.')}%")

    for defect in DEFECT_RE.finditer(text):
        sentence = defect.group(0).strip(" .,;")
        keyword = defect.group(1).lower()
        index = sentence.lower().find(keyword)
        before = norm(sentence[max(0, index - 16) : index])
        after = norm(sentence[index + len(keyword) : index + len(keyword) + 12])
        if re.search(r"\b(nem|nincs|mentes)\b", before):
            continue
        if after.startswith("mentes") or re.search(r"mentes\b", norm(sentence[index : index + 20])):
            continue
        notes.append(sentence[:90])
        break

    low = norm(text)
    extras: list[str] = []
    if "doboz" in low:
        extras.append("doboz")
    if "tolto" in low or "tapegyseg" in low:
        extras.append("töltő")
    if "szamla" in low:
        extras.append("számla")
    if extras:
        notes.append(" + ".join(extras))

    return notes[:4]


def extract(text: str, title: str | None = None) -> Specs:
    """Specifikációk kinyerése a címből + leírásból."""
    text = _TRADEMARK_RE.sub("", text)
    title = _TRADEMARK_RE.sub("", title if title is not None else text)
    # A cím a legmegbízhatóbb: bolt-hirdetések leírásában sok más gép szerepel.
    raw_description = text[len(title) :] if text.startswith(title) else text
    description = strip_boilerplate(raw_description)
    clean_text = f"{title} {description}".strip() if text.startswith(title) else strip_boilerplate(text)

    keyboard = _find_keyboard(clean_text, title)
    cpu = _find_cpu(title)
    if not cpu or cpu[:1].isdigit():
        # A címben csak típusszám van (pl. "12600HX"): ha a leírásban ott a
        # teljes név, azt használjuk, mert abból márkához is tudjuk kötni.
        full = _find_cpu(description)
        if full and not full[:1].isdigit():
            cpu = full
        elif not cpu:
            cpu = full
    gpus = _find_gpus(title) or _find_gpus(clean_text)
    gpu_vram = _find_gpu_vram(title) or _find_gpu_vram(clean_text)
    gpu_tgp = _find_gpu_tgp(title) or _find_gpu_tgp(clean_text)
    low_tgp = _is_low_tgp_model(clean_text, gpus, gpu_tgp)
    cores, threads = _find_cores_threads(clean_text)
    screen = _find_screen(title) or _find_screen(clean_text, allow_model_heuristics=False)
    storage = _find_storage(title, title) or _find_storage(clean_text, title)
    ram = _find_ram(title, title) or _find_ram(clean_text, title)

    nits_match = NITS_RE.search(clean_text) or HDR_NITS_RE.search(clean_text)
    gamut_match = GAMUT_RE.search(clean_text)
    nits = int(nits_match.group(1)) if nits_match else None
    gamut: str | None = None
    if gamut_match:
        gamut_name = gamut_match.group(2)
        gamut_name = "sRGB" if gamut_name.lower() == "srgb" else gamut_name.upper()
        gamut = f"{gamut_match.group(1)}% {gamut_name}"

    warranty = _has_warranty(clean_text)
    warranty_type = _warranty_type(clean_text, warranty)
    return Specs(
        gpus=gpus,
        gpu_vram_gb=gpu_vram,
        gpu_tgp_w=gpu_tgp,
        low_tgp_model=low_tgp,
        cpu=cpu,
        cpu_cores=cores,
        cpu_threads=threads,
        cpu_tdp_w=_find_cpu_tdp(clean_text),
        cpu_year=_cpu_year(cpu),
        memory_gen=_memory_gen(clean_text),
        nits=nits,
        gamut=gamut,
        ports=_find_ports(clean_text),
        notes=_find_notes(clean_text),
        ram_gb=ram,
        storage_gb=storage,
        refresh_hz=_find_refresh(clean_text),
        screen_inch=screen,
        oled=_has_oled(clean_text),
        keyboard=keyboard.layout,
        keyboard_source=keyboard.source,
        keyboard_note=keyboard.note,
        is_new=_is_new(clean_text),
        warranty=warranty,
        warranty_type=warranty_type,
    )


def brand(text: str) -> str | None:
    """Márka a címből (a medián-csoportosításhoz)."""
    n = norm(text)
    known = [
        "lenovo", "asus", "acer", "hp", "dell", "msi", "apple", "macbook",
        "razer", "gigabyte", "samsung", "huawei", "xiaomi", "microsoft",
        "surface", "toshiba", "fujitsu", "clevo", "xmg", "framework",
    ]
    for name in known:
        if re.search(rf"\b{name}\b", n):
            return name
    return None
