#!/usr/bin/env python3
"""Re-render the Jansky dashboard tab from the saved report with the current flag policy.
No LLM calls. Use after changing jansky_review.py's flag policy, or to refresh the badges of
an existing run without repeating the 21 passes:

    cd ~/stock_dashboard && python3 rerender_jansky.py && bash rebuild_dashboard.sh

Rewrites jansky_latest.json (badges and attention list only; the notes are untouched), the
fragment in fragments/ and its root copy. A copy of the old JSON is kept as
jansky_latest.pre_policy.json the first time."""
import json
import os
import shutil
import sys

BASE_DIR = os.environ.get("STOCK_BASE_DIR", "/home/jay/stock_dashboard")
sys.path.insert(0, BASE_DIR)
import jansky_review as jr   # noqa: E402


def main():
    latest = jr.JANSKY_LATEST
    with open(latest, encoding="utf-8") as f:
        report = json.load(f)
    with open(jr.NOVA_SUPP, encoding="utf-8") as f:
        nova = json.load(f)
    before = {k: v.get("status") for k, v in report.get("agent_reviews", {}).get("jupiter", {}).get("by_sector", {}).items()}
    nova_before = report.get("agent_reviews", {}).get("nova", {}).get("status")
    n_before = len(report.get("tickers_needing_attention", []))

    jr.apply_flag_policy(report, nova)

    by = report["agent_reviews"]["jupiter"]["by_sector"]
    print("Nova badge:      %s -> %s" % (nova_before, report["agent_reviews"]["nova"]["status"]))
    print("Jupiter sectors: %d FLAG/CRITICAL -> %d" % (
        sum(1 for s in before.values() if s != "OK"), sum(1 for s in by.values() if s["status"] != "OK")))
    print("Attention list:  %d tickers -> %d %s" % (n_before, len(report["tickers_needing_attention"]),
                                                    " ".join(report["tickers_needing_attention"])))

    bak = latest.replace(".json", ".pre_policy.json")
    if not os.path.exists(bak):
        shutil.copy2(latest, bak)
    with open(latest, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    fragment = jr.build_dashboard_fragment(report, report.get("run_date", jr._today()))
    frag_dir = os.path.join(BASE_DIR, jr._config.get("fragment_dir", "fragments"))
    os.makedirs(frag_dir, exist_ok=True)
    path = os.path.join(frag_dir, "jansky_dashboard_fragment.html")
    for p in (path, os.path.join(BASE_DIR, "jansky_dashboard_fragment.html")):
        with open(p, "w", encoding="utf-8") as f:
            f.write(fragment)
    print("Wrote %s (%s chars) and the root copy. Now run: bash rebuild_dashboard.sh" % (path, format(len(fragment), ",")))


if __name__ == "__main__":
    main()
