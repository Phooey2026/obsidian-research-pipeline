#!/usr/bin/env python3
"""Verdict churn between two research files. Read-only.
Usage: python3 verdict_flips.py [OLD.json NEW.json]
Default: the two newest data/research_*.json. Verdicts are parsed from each summary's
"Overall Verdict:" line (same parser as the ranking pass)."""
import glob, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sector_ranking import extract_summary_verdict, extract_metric, parse_float

args = sys.argv[1:]
if len(args) == 2:
    old_f, new_f = args
else:
    files = sorted(glob.glob(os.path.join("data", "research_*.json")))
    if len(files) < 2:
        sys.exit("need two data/research_*.json files")
    old_f, new_f = files[-2], files[-1]

def load(path):
    return {r["ticker"]: r for r in json.load(open(path, encoding="utf-8"))}

def verdicts(recs):
    return {t: extract_summary_verdict(r.get("summary", "")) for t, r in recs.items()}

def price(r):
    return parse_float(extract_metric("Current Price", (r.get("data") or {}).get("stock_info", "")))

old_r, new_r = load(old_f), load(new_f)
old, new = verdicts(old_r), verdicts(new_r)
print("old:", old_f)
print("new:", new_f)
for label, v in (("old", old), ("new", new)):
    cnt = {}
    for x in v.values():
        cnt[x] = cnt.get(x, 0) + 1
    print("  %s mix: %s" % (label, ", ".join("%s %d" % kv for kv in sorted(cnt.items(), key=lambda k: str(k[0])))))
flips = {}
for tk in sorted(set(old) & set(new)):
    if old[tk] != new[tk]:
        flips.setdefault("%s -> %s" % (old[tk], new[tk]), []).append(tk)
total = sum(len(v) for v in flips.values())
print("\n%d of %d tickers changed verdict" % (total, len(set(old) & set(new))))
for k, v in sorted(flips.items(), key=lambda kv: -len(kv[1])):
    print("  %-22s %2d  %s" % (k, len(v), " ".join(v)))

# Price move behind each flip: small moves mean the story changed, not the price.
def move(tk):
    a, b = price(old_r[tk]), price(new_r[tk])
    return (b - a) / a * 100.0 if a and b else None
quiet, moved, nodata = [], [], []
for k, v in flips.items():
    for tk in v:
        m = move(tk)
        (nodata if m is None else quiet if abs(m) < 3.0 else moved).append((tk, k, m))
print("\nFlips with a price move under 3%% (verdict changed on the narrative): %d" % len(quiet))
for tk, k, m in sorted(quiet):
    print("  %-6s %-22s %+5.1f%%" % (tk, k, m))
print("Flips with a price move of 3%% or more: %d" % len(moved))
for tk, k, m in sorted(moved, key=lambda x: x[2]):
    print("  %-6s %-22s %+5.1f%%" % (tk, k, m))
if nodata:
    print("No price in one file: " + " ".join(t for t, _, _ in nodata))
