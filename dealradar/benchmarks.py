"""Processzor- és videokártya-benchmark adatok a PassMark oldalairól.

Egy-egy konkrét modellre kérdezünk rá (nem töltjük le a teljes listát),
mert így pontos, laptop-specifikus értéket kapunk, kevés kéréssel.

Ha a PassMark nem elérhető (Cloudflare, hálózat), a program egyszerűen
kihagyja a pontszámot – a találat ettől még kimegy.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.parse import quote_plus

from .fetch import FetchError, Fetcher
from .specs import norm

log = logging.getLogger(__name__)

CPU_PAGE = "https://www.cpubenchmark.net/cpu.php?cpu={}"
GPU_PAGE = "https://www.videocardbenchmark.net/gpu.php?gpu={}"

_CPU_SCORE_RE = re.compile(r"Average CPU Mark:\s*([\d,]+)")
_GPU_SCORE_RE = re.compile(r"Average G3D Mark:\s*([\d,]+)")
_H1_RE = re.compile(r"<h1>([^<]*)</h1>")
_TITLE_RE = re.compile(r"<title>([^<]*)</title>", re.S)


@dataclass(frozen=True)
class BenchResult:
    """Egy benchmark találat."""

    name: str
    score: int
    url: str
    kind: str  # "cpu" | "gpu"


def cpu_queries(cpu: str) -> list[str]:
    """A hirdetésből kinyert rövid CPU-névből PassMark-keresőnevek."""
    n = norm(cpu)
    if n.startswith(("i3", "i5", "i7", "i9")):
        return [f"Intel Core {cpu}"]
    if n.startswith("ultra"):
        rest = cpu.split(" ", 1)[1] if " " in cpu else cpu
        return [f"Intel Core Ultra {rest}"]
    if n.startswith("core"):
        rest = cpu.split(" ", 1)[1] if " " in cpu else cpu
        return [f"Intel Core {rest}"]
    if n.startswith("ryzen"):
        rest = cpu.split(" ", 1)[1] if " " in cpu else cpu
        rest = re.sub(r"\bai\b", "AI", rest, flags=re.I)
        rest = re.sub(r"\bhx\b", "HX", rest, flags=re.I)
        return [f"AMD Ryzen {rest}", f"AMD {cpu}"]
    if n.startswith(("xeon", "pentium", "celeron")):
        return [f"Intel {cpu}"]
    if n[:1].isdigit():
        # Csupasz típusszám: a márkát a PassMark-találat dönti el
        return [
            f"Intel Core i5-{cpu}",
            f"Intel Core i7-{cpu}",
            f"Intel Core i9-{cpu}",
        ]
    return [cpu]


def gpu_queries(gpu: str) -> list[str]:
    """'rtx 4060' -> ['GeForce RTX 4060 Laptop GPU', 'GeForce RTX 4060']."""
    up = gpu.upper().strip()
    # Workstation GPU-k először (különben az RTX ág elnyeli az RTX A / Ada / PRO neveket)
    if up.startswith("RTX PRO "):
        return [f"{up} Laptop GPU", f"NVIDIA {up} Laptop GPU", up]
    if up.startswith("RTX A"):
        return [f"{up} Laptop GPU", f"NVIDIA {up} Laptop GPU", up]
    if up.startswith("RTX ") and up.endswith(" ADA"):
        title = up[:-4] + " Ada"
        return [
            f"{title} Generation Laptop GPU",
            f"NVIDIA {title} Generation Laptop GPU",
            f"{title} Laptop GPU",
        ]
    if up.startswith("QUADRO RTX "):
        title = "Quadro " + up[len("QUADRO ") :]
        return [f"{title} Laptop GPU", f"NVIDIA {title} Laptop GPU", title]
    if up.startswith("QUADRO "):
        short = up[len("QUADRO ") :]
        title = f"Quadro {short}"
        return [title, f"NVIDIA {short} Laptop GPU", f"{short} Laptop GPU"]
    if up.startswith("NVIDIA T"):
        short = up[len("NVIDIA ") :]
        return [f"{short} Laptop GPU", f"{up} Laptop GPU", f"Quadro {short}"]
    if up in {"RTX 1000", "RTX 2000", "RTX 3000", "RTX 4000", "RTX 5000"}:
        return [
            f"{up} Ada Generation Laptop GPU",
            f"Quadro {up} Laptop GPU",
            f"NVIDIA {up} Laptop GPU",
        ]
    if up.startswith(("RTX", "GTX")):
        return [f"GeForce {up} Laptop GPU", f"GeForce {up}"]
    if up.startswith("RX"):
        return [f"Radeon {up}", f"Radeon {up} Laptop GPU"]
    if up.startswith("ARC"):
        rest = up[4:] if up.startswith("ARC ") else up[3:]
        return [f"Arc {rest} Laptop GPU", f"Arc {rest}"]
    if up.startswith("IRIS"):
        return ["Intel Iris Xe Graphics"]
    if up.startswith("UHD"):
        return ["Intel UHD Graphics"]
    if up.startswith("RADEON"):
        return [f"Radeon {up[7:]}" if up.startswith("RADEON ") else up]
    return [up]


class BenchmarkCache:
    """Tartós PassMark cache lemezre (30 napos lejárattal)."""

    def __init__(self, path: str | Path, retention_days: int = 30) -> None:
        self.path = Path(path)
        self.retention_days = retention_days
        self.items: dict[str, dict] = {}
        self.dirty = False

    def load(self) -> None:
        if not self.path.exists():
            self.items = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self.items = {}
            return
        items = data.get("items") if isinstance(data, dict) else None
        self.items = items if isinstance(items, dict) else {}

    def save(self) -> None:
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "items": self.items,
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.dirty = False

    def prune(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        for url, entry in list(self.items.items()):
            try:
                seen = datetime.fromisoformat(entry.get("at", ""))
            except ValueError:
                del self.items[url]
                self.dirty = True
                continue
            if seen < cutoff:
                del self.items[url]
                self.dirty = True

    def get(self, url: str) -> BenchResult | None:
        entry = self.items.get(url)
        if not entry:
            return None
        score = entry.get("score")
        if not isinstance(score, int) or score <= 0:
            return None
        return BenchResult(
            name=str(entry.get("name") or ""),
            score=score,
            url=url,
            kind=str(entry.get("kind") or "cpu"),
        )

    def put(self, url: str, result: BenchResult) -> None:
        self.items[url] = {
            "name": result.name,
            "score": result.score,
            "kind": result.kind,
            "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        self.dirty = True


class Benchmarks:
    """PassMark lekérdezések, futáson belüli és opcionális tartós cache-el."""

    def __init__(
        self,
        fetcher: Fetcher,
        max_lookups: int = 24,
        cache_path: str | Path | None = None,
    ) -> None:
        self.fetcher = fetcher
        self.max_lookups = max_lookups
        self._cache: dict[str, BenchResult | None] = {}
        self._requests = 0
        self._disk_cache: BenchmarkCache | None = None
        if cache_path is not None:
            self._disk_cache = BenchmarkCache(cache_path)
            self._disk_cache.load()
            self._disk_cache.prune()

    def save_cache(self) -> None:
        if self._disk_cache is not None:
            self._disk_cache.save()

    # ------------------------------------------------------------------
    def _get(self, url: str) -> str | None:
        if self._requests >= self.max_lookups:
            return None
        self._requests += 1
        try:
            return self.fetcher.get(url, use_cache=True)
        except FetchError as exc:
            log.debug("PassMark kihagyva (%s): %s", url, exc)
            return None

    def _lookup(self, url: str, score_re: re.Pattern[str], kind: str) -> BenchResult | None:
        if url in self._cache:
            return self._cache[url]
        if self._disk_cache is not None:
            cached = self._disk_cache.get(url)
            if cached is not None:
                self._cache[url] = cached
                return cached

        html = self._get(url)
        result: BenchResult | None = None
        if html:
            match = score_re.search(html)
            if match:
                name_match = _H1_RE.search(html) or _TITLE_RE.search(html)
                name = unescape(name_match.group(1)).strip() if name_match else ""
                result = BenchResult(
                    name=name,
                    score=int(match.group(1).replace(",", "")),
                    url=url,
                    kind=kind,
                )
        self._cache[url] = result
        if result is not None and self._disk_cache is not None:
            self._disk_cache.put(url, result)
        return result

    # ------------------------------------------------------------------
    def cpu(self, cpu: str | None) -> BenchResult | None:
        if not cpu:
            return None
        for query in cpu_queries(cpu):
            result = self._lookup(CPU_PAGE.format(quote_plus(query)), _CPU_SCORE_RE, "cpu")
            if result:
                return result
        return None

    def gpu(self, gpu: str | None) -> BenchResult | None:
        if not gpu:
            return None
        for query in gpu_queries(gpu):
            result = self._lookup(GPU_PAGE.format(quote_plus(query)), _GPU_SCORE_RE, "gpu")
            if result:
                return result
        return None
