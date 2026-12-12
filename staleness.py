#!/usr/bin/env python3
"""staleness.py -- one definition of "stale" for Nova legal records.

Reads staleness_thresholds.legal_stale_days from obsidian_config.json (default 180,
Jay's rule: legal records up to six months old are fine). nova_legal.py and
weekly_research.py import this so they can no longer disagree with pipeline_health.py,
which reads the same config key. Dec 12 2026: both had a hardcoded 90, so records
91-180 days old were re-researched and shown to Jupiter as stale."""
import json
import os

BASE_DIR = os.environ.get("STOCK_BASE_DIR", "/home/jay/stock_dashboard")
DEFAULT_LEGAL_STALE_DAYS = 180


def legal_stale_days() -> int:
    path = os.path.join(BASE_DIR, "obsidian_config.json")
    try:
        with open(path) as f:
            cfg = json.load(f)
        return int(cfg.get("staleness_thresholds", {}).get("legal_stale_days",
                                                            DEFAULT_LEGAL_STALE_DAYS))
    except Exception:
        return DEFAULT_LEGAL_STALE_DAYS


if __name__ == "__main__":
    print("legal_stale_days =", legal_stale_days())
