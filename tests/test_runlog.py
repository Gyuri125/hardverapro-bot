"""Strukturált futási napló, titok-maszkolás és filter_reason tesztek."""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timedelta, timezone

from dealradar import cli
from dealradar.config import WatchedFilters
from dealradar.models import Listing
from dealradar.rules import filter_reason, passes_filters
from dealradar.runlog import (
    RedactingFilter,
    RunLog,
    RunRecord,
    format_stats,
    format_step_summary,
    redact_secrets,
)
from dealradar.specs import extract


def test_redact_secrets_masks_all_credential_types():
    raw = (
        "POST https://discord.com/api/webhooks/123456789/AbCdEfGhIjK_token "
        "gemini=AIzaSyDummySecretKeyValue1234567890 "
        "openai=sk-proj-1234567890abcdefghij "
        "Authorization: Bearer super_secret_token_value "
        "https://example.com/api?key=mySecretKey123&foo=bar"
    )
    redacted = redact_secrets(raw)
    assert "AbCdEfGhIjK_token" not in redacted
    assert "AIzaSyDummySecretKeyValue1234567890" not in redacted
    assert "sk-proj-1234567890abcdefghij" not in redacted
    assert "super_secret_token_value" not in redacted
    assert "mySecretKey123" not in redacted
    assert "[REDACTED]" in redacted
    assert "foo=bar" in redacted


def test_redacting_filter_sanitizes_log_record():
    flt = RedactingFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed calling %s",
        args=("https://discord.com/api/webhooks/999/secret_token_here",),
        exc_info=None,
    )
    assert flt.filter(record) is True
    assert "secret_token_here" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()


def test_run_log_append_prune_cap_and_corrupt_recovery(tmp_path):
    path = tmp_path / "runs.jsonl"
    old_ts = (datetime.now(timezone.utc) - timedelta(days=90)).replace(microsecond=0).isoformat()
    path.write_text(
        json.dumps({"timestamp": old_ts, "status": "ok", "duration_sec": 10}) + "\n"
        "{broken json line\n\n",
        encoding="utf-8",
    )

    rlog = RunLog(path, max_entries=3, retention_days=45)
    for idx in range(4):
        ts = (datetime.now(timezone.utc) - timedelta(minutes=10 - idx)).replace(microsecond=0).isoformat()
        rlog.append(
            RunRecord(
                timestamp=ts,
                duration_sec=12.3 + idx,
                status="ok" if idx != 2 else "error",
                error="webhook https://discord.com/api/webhooks/1/topsecret" if idx == 2 else None,
                pages_fetched=4,
                listings_collected=380,
                sent=idx,
            )
        )

    entries = rlog.load()
    # Old entry pruned, broken line skipped, capped at 3 newest entries
    assert len(entries) == 3
    assert entries[0]["sent"] == 1
    assert entries[1]["status"] == "error"
    assert "topsecret" not in entries[1]["error"]
    assert entries[2]["sent"] == 3


def test_format_stats_and_step_summary():
    record = RunRecord(
        timestamp="2026-12-19T10:15:00+00:00",
        duration_sec=64.2,
        status="ok",
        pages_fetched=4,
        listings_collected=382,
        deep_scanned=32,
        after_filters=17,
        hits_total=13,
        new_hits=3,
        skipped_seen=10,
        vision_checked=2,
        vision_excluded=1,
        sent=2,
        market_medians_count=14,
        filter_drops={"promoted": 92, "price_low": 150, "screen_small": 40},
        top_hits=[
            {
                "score": 91,
                "price": 475_000,
                "profile": "RTX 4070 / 4080 – 500 alatt",
                "title": "MSI Alpha 17 C7VG | RTX 4070",
                "url": "https://hardverapro.hu/apro/test/friss.html",
            }
        ],
    )
    stats_out = format_stats([record.to_dict()], limit=5)
    assert "Futások: 1 (sikeres: 1, hibás: 0, arány: 100.0%)" in stats_out
    assert "túl olcsó (150)" in stats_out
    assert "kiemelt (előresorolt) (92)" in stats_out
    assert "2026-12-19 10:15:00" in stats_out

    summary_md = format_step_summary(record)
    assert "### Hardverapró deal radar – OK" in summary_md
    assert "| Részoldal (deep scan) | 32 |" in summary_md
    assert "MSI Alpha 17 C7VG \\| RTX 4070" in summary_md
    assert "475 000 Ft" in summary_md

    assert "Nincs még rögzített" in format_stats([])


def test_filter_reason_parity_with_passes_filters():
    def check(listing: Listing, filters: WatchedFilters, expected: str | None, *, final: bool = False):
        listing.specs = extract(listing.text, listing.title)
        assert filter_reason(listing, filters, final=final) == expected
        assert passes_filters(listing, filters, final=final) is (expected is None)

    base = WatchedFilters(
        min_price=200_000,
        max_price=500_000,
        exclude_promoted=True,
        allow_business=False,
        min_seller_rating=5,
        keyboard="hu",
        min_screen_inch=15,
        screen_unknown="reject",
        min_cpu_year=2022,
        cpu_year_unknown="reject",
        min_memory_gen=5,
        include_keywords=["rtx"],
        exclude_keywords=["hibás"],
        locations=["budapest"],
    )

    check(Listing("1", "Legion RTX 4060", "https://x", price=None), base, "no_price")
    check(Listing("1", "Legion RTX 4060", "https://x", price=100_000), base, "price_low")
    check(Listing("1", "Legion RTX 4060", "https://x", price=600_000), base, "price_high")
    check(Listing("1", "Legion RTX 4060", "https://x", price=300_000, promoted=True), base, "promoted")
    check(Listing("1", "Legion RTX 4060", "https://x", price=300_000, is_business=True), base, "business")
    check(Listing("1", "Legion RTX 4060", "https://x", price=300_000, seller_rating=1), base, "seller_rating")
    check(Listing("1", "Legion RTX 4060", "https://x", price=300_000, seller_rating=10, intent="keres"), base, "intent_wanted")
    check(
        Listing("1", "Legion RTX 4060 angol kiosztas", "https://x", price=300_000, seller_rating=10),
        base,
        "keyboard_foreign",
    )
    check(
        Listing("1", "Legion RTX 4060", "https://x", price=300_000, seller_rating=10),
        base,
        "screen_unknown",
        final=True,
    )
    check(
        Listing("1", 'Legion 14" RTX 4060', "https://x", price=300_000, seller_rating=10),
        base,
        "screen_small",
    )
    check(
        Listing("1", 'Legion 16" RTX 4060', "https://x", price=300_000, seller_rating=10),
        base,
        "cpu_year_unknown",
        final=True,
    )
    check(
        Listing("1", 'Legion 16" i7-11800H RTX 3060', "https://x", price=300_000, seller_rating=10),
        base,
        "cpu_old",
    )
    check(
        Listing("1", 'Legion 16" i7-12700H DDR4 RTX 3060', "https://x", price=300_000, seller_rating=10),
        base,
        "ddr_old",
    )
    check(
        Listing("1", 'Legion 16" i7-12700H DDR5', "https://x", price=300_000, seller_rating=10),
        base,
        "include_keyword",
    )
    check(
        Listing("1", 'Legion 16" i7-12700H DDR5 RTX 4060 hibas', "https://x", price=300_000, seller_rating=10),
        base,
        "exclude_keyword",
    )
    check(
        Listing("1", 'Legion 16" i7-12700H DDR5 RTX 4060', "https://x", price=300_000, seller_rating=10, location="Győr"),
        base,
        "location",
    )
    check(
        Listing("1", 'Legion 16" i7-12700H DDR5 RTX 4060', "https://x", price=300_000, seller_rating=10, location="Budapest"),
        base,
        None,
        final=True,
    )


def test_write_step_summary_guarded_by_github_actions(monkeypatch, tmp_path):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    cli._write_step_summary("### Should not appear")
    assert not summary.exists()

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    cli._write_step_summary("### OK https://discord.com/api/webhooks/1/secret")
    content = summary.read_text(encoding="utf-8")
    assert "### OK" in content
    assert "secret" not in content
    assert "[REDACTED]" in content


def test_cli_stats_and_log_file(monkeypatch, tmp_path, capsys):
    state_file = tmp_path / "seen.json"
    runs_file = tmp_path / "runs.jsonl"
    log_file = tmp_path / "radar.log"
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        f"""
settings:
  state_file: "{state_file.as_posix()}"
watches:
  - name: W
    url: https://hardverapro.hu/aprok/notebook/index.html
profiles:
  - name: P
    any_keywords: [rtx]
""",
        encoding="utf-8",
    )
    RunLog(runs_file).append(
        RunRecord(duration_sec=15.0, status="ok", pages_fetched=2, listings_collected=200, sent=1)
    )

    monkeypatch.setattr(cli, "load_dotenv", lambda: False)
    args = argparse.Namespace(
        config=str(cfg_path),
        dry_run=False,
        cache=False,
        max_pages=None,
        watch=None,
        show_all=False,
        self_check=False,
        test_webhook=False,
        log_file=str(log_file),
        stats=True,
        stats_limit=5,
        verbose=False,
    )
    assert cli.run(args) == 0
    out = capsys.readouterr().out
    assert "Futások: 1" in out
    assert "Összes elküldött találat: 1" in out

    # Test secret redaction in file handler
    cli.log.info("Test webhook %s", "https://discord.com/api/webhooks/123/my_secret_tok")
    for h in list(logging.getLogger().handlers):
        if getattr(h, "_dealradar_log_file", None) == log_file.resolve():
            h.flush()
            logging.getLogger().removeHandler(h)
            h.close()
    log_text = log_file.read_text(encoding="utf-8")
    assert "my_secret_tok" not in log_text
    assert "[REDACTED]" in log_text
