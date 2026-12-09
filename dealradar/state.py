"""Látott hirdetések nyilvántartása (duplikátum-szűrés)."""

from __future__ import annotations

import json
import logging
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Hit

log = logging.getLogger(__name__)

VERSION = 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class SeenState:
    """JSON fájlban tárolt állapot.

    GitHub Actionsben ez a fájl a repóba visszakommitolva marad meg
    futások között (a runner minden alkalommal tiszta).
    """

    def __init__(self, path: str | Path, retention_days: int = 60) -> None:
        self.path = Path(path)
        self.retention_days = retention_days
        self.items: dict[str, dict] = {}
        self.watched: dict[str, dict] = {}
        self.meta: dict = {}
        self.dirty = False

    # ------------------------------------------------------------------
    def load(self) -> None:
        if not self.path.exists():
            self.items = {}
            self.watched = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Nem sikerült beolvasni a state fájlt (%s): %s", self.path, exc)
            self.items = {}
            self.watched = {}
            return
        items = data.get("items") if isinstance(data, dict) else None
        self.items = items if isinstance(items, dict) else {}
        watched = data.get("watched") if isinstance(data, dict) else None
        self.watched = watched if isinstance(watched, dict) else {}
        meta = data.get("meta") if isinstance(data, dict) else None
        self.meta = meta if isinstance(meta, dict) else {}

    def save(self) -> None:
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": VERSION,
            "updated_at": _iso(_now()),
            "meta": self.meta,
            "items": self.items,
        }
        if self.watched:
            payload["watched"] = self.watched
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.dirty = False

    # ------------------------------------------------------------------
    def prune(self) -> int:
        cutoff = _now() - timedelta(days=self.retention_days)
        removed = 0
        for uadid, entry in list(self.items.items()):
            first_seen = _parse(entry.get("first_seen"))
            if first_seen and first_seen < cutoff:
                del self.items[uadid]
                removed += 1
        for uadid, entry in list(self.watched.items()):
            seen = _parse(entry.get("last_seen") or entry.get("first_seen"))
            if seen and seen < cutoff:
                del self.watched[uadid]
                removed += 1
        if removed:
            self.dirty = True
        return removed

    def is_new(self, uadid: str) -> bool:
        return uadid not in self.items

    def previous_price(self, uadid: str) -> int | None:
        value = self.items.get(uadid, {}).get("price")
        return value if isinstance(value, int) and value > 0 else None

    def price_drop(
        self, uadid: str, price: int | None, percent: int
    ) -> tuple[int, float] | None:
        """Ha az ár jelentősen lecsökkent: (régi ár, csökkenés %-ban)."""
        if percent <= 0 or price is None:
            return None
        old = self.previous_price(uadid)
        if old is None:
            return None
        if price <= old * (1 - percent / 100):
            return old, (old - price) / old * 100.0
        return None

    def watched_price_drop(
        self, uadid: str, price: int | None, percent: int
    ) -> tuple[int, float] | None:
        """Árcsökkenés korábban küszöb alatt látott hirdetésnél."""
        if percent <= 0 or price is None:
            return None
        old = self.watched.get(uadid, {}).get("price")
        if not isinstance(old, int) or old <= 0:
            return None
        if price <= old * (1 - percent / 100):
            return old, (old - price) / old * 100.0
        return None

    def record_watched(
        self, uadid: str, price: int | None, score: int, title: str = ""
    ) -> None:
        """Küszöb alatti jelölt árának megjegyzése későbbi áreséshez."""
        if uadid in self.items or price is None or price <= 0:
            return
        now = _iso(_now())
        existing = self.watched.get(uadid)
        if existing and existing.get("price") == price and existing.get("score") == score:
            return
        self.watched[uadid] = {
            "first_seen": existing.get("first_seen", now) if existing else now,
            "last_seen": now,
            "price": price,
            "score": score,
            "title": title[:120],
        }
        self.dirty = True

    def mark(self, hit: Hit, *, excluded: bool = False) -> None:
        uadid = hit.listing.uadid
        now = _iso(_now())
        entry = self.items.get(uadid, {})
        record = {
            "first_seen": entry.get("first_seen", now),
            "notified_at": None if excluded else now,
            "price": hit.listing.price,
            "profile": hit.profile,
            "score": hit.score,
            "title": hit.listing.title[:200],
            "url": hit.listing.url_abs,
        }
        if excluded:
            record["excluded"] = True
        self.items[uadid] = record
        self.watched.pop(uadid, None)
        self.dirty = True

    def __len__(self) -> int:
        return len(self.items)


class MarketPriceHistory:
    """Több futáson átívelő piaci ár-történet GPU/CPU/márka csoportonként."""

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
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Nem sikerült beolvasni a piaci ár-történetet (%s): %s", self.path, exc)
            self.items = {}
            return
        items = data.get("items") if isinstance(data, dict) else None
        self.items = items if isinstance(items, dict) else {}

    def save(self) -> None:
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": VERSION,
            "updated_at": _iso(_now()),
            "items": self.items,
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.dirty = False

    def prune(self) -> int:
        cutoff = _now() - timedelta(days=self.retention_days)
        removed = 0
        for uadid, entry in list(self.items.items()):
            seen = _parse(entry.get("seen_at"))
            if seen is None or seen < cutoff:
                del self.items[uadid]
                removed += 1
        if removed:
            self.dirty = True
        return removed

    def observe(self, uadid: str, key: str, price: int) -> None:
        if not uadid or not key or price <= 0:
            return
        existing = self.items.get(uadid)
        if existing and existing.get("key") == key and existing.get("price") == price:
            return
        self.items[uadid] = {
            "key": key,
            "price": price,
            "seen_at": _iso(_now()),
        }
        self.dirty = True

    def medians(
        self,
        min_samples: int,
        extra: dict[str, tuple[str, int]] | None = None,
    ) -> dict[str, int]:
        merged: dict[str, tuple[str, int]] = {}
        for uadid, entry in self.items.items():
            key = entry.get("key")
            price = entry.get("price")
            if isinstance(key, str) and isinstance(price, int) and price > 0:
                merged[uadid] = (key, price)
        if extra:
            merged.update(extra)

        groups: dict[str, list[int]] = {}
        for key, price in merged.values():
            groups.setdefault(key, []).append(price)

        return {
            key: int(statistics.median(prices))
            for key, prices in groups.items()
            if len(prices) >= min_samples
        }

    def __len__(self) -> int:
        return len(self.items)
