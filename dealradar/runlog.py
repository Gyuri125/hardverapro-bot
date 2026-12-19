"""Strukturált futási napló (JSONL), titok-maszkolás és összefoglaló riportok."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

# Titok-minták, amik SOHA nem kerülhetnek logfájlba, JSONL-be vagy Job Summary-ba.
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[^\s\"'&)]+"),
        "https://discord.com/api/webhooks/[REDACTED]",
    ),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"\bsk-[0-9A-Za-z_-]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[0-9A-Za-z._~+/-]+=*"), r"\1[REDACTED]"),
    (re.compile(r"(?i)([?&]key=)[^&\s\"']+"), r"\1[REDACTED]"),
]

_FILTER_LABELS = {
    "no_price": "nincs ár",
    "price_low": "túl olcsó",
    "price_high": "túl drága",
    "promoted": "kiemelt (előresorolt)",
    "business": "üzleti eladó",
    "seller_rating": "alacsony értékelés",
    "intent_wanted": "keresem hirdetés",
    "keyboard_foreign": "külföldi billentyűzet",
    "screen_unknown": "ismeretlen kijelzőméret",
    "screen_small": "kicsi kijelző (< min)",
    "cpu_year_unknown": "ismeretlen CPU-kor",
    "cpu_old": "régi CPU",
    "ddr_old": "régi memória (DDR4/3)",
    "include_keyword": "hiányzó kulcsszó",
    "exclude_keyword": "tiltott kulcsszó",
    "location": "helyszín",
}


def redact_secrets(text: str) -> str:
    """Eltávolítja a webhook URL-eket és API-kulcsokat bármilyen szövegből."""
    if not text:
        return text
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


class RedactingFilter(logging.Filter):
    """Logging filter, amely fájlnaplózás előtt maszkolja a titkokat."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:  # pragma: no cover - defenzív
            return True
        sanitized = redact_secrets(rendered)
        if sanitized != rendered:
            record.msg = sanitized
            record.args = ()
        return True


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _format_huf(value: int | None) -> str:
    if value is None:
        return "–"
    return f"{value:,}".replace(",", " ") + " Ft"


def _md_escape(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


@dataclass
class RunRecord:
    """Egy radar-futás összesített telemetriája (nyilvános repóban is biztonságos)."""

    duration_sec: float
    status: str = "ok"  # "ok" | "error"
    timestamp: str = field(default_factory=_now_iso)
    error: str | None = None
    dry_run: bool = False
    pages_fetched: int = 0
    listings_collected: int = 0
    deep_scanned: int = 0
    after_filters: int = 0
    hits_total: int = 0
    new_hits: int = 0
    skipped_seen: int = 0
    vision_checked: int = 0
    vision_excluded: int = 0
    sent: int = 0
    summary_sent: bool = False
    market_medians_count: int = 0
    filter_drops: dict[str, int] = field(default_factory=dict)
    top_hits: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        data: dict = {
            "timestamp": self.timestamp,
            "status": self.status,
            "duration_sec": round(self.duration_sec, 1),
            "pages_fetched": self.pages_fetched,
            "listings_collected": self.listings_collected,
            "deep_scanned": self.deep_scanned,
            "after_filters": self.after_filters,
            "hits_total": self.hits_total,
            "new_hits": self.new_hits,
            "skipped_seen": self.skipped_seen,
            "sent": self.sent,
            "market_medians_count": self.market_medians_count,
        }
        if self.dry_run:
            data["dry_run"] = True
        if self.vision_checked:
            data["vision_checked"] = self.vision_checked
        if self.vision_excluded:
            data["vision_excluded"] = self.vision_excluded
        if self.summary_sent:
            data["summary_sent"] = True
        if self.error:
            data["error"] = redact_secrets(self.error)[:300]
        if self.filter_drops:
            data["filter_drops"] = dict(sorted(self.filter_drops.items()))
        if self.top_hits:
            data["top_hits"] = [
                {
                    "score": item.get("score"),
                    "price": item.get("price"),
                    "profile": str(item.get("profile") or "")[:80],
                    "title": str(item.get("title") or "")[:140],
                    "url": str(item.get("url") or ""),
                }
                for item in self.top_hits[:5]
            ]
        return data


class RunLog:
    """JSONL alapú futási napló automatikus idő- és elemszám-korláttal."""

    def __init__(
        self,
        path: str | Path,
        *,
        max_entries: int = 120,
        retention_days: int = 45,
    ) -> None:
        self.path = Path(path)
        self.max_entries = max(1, max_entries)
        self.retention_days = max(1, retention_days)

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        entries: list[dict] = []
        try:
            content = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.warning("Nem sikerült beolvasni a futási naplót (%s): %s", self.path, exc)
            return []
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                entries.append(parsed)
        return entries

    def append(self, record: RunRecord) -> None:
        entries = self.load()
        entries.append(record.to_dict())

        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        kept: list[dict] = []
        for entry in entries:
            ts = _parse_iso(entry.get("timestamp"))
            if ts is not None and ts < cutoff:
                continue
            kept.append(entry)

        if len(kept) > self.max_entries:
            kept = kept[-self.max_entries :]

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = "".join(
            json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
            for item in kept
        )
        self.path.write_text(payload, encoding="utf-8")


def format_stats(entries: list[dict], limit: int = 10) -> str:
    """Olvasható összesítő a `--stats` kapcsolóhoz."""
    if not entries:
        return "Nincs még rögzített futási napló (state/runs.jsonl üres vagy hiányzik)."

    total = len(entries)
    ok_count = sum(1 for e in entries if e.get("status") == "ok")
    err_count = total - ok_count
    rate = ok_count / total * 100.0 if total else 0.0
    total_sent = sum(int(e.get("sent") or 0) for e in entries)
    total_vision = sum(int(e.get("vision_checked") or 0) for e in entries)
    total_excl = sum(int(e.get("vision_excluded") or 0) for e in entries)

    lines: list[str] = [
        f"Futások: {total} (sikeres: {ok_count}, hibás: {err_count}, arány: {rate:.1f}%)",
        f"Összes elküldött találat: {total_sent} · Vision ellenőrzés: {total_vision} (kizárva: {total_excl})",
    ]

    drop_totals: dict[str, int] = {}
    for entry in entries:
        drops = entry.get("filter_drops")
        if isinstance(drops, dict):
            for key, count in drops.items():
                if isinstance(count, int):
                    drop_totals[key] = drop_totals.get(key, 0) + count

    if drop_totals:
        top_drops = sorted(drop_totals.items(), key=lambda kv: -kv[1])[:6]
        drop_text = ", ".join(
            f"{_FILTER_LABELS.get(k, k)} ({v})" for k, v in top_drops
        )
        lines.append(f"Leggyakoribb szűrési okok: {drop_text}")

    lines.append("")
    lines.append(
        f"{'IDŐPONT (UTC)':<20}  {'ÁLL':<5}  {'IDŐ':>6}  {'OLD':>3}  {'ÖSSZ':>4}  "
        f"{'SZŰRT':>5}  {'TAL':>3}  {'KÜLD':>4}  {'VIS':>3}"
    )
    lines.append("-" * 76)

    for entry in entries[-max(1, limit) :][::-1]:
        ts = str(entry.get("timestamp") or "")[:19].replace("T", " ")
        status = "OK" if entry.get("status") == "ok" else "HIBA"
        dur = f"{float(entry.get('duration_sec') or 0):.0f}s"
        pages = int(entry.get("pages_fetched") or 0)
        collected = int(entry.get("listings_collected") or 0)
        filtered = int(entry.get("after_filters") or 0)
        hits = int(entry.get("hits_total") or 0)
        sent = int(entry.get("sent") or 0)
        vis = int(entry.get("vision_checked") or 0)
        lines.append(
            f"{ts:<20}  {status:<5}  {dur:>6}  {pages:>3}  {collected:>4}  "
            f"{filtered:>5}  {hits:>3}  {sent:>4}  {vis:>3}"
        )
        if entry.get("error"):
            lines.append(f"  ↳ {redact_secrets(str(entry['error']))[:120]}")

    return "\n".join(lines)


def format_step_summary(record: RunRecord) -> str:
    """GitHub Actions Job Summary Markdown riport."""
    badge = "OK" if record.status == "ok" else "HIBA"
    mode = " (dry-run)" if record.dry_run else ""
    lines: list[str] = [
        f"### Hardverapró deal radar – {badge}{mode}",
        "",
        "| Metrika | Érték |",
        "| --- | ---: |",
        f"| Időtartam | {record.duration_sec:.1f} s |",
        f"| Letöltött oldal | {record.pages_fetched} |",
        f"| Összes egyedi hirdetés | {record.listings_collected} |",
        f"| Részoldal (deep scan) | {record.deep_scanned} |",
        f"| Szűrők után | {record.after_filters} |",
        f"| Küszöb feletti találat | {record.hits_total} |",
        f"| Új találat (szűrés után) | {record.new_hits} |",
        f"| Már ismert, kihagyva | {record.skipped_seen} |",
        f"| Vision ellenőrzés / kizárva | {record.vision_checked} / {record.vision_excluded} |",
        f"| Elküldve Discordra | {record.sent} |",
        f"| Aktív piaci medián csoportok | {record.market_medians_count} |",
    ]

    if record.error:
        lines.extend(["", f"> **Hiba:** `{redact_secrets(record.error)[:300]}`"])

    if record.filter_drops:
        lines.extend(
            [
                "",
                "#### Szűrési bontás",
                "",
                "| Ok | Db |",
                "| --- | ---: |",
            ]
        )
        for key, count in sorted(record.filter_drops.items(), key=lambda kv: -kv[1]):
            label = _FILTER_LABELS.get(key, key)
            lines.append(f"| {label} | {count} |")

    if record.top_hits:
        lines.extend(
            [
                "",
                "#### Legjobb új találatok",
                "",
                "| Pont | Ár | Profil | Hirdetés |",
                "| ---: | ---: | --- | --- |",
            ]
        )
        for item in record.top_hits[:5]:
            title = _md_escape(str(item.get("title") or "?"))[:90]
            url = str(item.get("url") or "")
            link = f"[{title}]({url})" if url else title
            profile = _md_escape(str(item.get("profile") or ""))[:50]
            lines.append(
                f"| {item.get('score')} | {_format_huf(item.get('price'))} | {profile} | {link} |"
            )

    lines.append("")
    return "\n".join(lines)
