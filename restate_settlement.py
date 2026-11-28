#!/usr/bin/env python3
"""
restate_settlement.py - ONE-OFF (Nov 28, 2026). Undo the 13 trades settled on 2026-11-23
(at Monday's live prices) so they can be re-settled at the Nov 20 close with:

    python3 settle_portfolio.py --as-of 2026-11-20 --settle-date 2026-11-21

What it does: reverses each trade_log entry whose settled_date is 2026-11-23, restores cash,
and deletes those log entries. It writes a backup (neptune_holdings.bak_20261128.json)
first. Dry run by default; pass --write to change the file.

Share counts come from the 2026-11-23 settlement printout (exact to 0.01 share), because
the trade log stores prices rounded to cents. DVN was a full exit, so its cost basis was
deleted with the position; it is restored from your recorded $50.73 average cost
(--dvn-avg-cost, default 50.73).

Run BEFORE jansky_review.py this week (that run rewrites jansky_trade_feedback.json).
"""
import argparse
import copy
import datetime
import json
import os
import shutil
import sys

BASE_DIR = os.environ.get("STOCK_BASE_DIR", "/home/jay/stock_dashboard")
HOLDINGS = BASE_DIR + "/neptune_holdings.json"
SETTLED_DATE = "2026-11-23"
EXPECT_CASH = 26_894_228      # Jansky's pre-trade cash figure for that week; reversal must land on it

# Shares exactly as printed by the real settle_portfolio.py run on 2026-11-23.
PRINTED_SHARES = {
    "WMT": 7704.46, "AAPL": 2864.59, "IAU": 10989.01, "USO": 1875.68, "BITQ": 48061.52,
    "CB": 1084.51, "LLY": 548.40, "DVN": 9856.10,
    "JPM": 1577.59, "NVDA": 6089.21, "AVGO": 3199.08, "CAT": 1368.09, "TEAM": 3222.44,
}


def _reprice(pos, price):
    pos["last_price"] = round(price, 2)
    pos["market_value"] = round(pos["shares"] * price, 2)
    pos["gain_loss"] = round(pos["market_value"] - pos["cost_basis"], 2)
    pos["gain_loss_pct"] = round(pos["gain_loss"] / pos["cost_basis"] * 100, 2) if pos["cost_basis"] else 0.0


def reverse_settlement(h, settled_date, shares_table, dvn_avg_cost, log=print):
    """Return a new holdings dict with the settled_date trades undone. Raises ValueError on any mismatch."""
    h = copy.deepcopy(h)
    positions = h["positions"]
    trade_log = h["trade_log"]
    entries = [e for e in trade_log if e.get("settled_date") == settled_date]
    if not entries:
        raise ValueError("no trade_log entries with settled_date " + settled_date)
    seen = {e["ticker"] for e in entries}
    if seen != set(shares_table):
        raise ValueError("log tickers differ from the printed-share table: %s" % sorted(seen ^ set(shares_table)))
    cash = h["summary"]["cash_value"]

    for e in reversed(entries):
        t, act, dollars, px = e["ticker"], e["action"], e["dollars"], e["price"]
        sh = shares_table[t]
        proceeds = e.get("executed_dollars", dollars)
        est = proceeds / px
        if abs(est - sh) / sh > 0.002:
            raise ValueError("%s: printed shares %.2f vs dollars/price %.2f disagree" % (t, sh, est))
        pos = positions.get(t)

        if act == "NEW_POSITION":
            if pos is None or abs(pos["shares"] - sh) > 0.05:
                raise ValueError("%s: expected a fresh position of %.2f sh" % (t, sh))
            del positions[t]
            cash += dollars
            log("  undo %-5s NEW_POSITION   -> position removed, cash +$%s" % (t, format(dollars, ",.0f")))
        elif act == "ADD_TO_POSITION":
            if pos is None:
                raise ValueError(t + ": not held")
            pos["shares"] = round(pos["shares"] - sh, 6)
            pos["cost_basis"] = round(pos["cost_basis"] - dollars, 2)
            if pos["shares"] <= 0 or pos["cost_basis"] <= 0:
                raise ValueError(t + ": reversal leaves a non-positive position")
            pos["avg_cost_per_share"] = round(pos["cost_basis"] / pos["shares"], 2)
            _reprice(pos, pos["last_price"])
            cash += dollars
            log("  undo %-5s ADD_TO_POSITION -> %.2f sh, cash +$%s" % (t, pos["shares"], format(dollars, ",.0f")))
        elif act == "REDUCE_POSITION":
            if pos is None:   # full exit: the position was deleted, so rebuild it
                if t != "DVN":
                    raise ValueError(t + ": full exit, no cost basis known (only DVN is handled)")
                cb = round(sh * dvn_avg_cost, 2)
                tmpl = next((p for p in positions.values() if p.get("asset_type") == "equity"), {})
                pos = {k: v for k, v in tmpl.items() if k in ("price_source", "asset_type")}
                pos.update({"company": "Devon Energy", "ticker": t, "shares": sh,
                            "avg_cost_per_share": round(dvn_avg_cost, 2), "cost_basis": cb,
                            "asset_type": "equity", "price_date": e["settled_date"]})
                _reprice(pos, px)
                positions[t] = pos
                log("  undo %-5s FULL EXIT      -> restored %.2f sh, cost basis $%s, cash -$%s"
                    % (t, sh, format(cb, ",.0f"), format(proceeds, ",.0f")))
            else:
                before = pos["shares"] + sh
                pos["cost_basis"] = round(pos["cost_basis"] * before / pos["shares"], 2)
                pos["shares"] = round(before, 6)
                _reprice(pos, pos["last_price"])
                log("  undo %-5s REDUCE         -> %.2f sh, cash -$%s" % (t, pos["shares"], format(proceeds, ",.0f")))
            cash -= proceeds
        else:
            raise ValueError("%s: unknown action %s" % (t, act))

    h["trade_log"] = [e for e in trade_log if e.get("settled_date") != settled_date]
    h["summary"]["cash_value"] = round(cash, 2)
    return h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="write the restored file (default: dry run)")
    ap.add_argument("--dvn-avg-cost", type=float, default=50.73)
    args = ap.parse_args()

    sys.path.insert(0, BASE_DIR)
    from settle_portfolio import recompute_summary

    with open(HOLDINGS) as f:
        h = json.load(f)
    before_cash = h["summary"]["cash_value"]
    print("Reversing the %s settlement in %s\n" % (SETTLED_DATE, HOLDINGS))
    new = reverse_settlement(h, SETTLED_DATE, PRINTED_SHARES, args.dvn_avg_cost)
    new = recompute_summary(new)
    c = new["summary"]["cash_value"]
    print("\ncash: $%s -> $%s   (expected about $%s)" % (format(before_cash, ",.2f"), format(c, ",.2f"), format(EXPECT_CASH, ",")))
    print("positions: %d -> %d   trade_log entries: %d -> %d"
          % (len(h["positions"]), len(new["positions"]), len(h["trade_log"]), len(new["trade_log"])))
    if abs(c - EXPECT_CASH) > 10:
        print("\nX Cash does not land on the expected pre-trade figure; NOT writing.")
        sys.exit(1)
    if not args.write:
        print("\n(dry run - nothing written; add --write to apply)")
        return
    bak = BASE_DIR + "/neptune_holdings.bak_" + datetime.date.today().strftime("%Y%m%d") + ".json"
    if os.path.exists(bak):
        sys.exit("X backup already exists: " + bak)
    shutil.copy2(HOLDINGS, bak)
    with open(HOLDINGS, "w") as f:
        json.dump(new, f, indent=2)
    print("\nBackup: " + bak + "\nWrote:  " + HOLDINGS)
    print("Next:   python3 settle_portfolio.py --as-of 2026-11-20 --settle-date 2026-11-21 --dry-run")


if __name__ == "__main__":
    main()
