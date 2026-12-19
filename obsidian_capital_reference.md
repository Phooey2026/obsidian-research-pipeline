# Obsidian Capital Research Pipeline — Reference Guide
## As of June 22, 2026 — updated November 9, 2026

---

### System Architecture

**One machine running the pipeline (as of August 2026):**
- **Jetson Orin Nano Super** — `/home/jay/stock_dashboard/` — sole active pipeline machine going forward
- Shogun (Pi 5 16GB NVMe) previously ran an identical pipeline in parallel; retired from active duty in August 2026. Code/config there may now be stale relative to Jetson.

**Five Hermes agent profiles:**
- `jansky` / default — Head of AI Operations (default profile)
- `jupiter` — Stock analyst (128 equities, 16 sectors)
- `mercury` — Currencies, Cryptocurrencies & Commodities (CCC) + ETFs
- `nova` — Legal research + earnings call intelligence
- `atlas` — Macroeconomic advisor

**Four MCP servers — all consolidated into `stock_dashboard/mcp/`:**
- Port 8642: `webmcp` (`mcp/app.py`) — 14+ financial data tools
- Port 8643: `macromcp` (`mcp/app2.py`) — 16 FRED-backed macro tools (added `get_fed_communications`, Aug 2026)
- Port 8644: `novamcp` (`mcp/app3.py`) — 9 legal/earnings research tools
- Port 8645: `mercurymcp` (`mcp/app4.py`) — 16 CCC/ETF data tools

**SearXNG** via Docker on port 8080 (Jetson)
- Engines enabled: DuckDuckGo, Bing, Brave, Yahoo, Google, Wikipedia,
  Startpage, DuckDuckGo News, Bing News, and (as of Aug 2026) `braveapi`
  — a paid Brave Search API key. Considered removing it over cost concerns
  (worry it could run as high as ~$20/run given web-search API pricing
  generally), but kept after directly measuring actual usage: a full
  `nova_earnings_call.py` run costs roughly $2. Currently active.
- **Known instability:** individual scraped engines (google, duckduckgo,
  brave, yahoo, etc.) intermittently mass-suspend (CAPTCHA, rate limit,
  "too many requests," timeouts) — sometimes all but one or two engines
  at once, sometimes recovering within minutes unprompted. A quick
  `docker restart searxng` is a reasonable first troubleshooting step
  before assuming a code regression when a SearXNG-dependent tool
  (crypto news, Fed communications, earnings search) comes back
  suspiciously empty.
- **Root cause observed Oct 26, 2026:** `docker logs searxng` showed
  Startpage and DuckDuckGo returning CAPTCHAs, Yahoo dropping
  connections, scraped Brave "too many requests", Reuters 401. Nine
  minutes after a restart, four engines were already suspended and the
  pool leaned on `bing` + `braveapi` + DuckDuckGo web. SearXNG keeps
  suspensions in memory, so a restart clears them until our own volume
  (Nova's ~30-ticker searches, news) triggers them again. Mitigation:
  `searxng_preflight.py` (probe, restart if empty, logs the blocked
  engines each run). **Nov 3:** `searxng_engine_cleanup.py` disabled the four
  always-dead scraped engines (brave, duckduckgo, startpage, yahoo) and
  enabled Mojeek in `settings.yml` (edit a copy: `docker cp` out, run the
  script, `docker cp` back, `docker restart searxng`; the original is kept as
  `searxng_settings.orig.yml`). Bing, braveapi and "duckduckgo web" still
  answer. Mojeek is enabled but returns `access denied` from this IP (0
  results), so it adds nothing; the pool stays bing + braveapi + duckduckgo
  web, with no further tolerant engine found yet. Open: whether the restart
  workaround is still needed (test `searxng_preflight.py --check` cold);
  `braveapi` is quota-limited, not CAPTCHA-limited.
- Docker restart policy set to `unless-stopped` — auto-starts on reboot:
  `docker update --restart unless-stopped searxng`
- `SEARXNG_URL` env var: `mercurymcp` (app4.py) and the new
  `get_fed_communications` tool (app2.py) both default to
  `http://localhost:8080` in code if the env var isn't set — safer than
  requiring explicit configuration. **`novamcp` (app3.py) previously
  defaulted to an empty string and required `SEARCH_PROVIDER=searxng` +
  `SEARXNG_URL` to be explicitly set as systemd service environment
  variables** — when missing, `nova_earnings_call.py`/`nova_legal.py`'s
  search silently fell through to calling DuckDuckGo directly instead
  of going through SearXNG. Fixed Aug 2026 via a systemd drop-in
  override (`~/.config/systemd/user/novamcp.service.d/override.conf`).
  Worth checking this pattern (missing env var → silent wrong fallback)
  if any MCP server's search behavior looks off after a deploy.

---

### Agent Profiles & Models

```
Agent    Profile     Model (as of Oct 26, 2026)         Role
──────   ─────────   ────────────────────────────────   ────────────────────────────
Jansky   default     z-ai/glm-5.3-flash                 Head of AI Operations
Jupiter  jupiter     deepseek/deepseek-v4.1-flash       Equity Research Analyst
Mercury  mercury     z-ai/glm-5.3-flash                 CCC + ETF Analyst
Nova     nova        z-ai/glm-5.3-flash                 Legal & Earnings Intel
Atlas    atlas       z-ai/glm-5.3-flash                 Macroeconomic Advisor
```

**Other Hermes profiles** (`hermes profile list`, Oct 26, 2026 — not part of
the weekly research run order; all gateways running):
```
Profile      Model                          Alias
──────────   ────────────────────────────   ───────────
fa           deepseek/deepseek-v4.1-flash   fa
neptune      deepseek/deepseek-v4.1-flash   neptune
venus        deepseek/deepseek-v4.1-flash   venus
orbit        google/gemma-4-26b-a4b-it      orbit
form_agent   qwen/qwen-image-3-pro          form_agent
tts_agent    google/gemini-3.1-flash-tts-preview   (none — created with --no-alias; TTS model/key only, see Text-to-Speech Service)
```
(`hermes profile list` truncates the DeepSeek name to `deepseek-v4.1-fla`;
`-flash` is confirmed for Jupiter (Oct 24 commit comment) and assumed for the
others — check each profile's `config.yaml` if it matters.)

**Model update, Oct 2026:** the research agents moved off the single
DeepSeek V4 Flash 0731 build. Jupiter is on DeepSeek V4.1 Flash; Jansky
(`default`), Mercury, Nova and Atlas are on Z.ai GLM 5.3 Flash. The
Reasoning-effort history below describes V4 Flash 0731 and the time up to
Sept 2026 — see the Oct 24 note at the end of that section for what
changed. Re-check the self-narration/rewrite behavior and JSON salvage
rate on the new models before assuming the old findings still apply; the
salvage layer stays in place regardless. (Jay, Oct 26: GLM 5.3 Flash and
DeepSeek V4.1 Flash have both been in use for at least the last two
weekly runs; Mercury and Atlas ran fine on GLM with `--reasoning high`.)

**Model history (through Sept 2026):** Owl Alpha (used through mid-2026) disappeared from
OpenRouter during a ~6-week gap in pipeline operation. DeepSeek V4 Flash
climbed from ~10th most-used model on OpenRouter to #1 over the same
period and was adopted pipeline-wide as the price/performance leader —
confirmed solid after 2 months of production use. When the pipeline
resumed after the 6-week gap, Jupiter's profile had not been updated
from V4 Flash 0423 to 0731 the way every other agent's had — an
oversight, not a deliberate choice. Fixed Aug 2026; all five agents now
run the same 0731 build. (Superseded Oct 2026 — see the model update above.)

**Reasoning effort — full history, since this went through several
incorrect theories before landing (Sept 2026):**

DeepSeek V4 Flash is a reasoning model. Long, dense outputs (Mercury's
CCC report, Jupiter's per-ticker analysis, the JSON-only ranking/trade
calls) have shown repeated corruption: garbled word fragments, stray
CJK/foreign-language tokens spliced into English prose, hallucinated or
drifted numbers, and — most distinctively — the model spontaneously
deciding mid-response that its own draft has errors and rewriting the
whole thing from scratch, which is what actually introduces the worst
corruption (confirmed directly in a real MGM ticker report: PEG ratio
flipped from 0.51 to 2.49 with garbled self-contradicting reasoning, a
fabricated "BlackRock -2.1%" institutional data point that didn't exist
in the source data, and a literal Vietnamese word — "đọc" — spliced
into English prose).

1. **First theory (wrong): `--reasoning low` would fix it** by reducing
   how many tokens the model spends on hidden reasoning before the
   visible output, leaving more room to finish. Applied to Mercury
   first, seemed to help — but this was very likely coincidental. A web
   search confirmed OpenRouter's own listing for this model states only
   **"high" and "xhigh" reasoning efforts are supported** — `low` was
   probably a silently-ignored no-op the whole time, for every agent it
   was applied to.
2. **Second theory: switch to `--reasoning high`** — the one setting
   actually confirmed supported for this model. Applied to all Jupiter
   calls (`weekly_research.py`, `sector_ranking.py` ×3) and Mercury's
   calls. This is a **real, confirmed-supported** setting, unlike `low`.
3. **`--reasoning high` fixed nothing for the strict-JSON calls, and
   made them worse.** Real debug captures showed Jupiter's sector
   ranking outright truncating mid-response under `high` (a JSON object
   missing a comma and never closing its brackets — consistent with
   reasoning tokens crowding out the output budget on a call that has
   zero tolerance for an incomplete response, unlike prose). **Removed
   `--reasoning high` from the two strict-JSON calls in
   `sector_ranking.py`** (`rank_sector()`, `pitch_trades_for_sector()`)
   — kept on prose calls (main Jupiter synthesis, Mercury synthesis,
   the delta-summary narrative).
4. **The self-narration/rewrite behavior itself turned out to be
   independent of the reasoning-effort setting entirely.** Debug
   captures showed the exact same behavior — a mid-JSON monologue
   ("Wait — I must correct the data above... Let me recount precisely
   from scratch") — occurring identically whether the reasoning flag
   was set or removed. A pre-existing docstring in `sector_ranking.py`'s
   JSON extractor even referenced this same failure mode occurring with
   a **different model** (MiniMax M2.7) months earlier — this appears to
   be a persistent, cross-model tendency, not something fixable by
   adjusting one parameter.
5. **Current approach: stop trying to prevent it, make extraction
   survive it.** Rather than continuing to chase a prompt/parameter fix
   for a behavior that resisted several attempts, built a bracket-depth-
   aware salvage extractor (`_salvage_ticker_entries()`) that finds and
   parses each individual `{"ticker": ...}` object independently,
   keeping whatever entries are intact and discarding only the ones
   that are actually corrupted — see Script Reference →
   `sector_ranking.py` and `jansky_review.py` below for the full
   implementation. This is the layer actually holding the pipeline
   together now, not the reasoning-effort setting.

**Current state:** `--reasoning high` on all prose calls (Jupiter main
synthesis, Mercury synthesis ×2, Mercury/Jupiter delta-narrative calls);
no reasoning flag on the strict-JSON calls (`sector_ranking.py`'s
ranking and trade-pitch calls never had one reliably — `jansky_review.py`'s
decisions call never had one at all). **Not fully resolved** — the
self-narration behavior still occurs periodically even with these
settings; the salvage layer is what's actually preventing data loss when
it does. Planning to experiment with a different model (Sept 2026) —
a one-off test run against a free OpenRouter model
(`nvidia/nemotron-3-ultra-550b-a55b:free`) produced a *different*, not
yet diagnosed failure (a fixed 91-character response, identical before
and after a retry, that never parsed) — deprioritized, not yet
investigated further.

**Oct 24, 2026 update (`ffa16e9`):** `--reasoning high` was removed from
the Jupiter calls (`weekly_research.py`, `sector_ranking.py`) and both
Mercury calls (`weekly_mercury.py`). The current Jupiter model
(deepseek-v4.1-flash via OpenRouter) rejects the flag with
`Error: invalid_params` and returns nothing. So the "Current state"
paragraph above is historical: there is now no `--reasoning` flag on any
Jupiter or Mercury subprocess call. Failed calls are now caught: a
summary under 800 characters (or "Summary unavailable") prints a failure
and the run stops after 3 in a row, instead of printing a green check for
a 61-character reply and continuing through 128 tickers. Thinking is
now set to **high inside Hermes Agent itself** (per profile), so the
per-call flag is not needed; this replaces the old note below that
`agent.reasoning_effort` set via `hermes config set` is not reliably read
(that finding was for the earlier Hermes/model combination). Mercury and
Atlas ran cleanly on GLM 5.3 Flash with the flag before it was removed.

**Other agent-level config keys like `max_tokens` and
`agent.reasoning_effort` are NOT reliably read** when set via `hermes
config set` on a profile (CLI warns "not a recognized config key...
bridged to the environment for skills/external tools" for both) — use
the `--reasoning` flag directly on each subprocess call instead of
trying to persist it in `config.yaml`.

**Agent memory notes:**
- Each agent's `MEMORY.md` is injected by Hermes CLI before `-z` prompts.
- Atlas's MEMORY.md must NOT describe her as producing two output files
  (YAML + prose) — this causes her to write a completion note instead of
  the actual briefing. Keep Atlas memory focused on analytical role only.
- All agent SOUL.md files should reference "128 stocks, 16 sectors" (not
  127/120/15) — updated across Atlas, Mercury, Jupiter, and Jansky in
  August 2026 when the watchlist grew to 128 (see Watchlist section).

---

### Central Configuration — `obsidian_config.json`

All pipeline-wide constants live in `stock_dashboard/obsidian_config.json`.
Scripts read this file at startup; hardcoded values are deprecated.

```json
{
  "trade_limits": {
    "min_trade_dollars": 250000,
    "max_trade_dollars": 1000000
  },
  "position_limits": {
    "max_etf_position_pct": 15.0,
    "max_equity_position_pct": 10.0
  },
  "cash_floor": {
    "min_cash_pct": 10.0
  },
  "staleness_thresholds": {
    "earnings_stale_days": 180,
    "legal_stale_days": 180
  },
  "summary_quality": {
    "min_summary_chars": 2000
  },
  "trade_feedback": {
    "feedback_persist_weeks": 2
  },
  "fragment_dir": "fragments",
  "mercury_allowed_etfs": ["IAU","BITQ","VDE","GLD","SLV","PDBC",
                            "DBA","USO","UNG","CPER","VNQ","IYR",
                            "XLRE","TLT","HYG"]
}
```

`trade_limits` also accepts two optional keys read by `sector_ranking.py`
(Nov 3, 2026): `max_weekly_pitches` (cap on Jupiter's equity **buys** per week;
Jay's value is 5; code default 7) and `max_weekly_reductions` (separate cap on
reductions/sells; defaults to `max_weekly_pitches` when absent).

Scripts reading obsidian_config.json: `sector_ranking.py`, `weekly_mercury.py`,
`jansky_review.py`, `pipeline_health.py`, `repair_summaries.py`

`tts_server.py` also reads an optional `"tts"` block (voices, chunking, retention — see Text-to-Speech Service) and writes back only the voice you pick in the dashboard.

**Note:** `nova_earnings_call.py`'s 85-day staleness window is hardcoded
in-script (`STALE_DAYS`), not read from `obsidian_config.json` — separate
from `earnings_stale_days` (180) above, which is `pipeline_health.py`'s
own (looser) threshold for flagging attention. The two thresholds are
intentionally different and not meant to be unified.

---

### Watchlist

**`watchlist.json`** — **128** tickers across 16 sectors (dynamic — no hardcoded counts):

```
Semiconductors (8): AVGO AMD QCOM MU INTC LRCX TXN CSCO
SaaS (8):           CRM ADBE NOW ADP ADSK DDOG IBM TEAM
Healthcare (8):     LLY NVO ABBV MRK PFE AMGN GILD UNH
Utilities (8):      PNW NEE SO DUK AEP SRE VST XEL
Packaging (8):      IP PKG SW AMCR BALL CCK AVY REYN
Casinos (8):        WYNN MGM LVS PENN FLUT GLPI BYD CZR
Banks (9):          JPM BAC C WFC USB HBAN MTB CFG V
Logistics (8):      FDX UPS JBHT EXPD CHRW LSTR GXO ODFL
Insurance (8):      MRSH CB PGR CI ELV ALL HUM MET
Mining (8):         BHP RIO SCCO NEM FCX AEM VALE B
Industrials (8):    CAT GE GEV RTX BA DE LMT HON
Energy (8):         XOM CVX COP FSLR EOG LNG DVN EPD
Restaurants (8):    MCD SBUX CMG YUM QSR DRI DPZ TXRH
Real_Estate (8):    WELL PLD EQIX AMT SPG DLR PSA CBRE
Retail (8):         BBY WMT COST HD TJX LOW CVS TGT
Mag7 (7):           AMZN NVDA AAPL MSFT GOOG TSLA META
```

**Change (August 2026): watchlist grew from 127 to 128 tickers.** `V`
(Visa) was added to the Banks sector — it was the one held Neptune
position not yet on the watchlist. Banks was the closest sector fit
given Visa's tight linkage to bank/payments flows, even though Visa is
a payments network rather than a depository bank. SOUL.md files for
Atlas, Mercury, Jupiter, and Jansky were all updated to say "128
stocks, 16 sectors."

**Also (August 2026): `ODFL` replaced `HUBG` in the Logistics sector.**
Reason not explicitly confirmed, but HUBG's known issues at the time
(Nasdaq deficiency, multi-year restatement, a pattern of repeated Form
12b-25 late-filing notices — see Legal Risk Landscape section) are a
plausible motivation. Treat as unconfirmed until stated directly.

**Removing/swapping a ticker (Sept 2026) — `nova_supplemental.json` does
NOT self-prune.** `research_*.json`/`rankings_*.json` rebuild fresh from
`watchlist.json` every run, so a dropped ticker just stops appearing next
week on its own — but `nova_supplemental.json` is a persistent,
incrementally-updated cache that keeps a removed ticker's old
earnings/legal records forever, which then keeps tripping Jansky's
staleness pre-checks on a name the pipeline no longer even researches
(this is exactly what happened to HUBG after the ODFL swap). New utility:
**`prune_stale_tickers.py`** — run once, right after editing
`watchlist.json`, to expunge any ticker no longer on the watchlist from
`nova_supplemental.json`. See Script Reference below for full details.
```bash
python3 prune_stale_tickers.py            # dry run — shows what would be removed
python3 prune_stale_tickers.py --apply    # actually writes the pruned file
```

Note: GOOGL removed (was duplicate of GOOG). Coverage: GOOG only.
GOOGL is still a holdings position — Jupiter sees both via `HOLDINGS_ALIASES`
in `weekly_research.py`:
```python
HOLDINGS_ALIASES = {
    "GOOG": ["GOOGL"],
    # "BRK.B": ["BRK.A"],  # add as needed
}
```

Ticker/sector counts are computed dynamically from `watchlist.json` throughout
the pipeline — no hardcoded values remain in any script.

---

### Quick Reference — Commands I Use Often

```bash
# Restart an MCP server after deploying a code change to its app{N}.py
# (Python only loads the module into memory at process start — a code
# change on disk does nothing until you restart the service.)
systemctl --user restart mercurymcp
systemctl --user restart webmcp
systemctl --user restart macromcp
systemctl --user restart novamcp
# give it ~2s to finish starting before hitting it with a script

# SearXNG down or a tool coming back suspiciously empty — restart and retest
docker restart searxng
sleep 15
curl -s "http://localhost:8080/search?q=Apple+earnings+press+release&format=json" | \
python3 -c "import sys,json; d=json.load(sys.stdin); print(f'Results: {len(d.get(\"results\",[]))}')"

# Probe SearXNG and restart it only if it returns nothing (Oct 26, 2026).
# Also prints which upstream engines are blocked and which answered.
python3 searxng_preflight.py            # probe, restart if empty, re-probe
python3 searxng_preflight.py --check    # probe only, never restart

# Text-to-speech (Oct 27, 2026) — on demand only, never part of the weekly run
python3 tts_probe.py                         # one short real call (~1 cent): checks model, key, voice, real cost
python3 tts_probe.py --list-voices           # voices OpenRouter reports for the model
python3 tts_server.py --show atlas           # print exactly what would be spoken + estimate (no API call)
python3 tts_server.py --show jansky
systemctl --user restart tts-server.service  # after editing tts_server.py
journalctl --user -u tts-server -n 50

# Read-only SEC / ETF diagnostics (talk only to sec.gov / Yahoo / issuer pages)
python3 diag_xbrl.py NEE                                  # newest filings + EPS/NI/revenue tags
python3 diag_xbrl.py NEE --scan +ElectricUtilityRevenue   # every 'Revenue' concept; +Name adds one
python3 diag_6k.py TICKER SINCE_DATE [LIMIT | EXACT_DATE] # foreign filers' 6-K scan (Nova's source)
python3 diag_strip6k.py 6K_DOC_URL                        # why a 6-K was rejected as "no results headline": cover strip + headline-test matches
python3 diag_6k_docs.py CIK YYYY-MM-DD                    # every 6-K a company filed that day: files, text length, financial terms, first 400 chars
python3 diag_etf_shares.py [TICKER ...]                   # which source gives ETF share counts
python3 diag_lag.py TICKER [TICKER ...]                   # is SEC's API behind the filings? (submissions vs companyfacts vs frames vs R pages)
python3 diag_rpage.py CIK ACCESSION                       # parse one filing's income-statement R page the way get_sec_earnings does
python3 diag_find.py FILING_URL ["regex" [hits [chars]]]  # Item 3 text + where litigation/contingency headings sit in a 10-K
python3 check_mcp_tool.py web get_legal_proceedings '{"ticker":"XOM","debug":true}'  # trace of every legal-extraction anchor tried

# After editing watchlist.json (dropping/swapping a ticker) — expunge its
# stale earnings/legal cache from nova_supplemental.json
python3 prune_stale_tickers.py            # dry run first
python3 prune_stale_tickers.py --apply

# Force-refresh a ticker's Nova earnings record even though it reads "current"
# (staleness check has no --force flag; reset call_date manually, then
# also clear the no-data cooldown fields if the record is in one)
python3 -c "
import json
d = json.load(open('nova_supplemental.json'))
d['TICKER']['earnings']['call_date'] = '2000-01-01'
d['TICKER']['earnings'].pop('last_search_attempted', None)
d['TICKER']['earnings'].pop('last_search_result', None)
json.dump(d, open('nova_supplemental.json', 'w'), indent=2)
"
python3 nova_earnings_call.py TICKER

# Preview trade settlement before committing it for real
python3 settle_portfolio.py --dry-run
python3 settle_portfolio.py
```

---

### Weekly Pipeline Run Order

```bash
# 0. Pre-flight health check (optional but recommended)
python3 pipeline_health.py
#    SearXNG preflight (Oct 2026): scraped engines get CAPTCHA'd/rate-limited and the
#    pool can empty out until the container restarts. Runs are manual, so run it first.
python3 searxng_preflight.py     # runs are launched by hand, so this is just step 0 of the manual sequence

# 0b. Refresh Neptune's price marks BEFORE the agents run (added Nov 23, 2026).
#    Mercury and Jupiter read neptune_holdings.json for position size, weight and
#    return. Until now the only price refresh was step 8, after Jupiter, so a week of
#    market moves left them on the previous settlement's marks (Nov 21: portfolio
#    $199.7M on stale marks vs $189.3M refreshed; Jansky found 10+ stale tickers, QCOM
#    return +9.9% shown vs -4.5%). Prices only; no trades are settled.
python3 settle_portfolio.py --skip-settlement

# 0c. Nova freshness gate, BEFORE Jupiter (added Dec 12, 2026). Run it, then run what it prints.
#    Prints ready-to-run commands for Nova legal records older than legal_stale_days (180) and
#    for stale earnings, oldest first, at most 10 names each per week (legal records cluster by
#    date, so a whole batch can expire at once; the rest wait for next week). Blank legal records
#    are never listed (blank is intentional). Saves nothing; the other checks need this week's run.
python3 pipeline_health.py --nova-only
#    then, for example:  python3 nova_legal.py S12 S11 S10     (the line it prints)
#                        python3 nova_earnings_call.py          (no args: self-gates at 85 days)

# 1. Macro research (Atlas + FRED + Fed Communications)
python3 weekly_macro.py

# 2. CCC + ETF research (Mercury + mercurymcp)
#    Also pitches ETF trades → trade_decisions.json["mercury"]
python3 weekly_mercury.py

# 2b. Earnings refresh (Nova) — runs BEFORE Jupiter (moved Oct 31, 2026)
#    Jupiter ingests Nova's earnings records, so a week with many reporters
#    (Oct 28-30) needs them refreshed first. Safe to run early: it works from the
#    watchlist and SEC filings, not from anything Jupiter emits.
python3 nova_earnings_call.py

# 3. Stock research — 128 tickers (Jupiter + all MCP tools)
#    Automatically runs sector_ranking.py as Pass 2
#      sector_ranking.py: rankings + Jupiter trade pitches → trade_decisions.json["jupiter"]
#    Rebuilds dashboard with all fragments after Pass 2
python3 weekly_research.py

# 4. Repair any broken/truncated summaries
python3 repair_summaries.py
#    Use --refetch for tickers with bad data (e.g. after connection drop):
python3 repair_summaries.py --refetch CVS TGT AMZN

# 5. Legal research for flagged companies (Nova)
python3 nova_legal.py 

# 6. (Earnings refresh moved ahead of Jupiter — see 2b. Use --stale-only here
#    only for an extra pass.)

# 7. Sector ranking repair (if sector_ranking.py failed mid-run)
python3 repair_sector_ranking.py             # auto-detect failed sectors
python3 repair_sector_ranking.py Utilities   # repair specific sector
python3 repair_sector_ranking.py --delta-only  # re-run delta + fragment only

# 8. Jansky 21-pass weekly review of all agent outputs
#    Pass 21 reviews trade pitches, approves/rejects, writes jansky_trade_feedback.json
python3 settle_portfolio.py --skip-settlement
python3 jansky_review.py
python3 settle_portfolio.py --dry-run    # preview first — recommended. 
python3 settle_portfolio.py              # then for real
#    Settling on a day other than the weekend? Price the fills at the previous Friday's
#    close, the usual convention (added Nov 28, 2026):
#      python3 settle_portfolio.py --as-of 2026-11-27 --settle-date 2026-11-28
#    then `python3 settle_portfolio.py --skip-settlement` to mark to the latest close.

# 9. Post-run health check
python3 pipeline_health.py
```

Refresh the dashboard after any standalone repair or fragment update:
```bash
bash rebuild_dashboard.sh
```

**Not a weekly step — run only after editing `watchlist.json`:** if a
ticker was dropped or swapped, run `python3 prune_stale_tickers.py --apply`
once to remove its now-orphaned earnings/legal records from
`nova_supplemental.json` (see Watchlist section and Script Reference
below). Skipping this doesn't break anything immediately, but the
removed ticker's stale data will keep tripping Jansky's staleness
pre-checks indefinitely.

**Note on step order (updated Oct 31, 2026):** earnings moved BEFORE Jupiter
(step 2b) — `nova_earnings_call.py` does not depend on Jupiter's output. Legal
(5) still runs AFTER Jupiter (step 3) intentionally — `nova_legal.py`'s flagging depends on
`NOVA_FLAG_DATA` that Jupiter emits when synthesizing each ticker's
summary. Running Nova before Jupiter in the same cycle would mean no
fresh flags exist yet for that week, forcing Nova to act on last week's
flags — considered and explicitly rejected as a reordering in August
2026 for this reason.

---

### Trade Recommendation System (since June 22, 2026)

Jupiter and Mercury pitch trade recommendations to Jansky each week.

**Flow:**
1. `sector_ranking.py` — Jupiter pitches equity trades per sector
2. `weekly_mercury.py` — Mercury pitches ETF trades
3. Both write to `trade_decisions.json` (Jupiter section + Mercury section)
4. `jansky_review.py` Pass 21 — Jansky reviews all pitches, approves or rejects
5. `jansky_trade_feedback.json` — Per-ticker feedback injected into next week's
   Jupiter/Mercury prompts so agents learn from rejections

**Trade action types:**
- `ADD_TO_POSITION` — ticker already held, add to existing position
- `NEW_POSITION` — ticker not held, open new position
- `REDUCE_POSITION` — ticker held, reduce or exit due to overbought/weakening thesis

**Trade constraints (enforced by Jansky):**
- Min trade size: $250,000
- Max trade size: $1,000,000
- Max single ETF position: 15% of portfolio
- Max single equity position: 10% of portfolio
- Cash floor: 10% minimum (Jansky warns and prioritizes if aggregate buys breach this)

**Weekly pitch cap and verdict rules (`sector_ranking.py` → `select_weekly_pitches`, Nov 3, 2026):**
- Buys (`NEW_POSITION`, `ADD_TO_POSITION`) and reductions (`REDUCE_POSITION`) are
  capped **separately**: top `max_weekly_pitches` buys and top
  `max_weekly_reductions` reductions by `_pitch_score`. Before, reductions
  competed with buys for the same slots (Oct 31 replay: PLD's reduction took a
  buy slot).
- **Exact ties (Dec 19, 2026, `_pitch_key`):** ties used to fall to input order, which is sector
  order (Dec 19: CAT, CBRE, TJX and MSFT all scored identically; MSFT and TJX lost only because Mag7 and
  Retail come last). Now: (1) pitch score; (2) a **buy prefers the smaller existing position**
  (`NEW_POSITION` counts as 0) and a **reduction prefers the larger one**, from the Neptune holdings'
  `market_value`; (3) ticker, so the result is deterministic. The cash-floor drop uses the same order.
- A buy on an **AVOID**-verdict name is dropped ("buy on an AVOID-verdict
  name"); a reduction on an **ACCUMULATE**-verdict name is dropped. WATCH names
  may still carry sell pitches (accepted for now — a "WATCH-TRIM" qualifier is
  the deferred option); a WATCH buy needs a score of at least 9.
- The cash-floor check counts every non-buy action as proceeds.
- Jupiter's prompt (which still says "about N trade pitches") is unchanged by
  design; the cap is applied after Jupiter answers. (Oct 31 replay in the
  sandbox; first live run is the next Jupiter run.)

**Jansky trade review (Pass 21):**
- Two-call approach: narrative review call + dedicated JSON decisions call
- JSON call returns `{"decisions": [{"ticker": "XYZ", "decision": "APPROVE|REJECT", "rationale": "..."}]}`
- Hard overrides: pre-flagged position limit breaches auto-rejected regardless of LLM output
- Feedback persists 2 weeks then pruned (`feedback_persist_weeks` in obsidian_config.json)

**`trade_decisions.json` structure:**
```json
{
  "jupiter": {
    "run_date": "2026-06-22",
    "trade_count": 34,
    "trades": [
      {
        "ticker": "AVGO", "action": "ADD_TO_POSITION",
        "dollars": 350000, "sector": "Semiconductors",
        "pitched_by": "jupiter", "rationale": "...", "conviction": "HIGH",
        "key_risk": "..."
      }
    ]
  },
  "mercury": {
    "run_date": "2026-06-22",
    "trade_count": 0,
    "trades": []
  }
}
```

Archive: previous week's `trade_decisions.json` copied to
`reports/trade_decisions_YYYYMMDD_HHMM.json` before overwrite.

---

### Dashboard Rebuild

After any standalone repair or fragment update, refresh the dashboard:

```bash
bash rebuild_dashboard.sh
```

The rebuild script loads all five fragments and regenerates `dashboard.html`.
Fragments are in `stock_dashboard/fragments/` (root copies kept in sync
for backward compat):

```
fragments/mercury_dashboard_fragment.html   CCC tab
fragments/jansky_dashboard_fragment.html    Jansky tab
fragments/sectors_delta_fragment.html       SECTORS + DELTA tabs
fragments/trades_dashboard_fragment.html    TRADES tab
fragments/etf_dashboard_fragment.html       ETF tab
```

Fragment architecture: each agent writes a self-contained HTML fragment;
`generate_dashboard()` in `weekly_research.py` assembles them all.

---

### Dashboard Tab Structure

```
Nav bar (left to right):
SECTORS | DELTA | OUTLOOK | CCC | JANSKY | TRADES | ETF | [128 ticker buttons]

SECTORS  — Jupiter forced-distribution sector rankings (16 sectors)
DELTA    — Week-over-week verdict/price/RSI/MA changes
OUTLOOK  — Atlas macro summary + Jupiter sector overview
CCC      — Mercury weekly CCC report (purple accent, ⚡)
JANSKY   — Jansky weekly review: posture badge, agent status cards,
           executive briefing, sector accordion, flags panel
TRADES   — Jupiter + Mercury trade pitches with Jansky APPROVE/REJECT decisions
ETF      — Mercury ETF watchlist (17 ETFs): data cards + Mercury commentary
[tickers]— Individual Jupiter stock reports (128 buttons)
```

Nav order is controlled by fragment injection sequence in `generate_dashboard()`:
1. Base dashboard JS builds ticker buttons and inserts OUTLOOK at position 0
2. Mercury fragment appends CCC button after OUTLOOK
3. Jansky fragment appends JANSKY button after CCC
4. Trades fragment appends TRADES button after JANSKY
5. ETF fragment appends ETF button after TRADES
6. sectors_delta_fragment inserts SECTORS at position 0, DELTA at position 1
   → Final order: SECTORS | DELTA | OUTLOOK | CCC | JANSKY | TRADES | ETF | [tickers]

Important: Fragment panel divs must use CSS class only (`class="ticker-panel"`)
with NO inline `style="display:none;"` — inline styles override CSS and cause
blank panels.

`generate_dashboard()` signature (weekly_research.py):
```python
generate_dashboard(data, date, macro_backdrop, macro_summary,
                   mercury_fragment, jansky_fragment,
                   sectors_delta_fragment, trades_fragment, etf_fragment)
```

---

### Script Reference

**`weekly_macro.py`**
- Calls **16** macromcp tools via SSE HTTP (FRED data + Fed Communications, Aug 2026)
- Builds `macro_backdrop.yaml` — injected into all Jupiter and Mercury prompts
- Calls `atlas -z prompt --reasoning <level if needed>` for weekly briefing
  (the `--skills hermes-cli` flag previously used here — and in every other
  agent subprocess call — was removed Aug 2026; see Hermes Agent
  Configuration section)
- SOUL.md is NOT prepended in `generate_summary()` — causes Atlas to write
  a completion note instead of the briefing. Prompt is self-contained.
- **New (Aug 2026): `get_fed_communications` tool** — searches FOMC
  statements, Fed official speeches, and major events (e.g. Jackson Hole)
  via SearXNG. Atlas's Section 1 (Rate & Monetary Policy) prompt
  instruction was updated to explicitly incorporate this qualitative
  signal when present, and to fall back to numeric-only analysis when
  the search returns nothing (Atlas correctly reports "no qualitative
  Fed signal available" rather than fabricating content — confirmed in
  testing). Was added specifically because Atlas previously had no way
  to surface an event like a Jackson Hole speech at all — every other
  Atlas tool is a numeric FRED/BLS/Treasury series, incapable of
  capturing a speech or statement itself.
- Outputs: `data/macro_YYYYMMDD_HHMM.json`, `macro_backdrop.yaml`,
  `macro_summary.md`

**`weekly_mercury.py`**
- Loads `macro_backdrop.yaml` and `neptune_holdings.json` at startup
- Reads `obsidian_config.json` for trade limits and ETF universe
- Calls 16 mercurymcp tools: forex, crypto, ETFs, energy, metals,
  agriculture, livestock, WASDE, crop progress, NOAA drought, COT, Baltic Dry
- Calls `mercury -z prompt --reasoning high` for CCC synthesis and ETF
  trade pitches — see Agent Profiles & Models → Reasoning effort for the
  full history (started at `low`, which was likely a no-op for this
  model; corrected to `high`, the actually-supported setting)
- Calls `pitch_etf_trades()` → writes Mercury section of `trade_decisions.json`
  - **Buy-only bias fixed (Sept 2026):** in ~8 weeks of live trading,
    neither Mercury nor Jupiter had ever pitched a single
    `REDUCE_POSITION` trade — only `ADD_TO_POSITION`/`NEW_POSITION`.
    Root cause: the JSON schema shown to the model only ever included a
    worked example for a buy-shaped action (`NEW_POSITION` here), never
    `REDUCE_POSITION`, and nothing in the prompt required active review
    of held positions for weakness. Fixed by adding a genuine
    `REDUCE_POSITION` example to the schema, an explicit instruction to
    review all 3 held ETFs (IAU, BITQ, VDE) for overbought/weakening
    signals before pitching, and language connecting cash-floor pressure
    directly to the need for reduce candidates (the portfolio can't fund
    every buy pitch without selling something first — see
    `sector_ranking.py` below for the identical fix applied to Jupiter).
    Not yet validated against a real pipeline run.
- Generates `fragments/etf_dashboard_fragment.html`
- Outputs: `data/mercury_YYYYMMDD_HHMM.json`, `mercury_latest.json`,
  `mercury_backdrop.yaml`, `mercury_summary.md`,
  `fragments/mercury_dashboard_fragment.html`,
  `fragments/etf_dashboard_fragment.html`

**`weekly_research.py`**
- Loads `macro_backdrop.yaml`, `nova_supplemental.json`,
  `neptune_holdings.json`, `jansky_trade_feedback.json`, and all fragments
- Runs 14 webmcp tools per ticker
- Calls `jupiter -z prompt --reasoning high` for stock summaries — see
  Agent Profiles & Models → Reasoning effort for the full history
- Nova earnings summaries are injected into Jupiter's prompt via
  `_build_nova_preamble()` **when present**, but nothing in Jupiter's
  prompt requires them — no numbered section references or depends on
  the earnings preamble the way Section 9 explicitly does for legal
  data. Nova earnings coverage is genuinely partial (see
  `nova_earnings_call.py` notes below); this was confirmed to already
  be a clean "nice to have" from Jupiter's side, requiring no prompt
  changes when coverage dropped.
- Holdings injection: if ticker is held in neptune_holdings, injects position
  details (shares, cost basis, market value, gain/loss) into prompt
- Alias support: `HOLDINGS_ALIASES = {"GOOG": ["GOOGL"]}` for dual-class shares
- Trade feedback injection: if ticker has Jansky feedback in
  `jansky_trade_feedback.json`, injects APPROVE/REJECT rationale into prompt
- Sector list and counts computed dynamically from `watchlist.json`
- Launches `sector_ranking.py` automatically as Pass 2
- After Pass 2 completes, rebuilds dashboard with all five fragments
- **Encoding fix (Aug 2026):** response parsing switched from `r.text`
  (which silently mis-decodes as Latin-1 when the MCP server's SSE
  response has no explicit `charset=`) to `r.content.decode('utf-8', ...)`
  — fixes box-drawing/em-dash mojibake (`â”€`, `â€"` etc.) that had crept
  into stored summaries. Same fix applied to `weekly_macro.py` and
  `weekly_mercury.py`.
- **Formatting template strengthened + self-correction rule added (Sept
  2026):** every section header standardized to `## N. SECTION NAME`,
  all data points required as vertical `-` bullets, and — the part that
  actually matters — an explicit instruction telling Jupiter to output
  the report **once, in a single pass**, with no self-critique or
  "corrected final version" step. Added directly in response to a real
  MGM ticker report where Jupiter decided mid-generation its own draft
  had errors and rewrote the whole thing, corrupting numbers (PEG ratio,
  2023 EPS), fabricating an institutional-ownership data point that
  didn't exist in the source, and splicing in a stray Vietnamese word.
  Did not fully eliminate the behavior (see Agent Profiles & Models →
  Reasoning effort) but is a real, still-standing mitigation.
- **Verdict badge parsing bug fixed (Sept 2026):** the dashboard's
  `verdictClass()`/`verdictLabel()` JS previously did a naive
  `.includes('ACCUMULATE')` substring search across a ticker's **entire**
  summary text, checked before `AVOID`/`WATCH`. This produced false
  positives whenever the prose discussed and explicitly *rejected* a
  verdict word (e.g. MU's own Section 13 said "...ACCUMULATE is wrong
  here" while giving an actual verdict of WATCH — the badge showed
  ACCUMULATE anyway, since the bare word appeared first in the text).
  Root cause confirmed unrelated to `sector_ranking.py`, contrary to
  initial suspicion. Fixed by parsing the actual "Overall Verdict" line
  via regex (`/Overall Verdict\**:?\s*(ACCUMULATE|WATCH|AVOID)/i`)
  instead of scanning the whole document for a bare keyword, with the
  old whole-text check kept only as a last-resort fallback if that
  specific line can't be found at all.
- **Harness noise stripping added (Sept 22, 2026):** Hermes CLI
  occasionally writes its own runtime/skill/memory-system status
  narration to stdout ahead of the actual report body — confirmed via
  real leaked text on 5 tickers in one run (PKG, CCK, REYN, AEP, XEL),
  e.g. `"Memory consolidation is blocked this turn (harness halt — PKG
  note will be saved next session). Skill loaded; its table format is
  superseded by the 13-section output spec in this prompt. Delivering
  the report now."` and `"Memory updated with the CCK stance. Here is
  the full analyst report."` — both saved verbatim as the start of the
  ticker's summary since `generate_summary()` previously trusted raw
  stdout as-is. This is harness/skill-system behavior, not something
  Jupiter's SOUL.md prompt controls (it already tells the model not to
  call tools). New `_strip_harness_noise()` anchors on the real report's
  structural start (`1. COMPANY OVERVIEW` — Section 1's fixed heading
  per the 13-section format) rather than matching exact wording, and
  drops anything noise-flagged ahead of it; a line-level fallback also
  runs for noise that isn't a clean leading block. Tested against both
  real leaked examples plus a clean report that legitimately discusses
  "memory" in ordinary prose (to confirm no over-stripping) — all three
  behave correctly. If a newly-observed noise phrase isn't caught, add
  it to `_HARNESS_NOISE_TRIGGER_RE`.
- **Section 13 stop-loss framing fixed (Sept 22, 2026):** the prompt told
  Jupiter to "include a one-line stop-loss thesis" with no guidance on
  what time convention to use. Flagged by Jansky on INTC — a stop
  written as "$95 daily-close" implies monitoring that doesn't exist,
  since this pipeline only reviews prices once a week; nothing would
  ever act on a daily-close break before the next Sunday run anyway.
  Added explicit instruction: frame the stop-loss thesis on a
  **weekly-close** basis (e.g. "reassess if the stock closes a full week
  below $X"), never daily-close or intraday. This is a written thesis in
  the report, not an executed order — `settle_portfolio.py` has no
  stop-loss logic of its own.
- Outputs: `data/research_YYYYMMDD_HHMM.json`, `dashboard.html`

**`sector_ranking.py`**
- Reads research JSON + `watchlist.json` + `neptune_holdings.json` +
  `obsidian_config.json` + `jansky_trade_feedback.json`
- Builds ~960-char briefs per ticker
- **Pass A:** Calls `jupiter -z prompt` for sector ranking — verdicts are
  no longer mechanically quota'd (see **Verdict ground-truth override**
  below); ranking/scoring/commentary are the only things actually left
  to the model now
  - The originally-reported "Retail sector broken sort" issue (Aug 2026)
    was never independently root-caused before the much larger JSON
    corruption problem below was found and fixed (Sept 2026) — likely
    the same underlying cause. Worth confirming resolved on the next
    live run rather than assuming.
- **Pass B:** Calls `pitch_trades_for_sector()` per sector → Jupiter pitches
  ADD/NEW/REDUCE trades with full holdings context
  - **Buy-only bias fixed (Sept 2026):** see `weekly_mercury.py` above
    for the shared root cause — the JSON schema only ever showed a
    buy-shaped worked example, and the rules literally said 'Be
    explicit: "I recommend we buy $X of TICKER because..."' with no
    reduce-equivalent phrasing. Fixed with a genuine `REDUCE_POSITION`
    example, action-neutral phrasing guidance, a required instruction to
    review every held ticker in the sector for overbought/weakening
    signals before pitching, and explicit language connecting cash-floor
    pressure to the need for reduce candidates. Not yet validated
    against a real pipeline run.
- Writes `trade_decisions.json["jupiter"]` (archives previous week first)
- Computes delta tracker vs previous week
- Writes `fragments/sectors_delta_fragment.html` (combined SECTORS + DELTA)
- Archives fragment to `reports/sectors_delta_fragment_YYYYMMDD_HHMM.html`
- Run `rebuild_dashboard.sh` after standalone run to refresh HTML

**JSON reliability overhaul (Sept 2026)** — both the ranking and
trade-pitch calls in this file went through a multi-stage debugging
saga; final state:
- **`--reasoning high` removed from both JSON calls** (kept on the prose
  delta-summary call) after direct debug-file evidence showed it causing
  outright truncation — a response missing a comma and never closing
  its brackets, consistent with reasoning tokens crowding out a fixed
  output budget on a call that has zero tolerance for an incomplete
  response.
- **Explicit anti-hedging instructions added to both JSON prompts**
  ("CRITICAL: Output ONLY the JSON object... do not hedge, re-examine,
  or 'actually, let me reconsider' any value after writing it") —
  targeted a confirmed self-narration leak into JSON output (a real
  debug capture showed a stray `"really."` plus duplicate empty keys and
  literal `"..."` inside a trade pitch's `risks` array).
- **This alone did not fully suppress the behavior.** A later debug
  capture showed something more severe — a full English paragraph
  ("Wait — I must correct the data above... Let me recount precisely")
  spliced directly into what should have been pure JSON, breaking the
  structure entirely. This confirmed the self-narration tendency is not
  reliably preventable via prompt instructions alone for this model.
- **`_salvage_ticker_entries()` added** — a bracket-depth-aware (not
  regex-greedy) scanner that finds every individual `{"ticker": ...}`
  object in a raw response and parses each one independently, keeping
  whatever entries are structurally intact and discarding only the ones
  that are themselves corrupted, rather than losing the whole sector to
  one broken entry or a narration monologue elsewhere in the response.
  Wired in as `_extract_json()`'s Strategy 4 (last resort, only after
  raw parse / markdown-fence extraction / first-`{`-to-last-`}` scan all
  fail). Returns `{"_salvaged": True, ...}` so callers can flag partial
  results distinctly from full successes.
- **`_validate_ranking()` gained a completeness check** (`expected_count`
  param) — previously only checked that *present* entries had non-empty
  `strengths`/`risks`, which would silently accept a salvaged ranking
  missing several tickers entirely as "valid." Now a short ticker count
  also triggers the retry-with-arrays attempt.
- **`save_debug()` now overwrites per run instead of appending forever**
  — the debug files had been silently accumulating every failure since
  June, meaning a fresh failure's actual cause was buried under months
  of unrelated old errors. This directly interfered with diagnosing the
  real issue once and is worth remembering if debug output ever looks
  confusing again.
- **Validated (Sept 2026):** after all of the above, a live re-run on
  the four previously-worst sectors (Packaging, Logistics, Mining,
  Healthcare) succeeded cleanly with all 8 tickers present in each and
  zero salvage needed. A single clean run is not proof the underlying
  model behavior is gone — treat as "defenses working," not "root cause
  fixed," and watch for recurrence.
- The identical `_salvage_ticker_entries()` function now also exists in
  `jansky_review.py` (see below) — **duplicated, not shared**, since
  these are independent top-level scripts with no shared library. Any
  future fix to this function needs to be applied in both places.

**Verdict ground-truth override (Sept 2026)** — separate from the JSON
reliability work above; this fixed a real desync Jansky's own executive
briefing flagged (48% verdict/summary mismatch across sectors, 28
dangerous-direction cases — e.g. a stock whose own analyst summary said
AVOID ranked as ACCUMULATE). Root cause: `rank_sector()`'s prompt builder
carried a hardcoded **"MANDATORY VERDICT DISTRIBUTION"** block that forced
roughly 1-2 ACCUMULATE / N-3 WATCH / 1-2 AVOID on every ~8-stock sector
regardless of what each ticker's own Jupiter summary actually concluded —
so the ranking call was re-deriving (and frequently overriding) a verdict
that had already been decided elsewhere, independently, by a different
Jupiter call.
- Added `extract_summary_verdict()` — regex-parses the ticker's own
  summary for its stated `Overall Verdict:` line (ACCUMULATE/WATCH/AVOID)
  and treats that as ground truth.
- `build_brief()` now tags each per-ticker brief with
  `[Analyst Verdict: {stated_verdict}]` pulled from that regex.
- Removed the forced-distribution block entirely. `rank_sector()` now
  takes a `verdict_map` (ticker → stated verdict) built in `main()`
  alongside the briefs, and the prompt instructs the model: **"EACH
  STOCK'S ANALYST VERDICT HAS ALREADY BEEN DECIDED — DO NOT CHANGE IT"** —
  the model only ranks, scores, and writes commentary consistent with the
  given verdict.
- Added a hard post-processing override right before the ranking is
  returned: any ticker with a known ground-truth verdict gets that
  verdict force-set on the output regardless of what the LLM wrote (with
  a console warning logged whenever an override actually fires); a
  ticker with no stated verdict and an invalid LLM verdict defaults to
  WATCH rather than being left malformed.
- **Confirmed working live (9/21/26 run):** near-total WATCH distribution
  across all 16 sectors (only AVGO/TXN/SW/DVN as ACCUMULATE, only
  BYD/CHRW/BA as AVOID) with **zero override warnings printed** — meaning
  the model's own output already matched ground truth every time this
  run. Validated as correct behavior per Jupiter's "be stingy with
  ACCUMULATE" prompt instruction and the macro stagflation backdrop, not
  a bug — a dramatic change from the old mechanical 2/4/2-per-sector
  split, which is exactly the point.

**`repair_sector_ranking.py`**
- Surgical repair tool for failed sector rankings (companion to repair_summaries.py)
- Auto-detects failed/missing sectors or repair by name
- Re-runs rank_sector() and pitch_trades_for_sector() for failed sectors only
- Patches trade_decisions.json for repaired sectors
- Always re-runs delta tracker and rewrites fragment
- Usage:
  ```bash
  python3 repair_sector_ranking.py                    # auto-detect
  python3 repair_sector_ranking.py Utilities          # specific sector
  python3 repair_sector_ranking.py --delta-only       # fragment only
  python3 repair_sector_ranking.py --no-trades Util   # ranking only
  python3 repair_sector_ranking.py --dry-run          # preview
  ```

**`repair_summaries.py`**
- Reads `min_summary_chars` from `obsidian_config.json` (default 2000)
- Auto-detects broken summaries AND bad data (stub MCP responses < 250 chars)
- Flags bad-data tickers and recommends `--refetch` when detected
- `--refetch`: re-calls `research_ticker()` to re-fetch all MCP data before
  regenerating summary — use after internet connection drops mid-run
- Patches data and/or summary in-place into existing research JSON
- Imports `generate_summary()` directly from `weekly_research.py`, so it
  automatically inherits any fix made there (e.g. the `--skills hermes-cli`
  removal, Aug 2026, fixed a batch of failures here with zero changes to
  this file itself)
- **Fixed a false-positive (Aug 2026):** `"timed out"` was previously in
  `BROKEN_SIGNATURES` (the substring list `is_broken()` scans for). A
  perfectly healthy, complete summary that happened to *discuss* a
  different agent's (Nova's) timeout in its own prose — a legitimate,
  correct observation — tripped this check and got endlessly re-flagged
  as broken on every run, even though the length and verdict checks
  would have passed it cleanly on their own. Removed `"timed out"` from
  the signature list; the other two checks (length, missing verdict)
  already cover genuine generation failures without this false-positive
  risk. Worth remembering `Report complete and saved to` and
  `Let me produce the full` in the same list are the same *shape* of
  risk (bare substring match) — not known to have misfired yet, but not
  proven safe either.
- Usage:
  ```bash
  python3 repair_summaries.py                          # auto-detect broken
  python3 repair_summaries.py --refetch CVS TGT AMZN  # full data refetch
  python3 repair_summaries.py LOW                      # summary-only repair
  python3 repair_summaries.py --dry-run                # preview
  ```

**`nova_legal.py`**
- Reads latest research JSON, finds tickers with `needs_research: true`
  (from Jupiter's `NOVA_FLAG_DATA` in each ticker's summary)
- Skips tickers with current Nova legal records (within `legal_stale_days` from `obsidian_config.json`,
  180; one definition shared via `staleness.py`, Dec 12 2026. It was a hardcoded 90 in this file and in
  `weekly_research.py`, so records 91-180 days old were re-researched and shown to Jupiter as stale.)
- Default mode is event-driven: Jupiter-flagged names whose record is still current are NOT
  researched; the script prints Jupiter's flag reason for each and suggests `--force` (show and suggest).
  Stale records are refreshed by the pre-Jupiter gate (`pipeline_health.py --nova-only`, step 0c).
- `--dry-run` lists who would be researched and why, without running anything or writing.- Runs a 6-tool legal pipeline per ticker: **web_item3** (webmcp's `get_legal_proceedings`,
  Nov 7 2026 — Jupiter's extractor, which follows Item 3 to the note / MD&A section it points
  at), deep_sec (novamcp's separate `get_legal_proceedings_deep`), news, court, sec_enforce,
  doj. When web_item3 extracted text, Nova's synthesis reads it first (up to 7,000 chars),
  then up to 3,000 chars of the deep text; if webmcp errors or says "could not be extracted"
  the deep text is used alone. The synthesis window is 11,000 chars (was 8,000).
  The deep extractor returned only the Item 3 stub for LSTR and ran into Items 4-5 for DLR.
- Calls `nova -z prompt` for synthesis
- Saves to `nova_supplemental.json` with risk_level and research_confidence
- **Confirmed genuinely flag-driven, not blanket-researching everyone**
  (Aug 2026 investigation) — 51 of 128 tickers had legal records after
  ~2 months of weekly runs, consistent with organic accumulation via
  occasional real flags, not a "research everyone every week" pattern.
  A low flag count in any given week (e.g. only 1 ticker) is not
  inherently a bug.
- Correctly handles foreign private issuers (Form 20-F filers like VALE,
  NVO) via `sec_deep_result`'s "DEEP EXTRACTION" path — confirmed with
  real examples, not just 10-K filers.
- **Open issue (Aug 2026, not yet fixed):** the same encoding bug fixed
  in `weekly_macro.py`/`weekly_mercury.py`/`weekly_research.py` (see
  above) is still present in `app3.py`'s raw-field HTTP fetches — mojibake
  (`â”€`, `â\x80\x94` etc.) visible in `sec_deep_result` and
  `sec_enforcement_raw` fields in `nova_supplemental.json`. Does NOT
  currently leak into Jupiter's context (only the clean
  `nova_legal_summary` field gets injected via `_build_nova_preamble()`),
  so this is data-hygiene severity, not correctness-critical — but worth
  the same `r.content.decode('utf-8', ...)` fix eventually.
- Usage: `python3 nova_legal.py` or `python3 nova_legal.py HUBG CHRW`; named tickers whose
  record is current are still skipped — add **`--force`** to redo them (e.g. after an extractor
  fix): `python3 nova_legal.py --force PNW JBHT ...`. Nov 7 2026 redo of 14 tickers
  (PNW JBHT LSTR GXO CB CI GE DE COP EOG TXRH WELL DLR CBRE) followed by
  `python3 repair_summaries.py --refetch` for the same list; use `--refetch`, not the
  summary-only command Nova prints, so the research data's own 10-K legal text is replaced too.
- **Input limits (Nov 9 2026):** Nova's synthesis sees the webmcp 10-K legal text up to 26,000
  chars (`_web[:26000]`) plus 2,000 of novamcp's secondary text, inside a 29,000-char cap on that
  prompt section. The first version cut at 7,000 and dropped Aetna, the product-liability class
  and the Texas qui tam for GILD. webmcp's own extraction stops near 25,000 chars (some
  tickers sit right at that edge); that source limit is separate and untouched.
- **`--force` replaces the flag context** with "Manually specified via CLI". Prior flag detail is
  not carried over, so a forced re-run depends on the fresh text and news alone.

**`nova_earnings_call.py`**
- Researches earnings calls for stale/pending tickers (85-day window, `--stale-only`)
- **SEC-first earnings source (Oct 24, 2026):** `research_earnings()` now
  asks novamcp's `get_sec_earnings_release` for the company's own
  earnings release *before* any web search. US filers: the newest 8-K
  with Item 2.02 and its EX-99.1 exhibit (`340f291`). Foreign private
  issuers (VALE, RIO, NVO, AEM, ...): the 6-K scan (`5a8ed17`).
  - Freshness thresholds: `SEC_FRESH_DAYS=135` (8-K) and
    `SEC_FRESH_DAYS_6K=200` (6-K). Inside the threshold the SEC release
    is used and web search is skipped; outside it, the SEC release is
    kept as one candidate alongside web results (an old SEC candidate
    survives a web failure).
  - The filing's own date is authoritative for `call_date` (shown to the
    model as "VERIFIED from SEC filing metadata").
  - `source` is now `sec_8k` / `sec_6k` / `web_search`. A release has no
    Q&A and no management tone, and `weekly_research.py`'s
    `_build_nova_preamble` says so: it labels such records as company
    press releases and tells Jupiter not to cite analyst pushback.
  - Recast/supplement filings (restated comparatives, historical
    reclassifications) are rejected with specific reasons logged;
    exhibit discovery goes through each filing's `index.json` by size.
  - 6-K details: cover-page boilerplate is stripped (`_strip_6k_cover`);
    filings are scanned in name-hint order, capped at 60 filings / 100 s;
    non-HTML files over 1.2 MB and HTML over 9 MB are skipped, but a
    large HTML document is read (Oct 31: AEM's Q3 report is 3.35 MB, RIO's
    H1 report `rio-20260630_d2.htm` 3.07 MB with no results hint in its
    name; only XBRL `R*.htm` pages and indexes are excluded); a "strong"
    results headline is required. The earlier weak fallback (it returned BHP's cover page)
    was removed, so **BHP stays on web search**.
  - **Headline window (Nov 7, 2026):** the "strong headline" words are searched
    in the first 1,500 characters of the stripped text; the annual-report /
    sustainability / climate / 20-F blockers still look at the first 600. Novo's
    Q3 6-K has a long investor-relations header, so "Financial report for the
    period..." starts at offset 587 and ends at 603, three characters past the old
    600-character window; NVO stayed on its August record for a week. The
    `SKIPPED_NEWER` line now shows the first 100 characters of a rejected text.
  - `call_tool` forces `r.encoding = "utf-8"` (requests guessed Latin-1
    for the SSE stream and produced mojibake).
  - Staleness (`earnings_is_current`) is keyed on `call_date`, not
    `research_date`, so a record saved on Oct 24 does not block a refresh
    when the company reports again after 85 days. Gap: a company that
    reports again *within* 85 days of its last call is skipped until the
    window passes (lowering `STALE_DAYS` to ~75 would close it; not done).
- **Search backend (Aug 2026):** now routes through SearXNG (was silently
  calling DuckDuckGo directly — see `novamcp` env var fix above). A paid
  Brave Search API key (`braveapi` engine) was added mid-August for
  reliability. Cost was measured directly (~$2 for a full
  `nova_earnings_call.py --stale-only` run) and judged well worth it —
  kept in active use.
- **Domain handling:** `businesswire.com`, `seekingalpha.com`, and
  `fool.com` are all **excluded** from candidates. `businesswire.com`
  was confirmed dead via direct browser check on AAPL's earnings URLs
  (spanning 2020-2026, all removed). `seekingalpha.com`/`fool.com` are
  excluded because `fetch_url_text` (even via the Jina Reader fallback
  below) cannot extract usable text from either site — JS-rendered pages
  that return empty/near-empty content to a non-browser fetch. All three
  exclusions remain in place; none have been re-enabled.
- **`fetch_url_text` fallback:** when the primary fetch returns "No
  readable content found" (a JS-rendered page a static HTML fetch can't
  see into), the tool now retries via **Jina Reader** (`https://r.jina.ai/
  <url>`) — a free, no-API-key-needed service (~20 req/min) that renders
  in a real headless browser server-side. Confirmed this correctly
  distinguishes a genuinely JS-blocked page from a page that's simply
  dead/removed (the latter fails identically through Jina too).
- **Search reliability fixes (Aug 2026):**
  - Company name is now quoted as an exact phrase in search queries
    (`"Advanced Micro Devices, Inc." Q2 2026 ...`) — unquoted, generic
    boilerplate like "Q2 2026 earnings results" (which appears in every
    company's press release title) was outranking the actual target
    company's own release.
  - Quarter-guessing (`_recent_quarters()`) had an off-by-one: it
    included the *current, still-open* quarter as its first guess,
    wasting one of two attempts on a search that can never succeed.
    Fixed to start from the most recently *completed* quarter.
  - `parse_call_date()` previously accepted any `\d{4}-\d{2}-\d{2}`-shaped
    match with no sanity check — matched an article ID digit sequence
    once, producing `call_date: "3338-08-04"`. Now validates the parsed
    year against a plausible range (2015–current+1) and tries every
    regex match per pattern (not just the first), plus added support for
    abbreviated month names (`"Aug. 04, 2026"`) which the original regex
    set didn't handle at all.
  - A single retry with an 8-second delay was added around the whole
    search→picks sequence — SearXNG engine suspensions were directly
    observed clearing within minutes mid-session, so a short delay can
    recover from transient unavailability instead of permanently
    failing a ticker with perfectly good underlying data.
  - The search/pick step now prints the full numbered candidate URL
    list before Nova's pick decision (previously only Nova's final
    reasoning was visible), and fetch failures now print the actual
    reason (404/403/paywall/Cloudflare-challenge/"too short" with a
    content snippet) instead of a bare `✗` — both added specifically to
    make future failures diagnosable without re-deriving root cause from
    scratch each time.
- **Self-admitted-failure check (Aug 2026):** Nova's synthesis can
  produce a well-formed `CALL_DATE`/`FISCAL_QUARTER` pair while its own
  prose honestly states it had nothing real to work from (e.g. "Cannot
  be assessed — no actual transcript content was retrieved," from a
  JS-rendered IR hub page that passed the length check but contained no
  substance). This combination previously passed every other check and
  got saved as a healthy `current` record. Now scans the synthesis
  output for a short list of self-admitted-failure phrases before
  saving; on a match, treats it as `no_data` instead. Narrowly scoped to
  this synthesis output only, not a broad ban.
- Date sanitization (`_sanitize_sort_date()`) rejects future dates and
  pre-2020 dates from sort/selection order (predates and is complementary
  to the `parse_call_date()` fix above)
- **Failed-search tracking + retry cooldown (Sept 2026):** roughly half
  the watchlist (66 of 128 tickers, at the time this was measured)
  consistently has no findable earnings source via wire-service search —
  re-attempting these every week wasted Brave API calls for no benefit.
  Two changes: (1) every `no_data` outcome now writes
  `last_search_attempted`/`last_search_result: "no_new_data_found"` into
  the ticker's existing `earnings` record, without touching its
  `call_date`/summary from the last real success; (2)
  `earnings_is_current()` treats a `no_new_data_found` result within the
  last `NO_DATA_RETRY_DAYS` (30, separate constant from `STALE_DAYS`) as
  "current" and skips re-attempting, regardless of how stale `call_date`
  has become. Console output now separately reports how many skipped
  tickers are "current within 85 days" vs. "no-data cooldown within 30
  days." A ticker that later gets a real success doesn't explicitly
  clear these fields — harmless, since a fresh `call_date` satisfies the
  normal check regardless, just slightly untidy leftover data.
- **`jansky_review.py`'s stale-earnings flags now respect this
  cooldown too** — see that entry below. A ticker Nova has genuinely
  already checked this week no longer gets flagged as urgently stale
  just because `call_date` itself is old.
- Saves `call_date`, `fiscal_quarter`, `research_date`, `nova_earnings_summary`
- Usage:
  ```bash
  python3 nova_earnings_call.py                   # full watchlist
  python3 nova_earnings_call.py --stale-only      # stale/pending only
  python3 nova_earnings_call.py AMD MSFT ...      # specific tickers (bypasses staleness check)
  ```
- **If a ticker's record needs forcing to re-research** despite showing
  as "current" (e.g. to test a fix, or to correct a bad `call_date`),
  the staleness check has no `--force` override — directly reset the
  stored `call_date` to something clearly old first:
  ```python
  import json
  d = json.load(open('nova_supplemental.json'))
  d['TICKER']['earnings']['call_date'] = '2000-01-01'
  json.dump(d, open('nova_supplemental.json', 'w'), indent=2)
  ```
  then re-run with the ticker specified explicitly. Note: this alone
  isn't enough if the record is in no-data cooldown — also clear
  `last_search_attempted`/`last_search_result`, or the cooldown check
  will still skip it.

**`prune_stale_tickers.py`** (new, Sept 2026)
- Standalone maintenance utility — not part of the weekly run order, run
  manually right after editing `watchlist.json` to drop or swap a ticker
- Purpose: `nova_supplemental.json` is the one persistent,
  incrementally-updated cache in the pipeline that doesn't self-prune
  (unlike `research_*.json`/`rankings_*.json`, which rebuild fresh from
  the current watchlist every run) — so a removed ticker's stale
  earnings/legal records otherwise linger indefinitely and keep tripping
  Jansky's staleness pre-checks on a name the pipeline no longer even
  researches. This is exactly what happened to HUBG after the ODFL swap.
- Flattens `watchlist.json`'s sectors into one set of active tickers,
  diffs against `nova_supplemental.json`'s keys, and removes any record
  whose ticker is no longer active
- Dry-run by default (shows what would be removed, with company name and
  which data types — earnings/legal — each stale entry has); `--apply`
  required to actually write
- Backs up `nova_supplemental.json` to
  `backups/nova_supplemental_{YYYYMMDD_HHMM}_pre_prune.json` before any
  destructive write (kept, not deleted, per convention)
- Same atomic `.tmp` + `os.replace()` write pattern as `app3.py`'s own
  `_save_nova_json()`
- Usage:
  ```bash
  python3 prune_stale_tickers.py            # dry run
  python3 prune_stale_tickers.py --apply    # actually remove stale records
  ```
- **Confirmed working live (9/21/26):** ran after the HUBG→ODFL
  watchlist swap; found exactly 1 stale ticker (HUBG), backed up, removed
  it, 128 active records remained.

**`jansky_review.py`**
- 21-pass weekly review of all agent outputs
- Pass 1: Atlas macro review
- Pass 2: Mercury CCC review
- Pass 3: Nova legal & earnings review (with Python pre-checks)
- Passes 4-19: Jupiter sector reviews × 16 (full summaries per ticker)
- Pass 20: Cross-agent synthesis + Rankings + Delta
- **Pass 21: Trade review**
  - Reads `trade_decisions.json` (Jupiter + Mercury pitches)
  - Two-call approach: narrative review + dedicated JSON decisions call
  - Enforces trade limits, position limits, cash floor from `obsidian_config.json`
  - Writes approved/rejected decisions to `jansky_trade_feedback.json`
  - Generates `fragments/trades_dashboard_fragment.html`
  - **Stateless second-call context bug (Sept 2026, distinct from the
    JSON reliability overhaul below)** — a real run rejected 34/34
    pitched trades with **identical boilerplate rationale text on every
    single ticker** ("Review data from the prior turn is not present in
    this context..."). Root cause: `_call_jansky()` is a stateless
    one-shot `subprocess.run(["jansky", "-z", prompt], ...)` call with
    zero continuity between invocations — but the second (decisions-
    JSON) call's prompt falsely opened with "You just reviewed {N} trade
    pitches..." / "Base your decisions on the review you just
    completed," even though that call has no access whatsoever to the
    first call's `notes` output. Fixed by embedding the actual narrative
    review text (`notes`) directly into the second prompt's body, with a
    comment documenting the stateless-call root cause so it isn't
    reintroduced. **Confirmed working live (9/21/26 run):** 24 approved /
    3 rejected (CCK, MCD, DLR), each with genuinely distinct, specific
    per-ticker rationale (e.g. AVGO: "Best long add of the week: 18.45x
    forward vs 45.67x trailing, PEG 0.35..."). Cash-floor logic also
    confirmed working correctly in the same run (warned that approving
    all $10.9M of buy pitches would drop cash to 7.4%, below the 10%
    floor, and selectively approved 24 of 27).
  - **JSON reliability overhaul (Sept 2026)** — this call was far more
    fragile than `sector_ranking.py`'s (only 2 parse attempts, no retry
    call, no salvage) before being brought up to the same standard:
    - Real-world failure directly observed: the decisions call returned
      unparseable JSON with **no retry attempt at all**, defaulting 22
      of 24 real trade decisions to `PENDING` for the week (only the 2
      Python-pre-flagged hard-override rejects survived).
    - Added a retry with a stricter re-prompt (same pattern as
      `sector_ranking.py`) when the first attempt is incomplete.
    - Added the same `_salvage_ticker_entries()` bracket-depth-counting
      function (duplicated from `sector_ranking.py`, not shared — see
      that entry above) as a last-resort fallback.
    - **A second, distinct failure mode surfaced after the above fix**:
      a response that parsed as syntactically valid JSON, but contained
      decisions for only 2 of 24 tickers (the same 2 pre-flagged ones) —
      Jansky simply ignored the instruction to decide on all 24. Because
      this "succeeded" at parsing, the retry never fired. Fixed by
      requiring `len(parsed_map) >= expected_count` for full success,
      not just a non-empty result — a short result now also triggers
      the retry, and results from the original and retry attempts are
      **merged (union)** rather than the retry replacing the original,
      since either attempt may cover a different subset of tickers.
    - Console output now distinguishes a full parse (`✓ N decisions
      parsed`), a short/partial result after all recovery attempts
      (`⚠ N of M decisions — rest PENDING`), and complete failure (`✗
      JSON parse failed — all PENDING`) — previously only the last two
      states were distinguishable.
    - **One-off test with a different model** (`nvidia/nemotron-3-ultra-550b-a55b:free`
      via OpenRouter, free tier, tried specifically because of the
      ongoing DeepSeek V4 Flash 0731 JSON corruption issues) produced a
      **third, different failure**: a fixed 91-character response,
      identical before and after the retry, that never parsed as JSON.
      Not yet diagnosed — the raw response text was never captured
      (this call doesn't save a debug file the way `sector_ranking.py`'s
      does) and wasn't preserved in terminal scrollback either.
      Deprioritized; worth adding debug-file saving here too if this is
      revisited.
- Reads `obsidian_config.json` for all thresholds (no hardcoded values)
- Reads `neptune_holdings.json` for full portfolio context in synthesis + trade review
- **Nova earnings staleness bullet removed from SOUL.md (Aug 2026):**
  since `nova_earnings_call.py`'s coverage is now intentionally partial
  (see above), Jansky no longer flags stale/missing Nova earnings
  records as a data-quality gap — that bullet was deleted outright
  (not reworded) from the "data gaps that degrade research quality"
  list in Jansky's SOUL.md. Jansky still flags stale Nova *legal*
  records (the pre-existing, unchanged bullet for that).
- **Stale-earnings flag now respects the no-data retry cooldown (Sept
  2026):** added a shared `_earnings_recently_attempted()` helper
  checked at all four places Jansky evaluates earnings staleness (Pass
  3's console flag, the per-ticker sector-review cross-reference, and
  the final report JSON recompute) — if Nova genuinely attempted a
  search within the last ~7 days (regardless of whether it found
  anything), the staleness flag is suppressed even though `call_date`
  itself may still be old. Fixes a real case: Jansky was recommending
  "run nova_earnings_call.py HUBG" on a ticker that had already been
  checked that same week and had nothing new available (compounded by
  HUBG having since left the watchlist entirely — see Watchlist section
  for the ODFL swap).
- **Cooldown window mismatch fixed (Sept 22, 2026) — this is what was
  actually behind Jansky's "run nova_earnings_call.py on 7 high-risk
  names" recommendation, none of which were for lack of trying.** The
  fix directly above used a flat 7-day window for *any* recent attempt,
  but `nova_earnings_call.py`'s own no-data cooldown
  (`NO_DATA_RETRY_DAYS`) is **30 days**, not 7 — so for a ticker Nova had
  already checked 8-29 days ago and found nothing (still well within its
  own freeze), Jansky kept recommending a re-run it knew would be a
  no-op. `_earnings_recently_attempted()` now checks
  `last_search_result == "no_new_data_found"` specifically and applies
  the matching 30-day window (`NOVA_NO_DATA_RETRY_DAYS`, kept in sync
  with `nova_earnings_call.py`'s constant by comment) in that case,
  falling back to the original flat 7-day window otherwise.
- **`_check_stale_language()` self-confirming false positive fixed (Sept
  22, 2026)** — the root cause feeding the cooldown-mismatch symptom
  above. Five of the ten `STALE_LANGUAGE` trigger phrases ("pre-dates",
  "ignored", "superseded", "discard", "not used") were *also* listed in
  `DATA_QUALITY_CONTEXT`, the list meant to confirm a genuine flag. Since
  a phrase always sits inside its own 120-char context window, each of
  these five self-confirmed on sight regardless of meaning — Jupiter
  correctly writing "this item pre-dates the filing and was ignored per
  protocol" (explicitly saying old data was properly excluded)
  self-flagged exactly as hard as genuinely live stale data would have.
  Confirmed false positives in five sectors while genuine staleness
  passed clean, making the flag pure noise and polluting the sector
  notes text Jansky's synthesis pass reads when writing its "PIPELINE
  RECOMMENDATIONS." Fixed by moving those five words to a new
  `EXCLUSION_CONTEXT` list that now suppresses a match instead of
  confirming one.
- **`NOVA_FLAG_DATA:` casing bug fixed (Sept 22, 2026)** — the regex
  matching this label was case-sensitive; a casing variant on JBHT's
  label (e.g. `Nova_Flag_Data:` instead of `NOVA_FLAG_DATA:`) silently
  broke the match with no error, dropping the ticker's flag entirely and
  breaking Section 9 parsing for it. Added `re.IGNORECASE`.
- **Known reliability gap in Jansky's own "PIPELINE RECOMMENDATIONS"
  synthesis (Sept 22, 2026, not fixed — nothing to fix in code):**
  confirmed Jansky recommended running a script that doesn't exist
  (`nova_legal_refresh.py` — the real script is `nova_legal.py`) in a
  real weekly briefing. This is the LLM synthesis pass hallucinating a
  plausible-sounding filename, not a parsing or data bug — worth a
  skeptical read on any script name Jansky's recommendations section
  names before running it verbatim.
- Outputs: `data/jansky_YYYYMMDD_HHMM.json`, `jansky_latest.json`,
  `fragments/jansky_dashboard_fragment.html`,
  `fragments/trades_dashboard_fragment.html`,
  `jansky_trade_feedback.json`
- Usage: `python3 jansky_review.py`
- Flags: `--dry-run`, `--pass atlas|mercury|nova|jupiter|synthesis|trades`,
  `--sector "Semiconductors"`

**`pipeline_health.py`**
- Reads thresholds from `obsidian_config.json` (earnings_stale_days,
  legal_stale_days, min_summary_chars)
- Checks: Atlas YAML schema, Mercury data gaps, Nova staleness,
  Jupiter completeness, pipeline file freshness
- Freshness check now includes: `trade_decisions.json`,
  `jansky_trade_feedback.json`
- Outputs: `pipeline_health.json`, `pipeline_health.md`
- `--nova-only` (Dec 12 2026): runs only the Nova staleness check, saves nothing, prints
  `python3 nova_legal.py A B C ...` (and `nova_earnings_call.py`) with at most 10 names, oldest first
- Run before and after Sunday pipeline
- **Not yet updated (Aug 2026) to reflect Nova earnings coverage now
  being intentionally partial** — worth checking whether its Nova
  staleness/completeness check still treats partial earnings coverage
  as a WARN-worthy gap the way it used to; if so, it'll perpetually flag
  something that's now expected behavior, same issue Jansky's SOUL.md
  bullet removal was meant to fix on the Jansky-review side specifically.

**`atlas_yaml_validator.py`**
- Post-write YAML validation for Atlas macro_backdrop.yaml
- Checks required keys, null values, truncation

**`rebuild_dashboard.sh`**
- Inline Python script (heredoc) that assembles dashboard from all fragments
- Tries `fragments/` directory first, then root for backward compat
- Loads: latest research JSON, macro backdrop, mercury fragment,
  jansky fragment, sectors_delta fragment, trades fragment, etf fragment
- Prints fragment sizes and missing fragment warnings
- Usage: `bash rebuild_dashboard.sh`

**Diagnostics and preflight scripts (Oct 2026)** — all read-only except the preflight's restart:
- **`diag_xbrl.py TICKER [...] [+Concept ...] [--scan]`** — newest 10-Q/10-K
  filings SEC lists, then the newest facts for each EPS / net-income /
  revenue concept the extractor uses. `--scan` lists every us-gaap concept
  with "Revenue" in its name (newest period first) — how NEE's real total
  tag was found. `+Name` adds a concept. Talks only to sec.gov.
- **`diag_6k.py TICKER SINCE_DATE [LIMIT | EXACT_DATE]`** — shows what the
  6-K earnings scan sees for a foreign filer (used for VALE/RIO/NVO/AEM/BHP).
- **`diag_etf_shares.py [TICKER ...]`** — probes Yahoo's share-count history
  and `.info` fields plus the SPDR/iShares pages. Result 10/26: Yahoo
  `get_shares_full` returns nothing; `totalAssets` and `navPrice` are
  fresh; issuer pages are not parseable (the SPDR "csv" is a PDF).
- **`searxng_preflight.py [--check]`** — probes SearXNG with two queries,
  restarts the `searxng` container (up to twice) if both come back empty,
  prints blocked/answering engines. Exit 0 = healthy. Run it by hand at
  the start of the weekly sequence (or chain with `&&`).

---

### MCP Server Details

**October 2026 changes, by server** (details of the Sept 22 work follow below):

**`mcp/app.py` (webmcp) — Oct 24 and Oct 26, 2026:**
- **EPS tag discovery + lag attribution (`176253c`)** — EPD's per-unit EPS
  sits under a tag the fixed list lacked (the table was frozen at 2011);
  besides the fixed list, any us-gaap per-share/per-unit concept the
  filer uses is considered, and wins only with strictly newer quarterly
  data. A stale table now says *why*: "SEC's XBRL API hasn't published
  this filer's newest 10-Q" (NEE, C, XEL: 10-Qs on file at SEC but absent
  from `companyfacts`) vs "tag not covered".
- **XOM legacy-CIK fallback (`c8a0543`)** — a ticker can list several
  registrants (XOM → a holding-company CIK with no 10-Ks); the first one
  with US-GAAP facts / an annual report is used.
- **Revenue tag choice is per period (Oct 26, `1b6f096`)** — priority
  `Revenues` → `RegulatedAndUnregulatedOperatingRevenue` →
  `RevenueFromContractWithCustomerExcludingAssessedTax` → `SalesRevenueNet`
  → `…IncludingAssessedTax` → `ElectricUtilityRevenue`; for each period
  the first tag that has it wins. Reason: the ASC 606 tag excludes
  derivative/hedge results (VST: $14.76B vs total $17.22B for 2024), and
  neither "max" nor "newest tag" is right — VST's total is *below* the
  contract tag in Q2 2026 ($4.02B vs $4.40B). NEE files its consolidated
  total under `RegulatedAndUnregulatedOperatingRevenue` ($27.41B FY25)
  while `…IncludingAssessedTax` holds a rounded contract-only slice.
  (The helper is still named `_merge_max` — legacy name.)
- **Q4 derivation works for any fiscal year (Oct 26)** — for each 10-K
  period end E, the three quarters ending 45-300 days earlier are Q1-Q3
  and Q4 = FY − Q1-Q3. Previously calendar-only, so ADSK (Jan), WMT, MU,
  FDX never got a Q4 row. Verified live: ADSK, MSFT (June), AAPL (Sept).
- **Scope-change warnings under the SEC table (Oct 26)** — revenue ratio
  between consecutive quarters below 0.6 or above 1.7 → "SCOPE CHANGE?
  quarters are NOT like-for-like" (HON spin-off: $9.72B → $4.99B);
  net income above 45% of revenue and over twice the median margin →
  one-time-gain warning; a derived Q4 that is >1.45× the Q1-Q3 average
  or negative against positive quarters is marked "⚠ unreliable".
- **Yahoo `get_earnings` notes** — "Actual" EPS is normally adjusted
  (non-GAAP) and will differ from the SEC GAAP figure; revenue growth
  ≤ −40% or ≥ +60% gets a spin-off/acquisition caution.
- **`get_institutional` (REYN)** — insider + institutional above 100%
  prints an overlap warning (they are not additive; controlled company);
  free float comes from `floatShares / sharesOutstanding` (REYN 25.6%).

**`mcp/app2.py` (macromcp) — Oct 20 (`c8a0543`):** headline CPI, Michigan
1-year expectations, WTI and Brent levels now reach `macro_backdrop.yaml`
(they were in the summary but never in the YAML Jupiter ingests). The
backdrop is generated by code, so `atlas_yaml_validator.py` skips its
truncation heuristic when the file says `Source: macromcp`.

**`mcp/app3.py` (novamcp):** new `get_sec_earnings_release(ticker,
max_chars=40000)` — see `nova_earnings_call.py` above. Oct 20: URL
candidates need a real hostname (Google redirect fragments `/url?q=`
were once "picked" as IBM's press release); a blocked domain stays
blocked except for the company's own site.

**`mcp/app4.py` (mercurymcp) — Oct 17 to Oct 26, 2026:**
- Crude-inventory call: longer timeout, one retry, exception type in the
  message (httpx timeouts stringify to ""), FRED `WCESTUS1` fallback
  (`4c66ec3`); Brent-WTI spread check.
- Oil summary shows spot (EIA/FRED) and front-month futures (Yahoo),
  labeled; futures can sit far from spot in a tight market (`176253c`).
- **New tool `get_gold_drivers` (Oct 26)** — 10Y TIPS real yield
  (DFII10), 10Y breakeven (T10YIE), Fed broad dollar (DTWEXBGS), gold
  price / 4-week move / drawdown from 52-week high / vs 200-day average,
  60-session correlation of gold with real-yield changes (says so when
  gold moves *with* real yields), CFTC speculative net position as a
  percentile of the last 156 weeks, GLD/IAU flows. Explicitly lists
  central-bank buying as not covered (no configured source), so the gap
  scan reports it every week. Live-verified 10/26.
- **New tool `get_etf_flows` (Oct 26)** — default IBIT, FBTC, BITQ, GLD,
  IAU. Yahoo has no usable share-count history for ETFs
  (`get_shares_full` returned 0 rows for all five) and its
  `sharesOutstanding` is stale for GLD/IAU (260M vs ~385M implied), so
  flow = change in *implied shares* (`totalAssets / navPrice`) × NAV,
  measured against a snapshot at least 5 days old. Every call appends a
  snapshot to `etf_share_snapshots.json` (one per day, last 26 kept).
  The first run only records a baseline ("flow unverified"); unchanged
  asset figures are reported as "cannot tell flat from stale".
  **Oct 31 finding:** Yahoo's `totalAssets` lags NAV by days. With stale
  assets and a falling NAV, implied shares rise inversely to price, so
  all five funds showed false "creations" of +2.6% to +6.3%. The tool now
  prints the assets and NAV change beside each estimate and reports "flow
  unverified" when assets moved under 0.05%.
  **Nov 3 replacement:** the Yahoo-implied method is gone. Share counts now
  come from the issuer: IAU and IBIT from the iShares product page (exact,
  with an as-of date), GLD/FBTC/BITQ from stockanalysis.com "Shares Out"
  (the issuer counts were 7-27% below the Yahoo-implied figures). Each run
  snapshots the count with its source; flow = change in shares × price vs
  the closest snapshot at least 3 days old **from the same source** (iShares
  and stockanalysis differ ~0.1% from timing; old untagged Yahoo snapshots
  are ignored). A source failure reports "flow unverified" instead of
  guessing. `diag_issuer_shares.py` probes the candidate sources.
  Issuer-sourced baselines recorded 11/03; first estimates expected on the
  Nov 7 run. Wired into `weekly_mercury.py` (`gold_drivers`, `etf_flows`
  feeds; prompt tells Mercury to explain gold with them and to call
  flows unverified when a line says so).
- **BDI date verification (Oct 26)** — see the BDI section below.
- Tool count: 18 total (16 + `get_gold_drivers` + `get_etf_flows`).

**`mcp/app.py` (webmcp) — Nov 3, 2026 changes:**
- **`get_sec_earnings` — SEC API lag fallback ("R pages").** SEC's
  `companyfacts` / `companyconcept` / `frames` are the *same* dataset and can
  trail a filing by weeks (NEE, SO, DUK, AEP, SRE, C, REYN all missing a
  10-Q). When the newest quarter is more than 100 days old, the tool lists the
  10-Qs the API hasn't published, opens each filing's `FilingSummary.xml`,
  finds the income-statement R page, and prints "Quarters read from the
  filings themselves" (3-month column only; revenue, net income attributable
  to the parent, diluted EPS; up to 3 quarters). A STALE warning prints only
  past 200 days. Parser notes: the first *numeric* cell is the value (NEE and C
  put an empty cell after the label); EPS must carry a decimal point (AEP's
  Q2 once returned a $713.00 "EPS"); a "Diluted earnings per share:" header
  with a "Net income" row beneath it is read via section tracking. GAAP as
  filed, so noisy where derivative gains/losses are large (NEE). (live: DUK,
  REYN, NEE, C, SO, AEP, SRE. PNW and XEL needed no fallback.)
  Diagnostics: `diag_lag.py TICKER...`, `diag_rpage.py CIK ACCESSION`.
- **`get_technicals`** — adds `52W Low` (Yahoo `fiftyTwoWeekLow`, fallback the
  minimum intraday low) with "price is X% vs the low" (DPZ: $282.00, +14.6%).
- **`get_institutional`** — the accumulation signal now uses the **median**
  position change and prints the mean beside it; warns when any holder moved
  more than ±100% (new positions/restated filings) or the mean and median
  differ by more than 10 points, and when 13F report dates span more than 100
  days. (AEP: median +6.1% vs mean +35.1%, two outliers named.) (live)
- **`get_legal_proceedings(ticker, debug=False)` — extraction order rebuilt.**
  Layouts differ too much for one anchor, so strategies run in this order:
  A (unique note phrases) → **C0** (an explicit "Item 3. Legal Proceedings"
  heading followed by its own text; short sections of 400-1,500 chars count if
  they don't just point at a note; the window ends at "Item 4") → **C1** (Item 3
  is a stub of ≤600 chars naming "Note N": find that note's own heading, skipping index/TOC
  rows and prose references, and extract to the next note) → A2 (note headings
  such as "Note 14. Commitments and Contingencies") → B, B2, C, C2 (20-F), D.
  Guards in `extract_from`: a window containing "Unresolved Staff Comments" or
  "Item 1C" started too early and is rejected; outside Item 3 windows, "Item 4.
  Mine Safety" within 1,500 chars means the start was the *end* of Item 3.
  When no end marker falls inside the 25,000-char window the result ends at a
  sentence and carries a "[Truncated — the extraction window ended before the
  legal section did …]" marker (long sections: IP, JPM). Exhibit files named
  like `duk-20251231x10kxexx21.htm` are now excluded (regex `ex+\d|exhibit|exh\d`,
  also in `app3.py`); that file used to be *preferred* because its name
  contains "10k". `_PREDECESSOR_CIKS` reads a predecessor's 10-K when a
  holding-company successor has none (XOM → CIK 34088; add entries when an
  8-K12B shows up). `debug=true` appends a trace of every anchor tried and
  every Item 3 heading found. Diagnostic: `diag_find.py URL ["regex"]`.
  (live: FSLR, CBRE, DUK, XOM, LMT, IP, JPM.) Lesson: every fix here was first
  guessed from mocks and got a layout wrong — read a trace before changing
  anchors.
  **Nov 7, 2026 additions** (found from `debug=true` traces on 14 tickers Jupiter
  flagged; all live): (1) **C0b** — a short Item 3 (100-600 chars) that is a
  complete statement, not a pointer, is returned as is (DLR 282 chars, JBHT 388;
  both used to be dropped by the 400-char floor and then rejected by the Item 4
  guard). (2) **C0c** — an Item 3 with its own text that also points at a note
  that can't be found is returned with a "note could not be located" marker
  (before the last-resort strategy D, which had returned Item 2 text for EOG).
  (3) C0 skips cross-reference *index rows* ("Item 3. Legal Proceedings 70-71 Item 4"
  — GE) and prose references ("see Item 3 Legal Proceedings"); GE's text now comes
  from the Note "LEGAL MATTERS" strategy. (4) **C1** now also follows bare
  "N. Title" and "(N) Title" note headings (EOG "8.", TXRH "(13)"); the title must
  *start* with Commitments/Contingen*/Litigation/Legal; titles ending "...to the
  Consolidated Financial Statements" (prose references) and index rows with page
  numbers (GXO "Note 18 - Commitments and Contingencies 73 33 Report of...") are skipped.
  (5) The text is re-started at a named subsection: the stub says "Note 14 j)" (CB →
  "j) Legal proceedings") or quotes a title ("Legal and Regulatory Matters", CI;
  "Contingencies", EOG). (6) **C1b** — Item 3 points at a *named MD&A section*
  ("See Item 7 ... Legal Proceedings", LSTR): the heading that opens a sentence is used
  and the text ends at the next MD&A heading. (7) Strategy A anchors written with a
  capital must match a capital (DE: 'Antitrust Matters' matched a lowercase list at the
  end of a note and beat the real Item 3). Note: `nova_legal.py`'s `deep_sec` step uses
  a separate extractor, `get_legal_proceedings_deep` in `app3.py`, which does *not* have
  these fixes; `nova_legal.py` therefore reads this extractor first (see below).

**`mcp/app.py` (webmcp) — `get_sec_earnings()` fixes (Sept 22, 2026):**
- **Annual-revenue tag fallback bug fixed (BALL, DUK)** — `get_annual()`
  had no period-duration check and tried revenue XBRL tags in a
  sequential fallback chain (stop at the first tag with *any* data).
  Many companies stopped populating the plain `Revenues` tag after
  adopting ASC 606 (~2018) in favor of
  `RevenueFromContractWithCustomerExcludingAssessedTax`; when the modern
  tag had no data for a ticker (a coverage gap), the fallback chain
  landed on the old `Revenues` tag and silently returned only its last
  populated years — 2012-2017 for BALL/DUK — with nothing to flag it as
  stale. Fixed by (1) merging all known revenue tags together instead of
  an early-return chain, so a gap in one tag can't hide real data under
  another, and (2) applying the same 350-380 day duration guard
  `get_quarterly()` already used, rejecting any entry that isn't a
  genuine full fiscal year (blocks five-year-selected-data-table
  entries and partial-year figures from contaminating the series). Also
  added a console warning line when the newest annual figure on file is
  still more than 2 years old, so a similar gap is visible immediately
  instead of silently passing as current.
- **Missing-Q4 "re-sequencing" bug fixed (IBM)** — flagged by Jansky as
  a "fiscal-vs-calendar quarter re-sequencing bug." Root cause: 10-Q
  filings only ever cover fiscal Q1-Q3 — Q4 is never filed as its own
  10-Q, it's folded into the 10-K's annual figures — so the quarterly
  table structurally never had a Q4 row for *any* ticker. The displayed
  quarters were technically still in correct order, but skipping
  straight from Q1 to the prior year's Q3 (no `2025-12-31` row at all)
  looks exactly like re-sequencing. Confirmed via IBM's actual table
  output (`2026-03-31` → `2025-09-30`, no `2025-12-31`). Fixed by
  deriving each year's Q4 as `annual (10-K) − (Q1+Q2+Q3)` — the standard
  analyst technique — for Revenue, Net Income, and diluted EPS, only
  when all three quarters and an annual figure are actually present.
  EPS derivation is an approximation (share count can shift
  quarter to quarter), so derived rows are tagged
  `(derived Q4 = FY - Q1-Q3)` rather than presented as directly
  reported. Sanity-checked against IBM's real 2025 numbers: derives Q4
  revenue of $19.68B, consistent with IBM's seasonally strongest
  quarter.
- **Beat/miss quarterly-EPS fallback added** — `Ticker.earnings_history`
  (yfinance) has been returning empty for a growing share of tickers (a
  Yahoo-side data change), matching Jansky's report of beat/miss data
  missing across whole sectors (all 8 Semis, all 8 Healthcare) rather
  than scattered per-ticker gaps. Added `Ticker.get_earnings_dates()` as
  a second attempt when the first returns nothing, mapping its
  differently-named columns onto the existing fields. **Not yet
  confirmed live** — added as a defensible mitigation for a
  well-documented yfinance API deprecation, but needs verification
  against a couple of the previously-missing tickers on the next run.
- **Analyst-count "mismatch" explained, not a bug** — `numberOfAnalystOpinions`
  (price-target panel) and the `recommendations_summary` buy/hold/sell
  total (rating panel) are two separate Yahoo analyst panels that don't
  have to agree — flagged by Jansky as a mismatch in 5+ tickers, but
  legitimate Yahoo data structure, not a fetch error. Added an inline
  note explaining the discrepancy instead of presenting two unreconciled
  numbers with no explanation.

**`mcp/app2.py` (macromcp) — new `get_fed_communications` tool (Aug 2026):**
- Searches FOMC statements, Fed official speeches, and major Fed events
  (Jackson Hole, etc.) via SearXNG — no `engines=` restriction (see
  crypto_news fix below for why that matters)
- Feeds automatically into `weekly_macro.py`'s `raw_text` (no extra
  wiring beyond registering the tool name) — but Atlas's Section 1
  prompt needed an explicit instruction to actually *use* qualitative
  data that doesn't map to the existing numeric-only section structure
- `SEARXNG_URL` defaults to `http://localhost:8080` in code (safe
  default, no env var required)
- Tool count: 16 total

**`mcp/app3.py` (novamcp):**
- **Env var fix (Aug 2026):** `SEARCH_PROVIDER`/`SEARXNG_URL` were not
  set as systemd service environment variables, so the module-level
  default (`SEARCH_PROVIDER = os.environ.get("SEARCH_PROVIDER", "ddg")`)
  silently routed all searches through direct DuckDuckGo calls instead
  of SearXNG. Fixed via a systemd drop-in override; see System
  Architecture section above for the exact mechanism.
- `get_earnings_transcript_search`: quarter-aware (last 3 quarters,
  fixed off-by-one Aug 2026 — see nova_earnings_call.py notes), includes
  Motley Fool / Seeking Alpha transcript queries at the search-query
  level, though both domains are filtered out client-side before
  fetching (see nova_earnings_call.py notes — `fetch_url_text` can't
  extract usable content from either site)
- `businesswire.com`, `seekingalpha.com`, and `fool.com` are all excluded
  from client-side candidate filtering as of Aug 2026 (enforced in the
  calling script's `_bad_domains` list, not in app3.py itself)
- **Open issue:** raw HTTP fetch fields (`sec_deep_result`,
  `sec_enforcement_raw`, etc.) still have the pre-Aug-2026 encoding bug
  — not yet patched here (see nova_legal.py notes above)

**`mcp/app4.py` (mercurymcp):**
- `get_etf_data` — price, 1d/1m/3m/1y returns, AUM, expense ratio,
  52-week range, volume, category for all **17** ETFs via yfinance
- **BDI backdrop bug fixed (Aug 2026):** `build_mercury_backdrop()`
  previously called FRED's `DBDA` series directly with no fallback,
  producing `bdi_level: N/A` / `bdi_stance: Unknown` in the structured
  YAML even in the same report run where `get_baltic_dry()` (a separate
  tool) successfully found a real current value via SearXNG. Fixed by
  giving the backdrop builder the same SearXNG-first-then-FRED-fallback
  logic. Note: `bdi_stance` (a computed 4-week trend) will still show
  `Unknown` when the SearXNG path succeeds, since SearXNG only returns a
  single current snapshot, not a historical series to compute a trend
  from — `bdi_level` itself is fixed, trend direction is not (would need
  a proper historical BDI source, not attempted).
- **Crypto backdrop bug fixed (Aug 2026):** same file's crypto stance
  calculation used CoinGecko's `/simple/price` endpoint with
  `usd_7d_change`, which is unreliably populated on the free tier (price
  came through, 7-day change frequently didn't). Switched to
  `/coins/markets` + `price_change_percentage_7d_in_currency`, matching
  the endpoint `get_crypto_prices()` already used successfully.
- **`get_crypto_news` bug fixed (Aug 2026):** was hardcoded to
  `engines=google,bing,duckduckgo` — excluding `braveapi` (the most
  reliable engine after the paid key was added) while including two
  engines (google, duckduckgo) repeatedly observed suspended/blocked.
  Removed the `engines=` restriction entirely so SearXNG uses whatever's
  currently healthy — same fix pattern as the search reliability work in
  `app3.py`/`nova_earnings_call.py`.
- **Same hardcoded-engine bug found and fixed in three more tools (Aug
  2026):** `get_wasde_summary()`, `get_crop_progress()`, and
  `get_noaa_drought()` all had the identical
  `engines=google,bing,duckduckgo` restriction — same copy-pasted
  pattern as `get_crypto_news()` above. All three now let SearXNG use
  its own default (healthy) engine set.
- **`get_energy_prices()` crude inventory bug fixed (Aug 2026):** the
  EIA API query (`petroleum/stoc/wstk/data/`) had no facet filters at
  all, so consecutive rows in the response could be (and were)
  completely different series — confirmed via direct API testing that
  "current minus previous" was silently diffing "Ending Stocks Excluding
  SPR" (`WCESTUS1`, the standard weekly crude figure) against "Stocks in
  Transit from Alaska" (a tiny, unrelated series), producing an
  impossible weekly change (`+186,136 Mbbl`). Fixed by adding
  `facets[duoarea][]=NUS`, `facets[product][]=EPC0`, and
  `facets[process][]=SAX` to pin the query to exactly one series.
- **`get_agricultural_prices()` rewritten (Aug 2026):** previously
  sourced Corn/Soybeans/Wheat/Cotton/Sugar/Coffee/Cocoa/Orange Juice
  entirely from FRED's World Bank Pink Sheet series — monthly data with
  a genuine 4-6+ week publication lag (a `7/1` date on an `8/29` report
  was largely inherent to the source, not a fetch bug). Switched to
  yfinance daily futures as primary
  (`ZC=F`/`ZS=F`/`ZW=F`/`CT=F`/`SB=F`/`KC=F`/`CC=F`/`OJ=F`), with the
  original FRED series kept as fallback if a yfinance fetch fails.
  Units follow standard market convention per exchange: CBOT grains in
  ¢/bu → converted to $/bu; ICE softs (cotton/sugar/coffee/OJ) kept in
  ¢/lb (the way they're actually quoted, not converted to $); cocoa in
  $/mt directly. Confirmed live against the Jetson — all 8 values match
  Mercury's own independently-sourced narrative figures from an earlier
  report almost exactly. Rubber and Lumber remain FRED-only (no
  reliably liquid yfinance futures ticker).
- **`get_livestock_prices()` extended (Aug 2026):** the docstring always
  claimed to track "Live Cattle, Lean Hogs, Feeder Cattle," but the
  implementation only ever fetched BLS *retail* average prices (Beef,
  Pork, Chicken, Eggs, Milk) — different instruments entirely, not
  merely a staler version of the same data. Added the actual CME
  futures (`LE=F`, `HE=F`, `GF=F`) as a new primary section; the BLS
  retail series are kept as a clearly-labeled supplementary section, not
  removed. Confirmed live — matches Mercury's own earlier narrative
  figures closely (Live Cattle 211.73, Feeder Cattle 316.52, Lean Hogs
  81.90 ¢/lb).
- **`get_etf_data()` FBTC/IBIT gap fixed (Aug 2026):** the function's own
  trailing note claimed *"BITQ/FBTC/IBIT crypto ETF data previously in
  get_crypto_prices — now consolidated here"* — but `FBTC` and `IBIT`
  were never actually added to `DEFAULT_ETFS`/`ETF_DESCRIPTIONS`. Mercury
  had zero data (not just flow data — price, AUM, everything) for these
  two tickers despite the comment implying otherwise. Added both; count
  updated from 15 to 17 ETFs. **Required a matching update in three more
  places** to actually take effect end-to-end:
  `obsidian_config.json`'s `mercury_allowed_etfs` (gates what
  `weekly_mercury.py` allows Mercury to *pitch trades* on, separate from
  what `get_etf_data()` fetches) and both hardcoded fallback copies of
  that same list inside `weekly_mercury.py` (one in `load_config()`'s
  defaults, one inline in the trade-pitch function). This ETF list now
  exists in four separate places across the codebase; any future
  addition needs to touch all four or risks the same silent gap — worth
  consolidating to a single source of truth eventually, not attempted here.
- **`build_mercury_backdrop()` WTI/natgas/corn/BDI yaml-vs-prose desync
  fixed (Sept 2026)** — Jansky's executive briefing flagged
  `mercury_backdrop.yaml`'s structured fields disagreeing with Mercury's
  own prose CCC summary for the same week. Root cause: the YAML builder
  independently re-fetched WTI (FRED `DCOILWTICO`), natgas (FRED
  `DHHNGSP`), and corn (FRED `PMAIZMTUSDM`, monthly $/mt) via their own
  private code paths — different sources/units/timing than the
  already-working `get_energy_prices()` (EIA `RWTC`), `get_agricultural_prices()`
  (yfinance `ZC=F`, $/bu), and `get_baltic_dry()` (SearXNG) used for the
  prose. Fixed by having `build_mercury_backdrop()` call those same
  tools and regex-parse their already-fetched, human-readable text output
  (new helper `_extract_metric_and_change()`) instead of re-fetching
  independently — one source of truth feeding both outputs. Soy/wheat
  deliberately left on the old FRED-only path for now (same latent
  desync-risk class, but not reported this week — explicitly scoped out).
  - **Shipped with a bug, fixed same day:** `_extract_metric_and_change()`
    used `re.search()` without importing `re` (the deleted BDI block had
    its own scoped `import re as _re` that didn't cover the new helper) —
    crashed every call with `name 're' is not defined`, visible as a
    literal error string written into `mercury_backdrop.yaml`. Fixed by
    adding `import re` inside the helper.
  - **Corn field relabeling:** the new corn value is $/bu (yfinance), not
    $/mt (the old FRED field it replaced) — yaml key renamed from
    `corn_usd_mt`/`corn_yoy_pct` to `corn_price` (unit included inline,
    e.g. "5.43 $/bu") and `corn_trend_pct` / `corn_trend_window` (labels
    which source — 1mo yfinance vs. YoY FRED fallback — the trend % came
    from).
  - **BDI extraction bug found and fixed:** `get_baltic_dry()`'s regex
    picked up a Wikipedia snippet's "1,000" (the index's 1985 base value)
    instead of a second search result's real current reading ("3,399"),
    producing a nonsensical `bdi_level: 1,000` in the yaml. Widened the
    matching patterns and added an old-date rejection check (skips a
    candidate whose nearby date is more than 2 years old) so a
    historical/reference value can't win over the actual current one.
  - **Confirmed working live (9/21/26 run):** `wti_crude_usd: 99.08`,
    `natgas_henry_hub: 2.790`, `corn_price: 5.43 $/bu`,
    `corn_trend_window: 1mo (yfinance)`, `bdi_level: 3,399` — all now
    matching the prose summary for the same week. `bdi_stance`/
    `bdi_4week_change_pct` still show `Unknown`/`N/A` since the SearXNG
    BDI path only returns a current snapshot, not a series to compute a
    trend from — left as a known, low-priority limitation, not part of
    this fix.
- **Deploy-timing note:** during testing, an initial "clean" test run
  turned out to be using an `app4.py` that had the agriculture/livestock
  fixes but predated the FBTC/IBIT fix — a stale file copy, not a code
  bug, but a reminder to confirm the deployed file's content
  (`grep` for a known-new string) rather than assume a restart alone
  guarantees the latest code is running.
- **`get_energy_prices()` RBOB/Heating Oil 404s fixed (Sept 22, 2026)** —
  these two EIA routes had extra invalid path segments
  (`/petroleum/pri/gnd/dcus/nus/w/data/`) appended after the route
  category; every other route in this function (spt, fut) follows the
  clean `<category>/data/` pattern with series selection done entirely
  via `facets[series][]`, and these two were the only ones not following
  it. That's what was producing the confirmed 404s — series selection
  itself was already correct. Fixed by dropping the extra segments.
- **Gold/Copper ratio 0.00 fixed (Sept 22, 2026)** — the ratio calc
  assumed `copp_price` (from FRED's `PCOPPUSDM`) was already in USD/lb
  and did `copp_price * 100` as a stand-in unit conversion. `PCOPPUSDM`
  is actually USD per **metric ton** (roughly 9,000-10,000) — dividing a
  ~$3,000 gold price by ~900,000-1,000,000 produced a ratio that rounded
  to 0.00 every single time, exactly the self-flagged bug from an Aug
  2026 Mercury report. Fixed to properly convert metric tons to pounds
  (1 mt = 2204.62 lb) before computing the ratio.
- Tool count: 16 total (18 as of Oct 26, 2026 — see the October block above)

---

### Mercury ETF Universe

Mercury tracks 17 ETFs in addition to the CCC universe (grew from 15 to
17 in Aug 2026 — see FBTC/IBIT fix above).
ETFs live in `mercury_watchlist.json["etfs"]` and `obsidian_config.json["mercury_allowed_etfs"]`.

```
Current holdings (3):   IAU (gold), BITQ (crypto industry), VDE (energy)
Spot Bitcoin (2):       FBTC, IBIT
Commodities (7):        GLD, SLV, PDBC, DBA, USO, UNG, CPER
Real Estate (3):        VNQ, IYR, XLRE
Fixed Income (2):       TLT, HYG
```

---

### MCP Server Consolidation

All four MCP servers are in `stock_dashboard/mcp/`:

```
mcp/app.py     webmcp     port 8642
mcp/app2.py    macromcp   port 8643
mcp/app3.py    novamcp    port 8644
mcp/app4.py    mercurymcp port 8645
mcp/.env       API keys: FRED, EIA, USDA, CourtListener, LLM config
```

Service files (`~/.config/systemd/user/`):
- `WorkingDirectory=/home/jay/stock_dashboard/mcp`
- `ExecStart=/usr/bin/python3 /home/jay/stock_dashboard/mcp/app{N}.py`
- `Environment=HOME=/home/jay`
- `novamcp.service` additionally requires (via drop-in override as of
  Aug 2026): `Environment=SEARCH_PROVIDER=searxng` and
  `Environment=SEARXNG_URL=http://localhost:8080` — see System
  Architecture section above.

`mcp/.env` contains all required keys including `FRED_API_KEY`.

---

### Key Data Files

```
nova_supplemental.json             128 records: legal + earnings per ticker
macro_backdrop.yaml                Current week Atlas macro context (ASCII clean)
macro_summary.md                   Human-readable Atlas weekly briefing
mercury_latest.json                Current week Mercury CCC + ETF report
mercury_backdrop.yaml              Structured CCC context
mercury_summary.md                 Human-readable Mercury CCC briefing
jansky_latest.json                 Current week Jansky review report
jansky_trade_feedback.json         Per-ticker Jansky trade decisions (2-week rolling)
trade_decisions.json               Current week Jupiter + Mercury trade pitches
pipeline_health.json               Latest pipeline health check
obsidian_config.json               Central pipeline configuration
watchlist.json                     128 tickers across 16 sectors
mercury_watchlist.json             CCC instruments + 17 ETFs
neptune_holdings.json              Current portfolio positions (38 positions, incl. V/Visa)
etf_share_snapshots.json           ETF implied-share snapshots for flow estimates (Oct 2026;
                                   written by mercurymcp, gitignored via *.json)

fragments/                         Dashboard HTML fragments (all agents write here)
  mercury_dashboard_fragment.html
  jansky_dashboard_fragment.html
  sectors_delta_fragment.html
  trades_dashboard_fragment.html
  etf_dashboard_fragment.html

data/research_*.json               Weekly research output (128 ticker records)
data/mercury_*.json                Weekly Mercury CCC + ETF output
data/jansky_*.json                 Weekly Jansky review archives
data/rankings_*.json               Sector rankings + delta data
data/macro_*.json                  Raw FRED macro data

reports/dashboard_*.html           Dated dashboard archives
reports/mercury_fragment_*.html    Dated Mercury tab archives
reports/jansky_fragment_*.html     Dated Jansky tab archives
reports/sectors_delta_fragment_*.html   Dated Sectors+Delta tab archives
reports/macro_summary_*.md         Dated macro briefing archives
reports/trade_decisions_*.json     Archived trade decisions (previous weeks)
reports/audio/                     On-demand TTS audio (atlas_/jansky_YYYYMMDD_<hash>.mp3 + .json) — not part of the weekly run
```

---

### Nova Supplemental JSON Structure

```json
{
  "TICKER": {
    "ticker": "TICKER",
    "company_name": "Full Name",
    "legal": {
      "risk_level": "Critical|High|Moderate|Low",
      "research_confidence": "High|Medium|Low",
      "research_date": "2026-06-17",
      "nova_status": "current",
      "nova_legal_summary": "...",
      "flag_type": "needs_research|needs_data",
      "flag_detail": "Jupiter's flag rationale"
    },
    "earnings": {
      "call_date": "2026-05-07",
      "fiscal_quarter": "Q1 2026",
      "source_url": "https://...",
      "research_date": "2026-06-22",
      "nova_status": "current",
      "nova_earnings_summary": "..."
    }
  }
}
```

**Staleness check field (important, fixed Aug 2026):** the 85-day
staleness check in `nova_earnings_call.py` compares against
`earnings.call_date` (the actual earnings call date) — **not**
`earnings.research_date` (when Nova last touched the record), which was
the bug. Using `research_date` let a record's genuinely stale earnings
data get permanently "renewed" every time Nova re-confirmed it within
the window, without ever verifying a newer `call_date` existed — a
ticker's data could silently sit a full quarter or more behind while
still reading as "current" indefinitely.

---

### Jansky Report JSON Structure

```json
{
  "run_date": "2026-06-22",
  "generated_at": "2026-06-22T21:18:00",
  "overall_posture": "CONSTRUCTIVE|CAUTIOUS|MIXED|DEFENSIVE",
  "executive_summary": "Full synthesis text (8000+ chars)...",
  "agent_reviews": {
    "atlas":   { "status": "OK|FLAG|CRITICAL", "notes": "..." },
    "mercury": { "status": "OK|FLAG|CRITICAL", "notes": "..." },
    "nova":    { "status": "OK|FLAG|CRITICAL", "notes": "...",
                 "stale_earnings": [], "stale_legal": [],
                 "high_risk_tickers": [], "low_confidence": [] },
    "jupiter": {
      "by_sector": { "Semiconductors": { "status": "...", "notes": "...",
                     "flags": {}, "tickers_needing_attention": [] } },
      "synthesis": "...",
      "verdict_distribution": { "ACCUMULATE": 85, "WATCH": 30, "AVOID": 5 }
    }
  },
  "trade_review": {
    "decisions": [...],
    "approved": [...],
    "rejected": [...]
  },
  "python_flags": {},
  "tickers_needing_attention": ["BA", "DUK", "..."],
  "pass_notes": { "atlas": "...", "mercury": "...", "Semiconductors": "...",
                  "synthesis": "...", "trade_review": "..." }
}
```

Note: `nova.stale_earnings` in the review structure above should no
longer be a driver of Jansky's flagged attention items, per the Aug 2026
SOUL.md change (see `jansky_review.py` notes) — worth confirming this
field is simply left empty/unused now rather than still being populated
and silently ignored.

---

### FRED Series Reference (app2.py — macromcp)

Key series IDs in use:

```
DXY Broad Dollar Index:    DTWEXBGS        (requires FRED_API_KEY)
BoE policy rate:           IR3TIB01GBM156N (replaces retired IRSTCB01GBM156N)
RBA policy rate:           IR3TIB01AUM156N (replaces retired IRSTCB01AUM156N)
SNB policy rate:           IR3TIB01CHM156N (replaces retired IRSTCB01CHM156N)
Orange Juice:              APU0000713111   (replaces retired PORANGEUSDM)
Rubber:                    PRUBBUSDM       (replaces retired PRUBBERNDUSDM)
RBOB Gasoline (fallback):  GASREGCOVW
Heating Oil (fallback):    DHOILNYH
BDI (fallback only, Aug 2026): DBDA — now genuinely a fallback; SearXNG
                            is tried first in build_mercury_backdrop()
                            (see MCP Server Details → app4.py)
```

Note: IR3TIB01 series are BIS-sourced 3-month interbank rates — lag ~1
quarter. BoJ and BoC may show stale values; this is a FRED data lag.

Note: FRED_API_KEY must be in `mcp/.env` (not just `stock_dashboard/.env`).

---

### BDI (Baltic Dry Index)

Baltic Exchange data is commercially paywalled. Pipeline approach:
- **`get_baltic_dry()` tool** (used in Mercury's raw data / prose):
  Primary: SearXNG search with query `"Baltic Dry Index BDI points"`,
  `time_range: week`, result limit 10. Regex extracts numeric value from
  snippets (handles `2,670` and `2670`) with sanity check:
  400 ≤ BDI ≤ 8,000. Fallback: FRED DBDA series.
- **`build_mercury_backdrop()`'s own BDI fetch** (structured YAML) —
  previously called FRED's DBDA directly with no fallback, independent
  of the above tool; fixed Aug 2026 to try the same SearXNG-first
  approach before falling back to FRED. See MCP Server Details → app4.py
  for the full writeup. `bdi_level` is fixed by this; `bdi_stance`
  (trend) still requires the FRED path to succeed, since SearXNG only
  gives a current snapshot.
- If SearXNG is down/empty for any tool: `docker restart searxng`,
  wait ~15s, retest (or `python3 searxng_preflight.py`).
- **Date verification (Oct 26, 2026, from Jansky's "verify the BDI
  snippet date"):** the reading's date is parsed from the snippet
  (`Oct 24, 2026`, `24 Oct 2026`, ISO, year-less `Oct 24`, or a bare
  "on Monday" → most recent Monday) with SearXNG's `publishedDate` as
  fallback, and HTML tags are stripped first. Output shows the age
  (`2,628  [2026-10-26, 0d old]`). A reading older than 14 days is
  rejected; if only old ones exist the line says `⚠ STALE ... do NOT treat
  as current` and `build_mercury_backdrop` leaves `bdi_level` empty.
  Undated snippets are still accepted with a "date not stated" caveat.
  The old 2-year year check is replaced by this. (Live check on 10/26
  found the real reading, 2,628, with only a weekday for a date — the
  weekday parsing was added for that.)

---

### Dividend Yield Parsing (app.py — webmcp)

yfinance `dividendYield` field returns a decimal percentage
(e.g. `0.0028` = 0.28%, `0.36` = 0.36%). Do NOT multiply by 100.

```python
dy_pct = raw_dy if raw_dy < 1 else None  # yfinance returns decimal pct
div_yield_str = fmt(dy_pct, suffix="%") if dy_pct is not None else "None"
```

---

### Hermes Agent Configuration

**`--skills hermes-cli` was removed from every agent subprocess call in
August 2026** (10 call sites across `weekly_macro.py`, `weekly_mercury.py`,
`weekly_research.py`, `nova_earnings_call.py`, `nova_legal.py`,
`sector_ranking.py`, `jansky_review.py`). A Hermes version update began
hard-erroring on unrecognized `--skills` values instead of silently
ignoring them, which broke every one of these scripts simultaneously.
Investigation found **`hermes-cli` was never a real, functioning Hermes
skill** — not in the official skills catalog, not in `hermes skills
list`'s output, not anywhere in `~/.hermes` (including Trash), and not
matching the actual `hermes-agent` skill (a meta/dev skill for
contributing to Hermes itself, unrelated in purpose). Best guess: it was
hardcoded into these scripts at some point with the stated intent of
"preventing tool-calling during batch runs," but never actually did
anything — the flag simply no-op'd (silently, in older Hermes versions)
for as long as these scripts have existed. **The actual and only real
defense against unwanted tool-calling has always been the SOUL.md prompt
instructions added for Atlas and Jupiter** — removing the flag changed
nothing about real protection, since it was never contributing to it.
Do not attempt to restore a `--skills` flag on these calls without first
confirming a specific, real skill by that name exists (`hermes skills
list`).

**Per-profile config keys that do NOT reliably take effect** when set
via `hermes --profile <name> config set`:
- `max_tokens` — CLI warns it's "not a recognized config key... bridged
  to the environment for skills/external tools," not read as an actual
  generation parameter
- `agent.reasoning_effort` — CLI warns the same, and suggests
  `agent.reasoning_echo` as an alternative (a different, unrelated
  setting) — the real path doesn't appear to be `agent.reasoning_effort`
  as documented anywhere checked so far

**What was tried, and what's actually confirmed:** the documented global
`--reasoning LEVEL` CLI flag (`none|minimal|low|medium|high|xhigh`) is a
real, per-invocation mechanism — but **`low` was later found to likely
be a silent no-op for DeepSeek V4 Flash specifically**: OpenRouter's own
listing for this model states only `high` and `xhigh` are supported.
The initial fix (`--reasoning low` on Mercury) that appeared to help was
probably coincidental, not causal. Full corrected history — including
why `high` fixed prose but broke strict-JSON calls, and why the
underlying self-narration behavior turned out to be independent of the
reasoning setting entirely — is under Agent Profiles & Models →
Reasoning effort. Don't trust an unverified reasoning-effort level for
a new model without checking what that specific model actually supports
first.

Global config (`~/.hermes/config.yaml`) has `agent.reasoning_effort:
medium` as the default across all profiles — this is a real setting
(unlike the per-profile config-set attempt above), just not one that
was successfully overridden per-profile via `config set`. The
`--reasoning` CLI flag is a per-invocation override that takes
precedence regardless.

---

### Text-to-Speech Service (added Oct 27, 2026)

On-demand spoken audio for two written summaries: **Atlas's Weekly Economic
Briefing** (OUTLOOK tab) and **Jansky's executive briefing** (JANSKY tab).
**Not part of the weekly run** — nothing is generated or spent unless the
Generate/Play button is pressed on the dashboard. Each player bar sits
directly above the written text and has a progress bar, a native audio
control, and a ⚙ voice picker.

**Pieces** (all in `stock_dashboard/`):
```
tts_server.py          the service — port 8646, tts-server.service (systemd user unit)
tts_player.js          static front end, served by the port 8090 file server
tts_probe.py           one-shot check of model / key / voice / real cost
tts-server.service     copy to ~/.config/systemd/user/
```
- `tts_server.py` is a standalone service, **not an MCP server and not a
  Hermes agent run**. It listens on `0.0.0.0:8646` so the iPad and Mac Mini
  can use the dashboard over the LAN; there is no login. Its endpoints accept
  only the report names `atlas` / `jansky` — never free text — so it can't be
  used to read arbitrary text aloud.
- `tts_player.js` is loaded by a single `<script src="tts_player.js">` tag
  added just before `</body>` in `generate_dashboard()` (`weekly_research.py`
  — the only existing script changed; `jansky_review.py` is untouched). It
  waits (MutationObserver) for the fragment-built panels, then inserts a bar
  above `#outlook-prose-body` and `#jansky-exec-body`. Editing the JS needs
  only a page reload — no dashboard rebuild and no Jansky re-run.

**Model and API key — the Hermes way.** Hermes profile `tts_agent`, created
with `hermes profile create tts_agent --no-alias --no-skills`, then:
```bash
hermes -p tts_agent config set model.default google/gemini-3.1-flash-tts-preview
hermes -p tts_agent config set model.provider openrouter
```
The service reads `model.default` from
`~/.hermes/profiles/tts_agent/config.yaml` and `OPENROUTER_API_KEY` from the
profile's `.env`, then `~/.hermes/.env`, then the environment — the same
precedence as `load_atlas_config()` in `weekly_macro.py`. The profile is never
run as a chat agent. The profile is re-read on every request, so changing the
model needs **no service restart**.

**Optional `tts` block in `obsidian_config.json`** (all keys have defaults):
```json
"tts": {
  "profile": "tts_agent",
  "port": 8646,
  "voices": {"atlas": "Zephyr", "jansky": "Orus"},
  "instructions": "",
  "chunk_chars": 3000,
  "gap_ms": 350,
  "keep_days": 90,
  "pronunciations": {}
}
```
`instructions` is an optional delivery/style prompt for Gemini TTS (empty by
default). `pronunciations` adds `"written": "spoken"` replacements. The voice
picked in the ⚙ menu is written back to `tts.voices` — the only thing the
service ever writes into `obsidian_config.json`. A new `port` needs a restart.

**What gets read.**
- Atlas ← `macro_summary.md` (the whole briefing; the scorecard cards are not read).
- Jansky ← `executive_summary` in `jansky_latest.json`, cut down to the
  **EXECUTIVE BRIEFING** section (from the heading containing "EXECUTIVE
  BRIEFING" to the next CROSS-PIPELINE / PIPELINE RECOMMENDATIONS / OVERALL
  POSTURE heading). The full synthesis also holds ACTION/REASON lines and
  ticker lists that don't read well aloud. If Jansky's synthesis prompt
  headings are ever changed, update `extract_briefing()` in `tts_server.py`.
- The server reads these files itself; the browser never sends text.
- `python3 tts_server.py --show atlas|jansky` prints exactly what would be
  spoken, plus chunk sizes and an estimate, with no API call.

**Text preparation** (before anything is sent): markdown, dividers and symbols
stripped; ALL-CAPS headings become sentence case; `[brackets]` removed (Gemini
treats `[tags]` as delivery cues); `%` → "percent"; `+87bps` → "plus 87 basis
points" (the plus is kept only before basis points — `+4.02%` is spoken as
"4.02 percent"); `25bp hike` → "25 basis point hike"; ranges like `4-8` and
`3.75%–4.00%` → "to"; ISO dates and "as of 10/22" are spoken as dates; `5Y` →
"5-year"; YoY / MoM / QoQ / WoW expanded. Gemini handles financial lingo and
tickers well, so the default pronunciation map is deliberately small.

**Generation.** Text is split at paragraph boundaries into chunks of at most
`chunk_chars` (3000) characters; each chunk is one `POST
/api/v1/audio/speech` (`response_format: pcm` — Gemini TTS returns PCM only,
`audio/pcm;rate=24000;channels=1`). Finished chunks are saved under
`reports/audio/.work/`, joined with `gap_ms` of silence, and encoded to MP3
with ffmpeg. The progress bar counts finished chunks. A failing chunk is
retried 3 times; a fatal error (bad key, no credits, bad voice) stops the job.
**Pressing Retry resumes from the finished chunks, so completed parts are
never paid for twice.** If the page is closed mid-run the job keeps going.

**Cache and storage.** Audio goes in `reports/audio/` as
`{atlas|jansky}_YYYYMMDD_<hash>.mp3` with a `.json` sidecar (voice, model,
duration, generation ids, actual cost). The hash covers model + voice +
instructions + text, so each week's new text — or a different voice or model —
produces a new file, while unchanged text replays instantly and free. Files
older than `keep_days` are pruned when the service starts. `reports/` is
gitignored. ⚙ → **Regenerate audio** forces a fresh run (cost confirm applies).

**Cost** (measured Oct 27, 2026, Gemini 3.1 Flash TTS Preview on OpenRouter,
listed at $1 / $20 per million input / output tokens): about 15 characters of
text per second of audio, about 25 audio tokens per second — a 315-character
probe made 21 s of audio for $0.0106 and took 10 s to generate. Expect Atlas
≈ 8 min of audio (≈ 7,100 chars, 3 chunks, a few minutes to generate, ≈ $0.24)
and Jansky ≈ 2.6 min (≈ 2,300 chars, ≈ $0.08). The first click shows an
estimate and asks for confirmation; the real cost is read back from
OpenRouter's generation endpoint a few seconds after completion and shown in
the bar (and stored in the sidecar). Model pricing units aren't stated
clearly on OpenRouter's model page, so treat the estimate as approximate.

**Voices.** Defaults: Zephyr (Atlas), Orus (Jansky). ⚙ → **Fetch voices** reads
`supported_voices` from OpenRouter's models API (30 voices for this model on
Oct 27, 2026; cached for an hour, refreshed by the button). If OpenRouter ever
returns no list for a Gemini model, the picker falls back to a built-in list of
the 30 Gemini voice names.

**API** (CORS open, LAN only): `GET /api/tts/health`,
`GET /api/tts/status?report=`, `POST /api/tts/generate`,
`GET /api/tts/voices?report=&refresh=1`, `POST /api/tts/voice`,
`GET /audio/<name>.mp3` (supports HTTP Range — required for iPad/Safari).

**Troubleshooting.**
- Bar says **Offline** → `systemctl --user status tts-server`,
  `journalctl --user -u tts-server -n 50`, `ss -tln | grep 8646`; from another
  device try `http://<jetson-ip>:8646/api/tts/health`.
- **Not configured** → check the `tts_agent` model and key
  (`python3 tts_probe.py` prints both in its first lines).
- **"macro_summary.md / jansky_latest.json not found"** → the weekly step that
  writes it hasn't run yet.
- No bar at all → the dashboard was built without the script tag (e.g. an old
  `weekly_research.py` was restored): `grep -c tts_player dashboard.html`, then
  `bash rebuild_dashboard.sh`; hard-refresh the iPad.
- After editing `tts_server.py` → `systemctl --user restart tts-server.service`.

### Systemd Services (Jetson)

```
webmcp.service          port 8642  mcp/app.py
macromcp.service        port 8643  mcp/app2.py
novamcp.service         port 8644  mcp/app3.py
mercurymcp.service      port 8645  mcp/app4.py
stock-dashboard.service port 8090  python3 -m http.server 8090
tts-server.service      port 8646  tts_server.py  (not an MCP server — see Text-to-Speech Service)
```

Service files location: `~/.config/systemd/user/`
All four MCP service files require:
- `WorkingDirectory=/home/jay/stock_dashboard/mcp`
- `ExecStart=/usr/bin/python3 /home/jay/stock_dashboard/mcp/app{N}.py`
- `Environment=HOME=/home/jay`  ← easy to miss on new machine deploys

`novamcp.service` additionally requires (added Aug 2026, via drop-in
override at `~/.config/systemd/user/novamcp.service.d/override.conf`
rather than editing the unit file directly, so it survives regeneration):
```ini
[Service]
Environment=SEARCH_PROVIDER=searxng
Environment=SEARXNG_URL=http://localhost:8080
```

**After deploying a code change to any `app{N}.py`, restart the
corresponding service** (`systemctl --user restart <name>mcp.service`)
before it'll take effect — Python loads the module into memory once at
process start. Give the service a couple seconds to finish starting
before immediately running a script against it (a script's own retry
logic will usually self-heal a `Connection refused` from restarting too
fast, but a short `sleep 2` avoids it happening at all).

---

### Legal Risk Landscape (as of 2026-06-16 — not refreshed this session)

```
CRITICAL (1): HUBG — Nasdaq deficiency + multi-year restatement +
              securities class action + interim CFO $125K/month
              (Aug 2026: also showed a pattern of repeated Form 12b-25
              late-filing notices — 3 filed in 2026 alone, March/May/Aug —
              meaning HUBG genuinely hadn't reported a complete quarter
              since Feb 2025 as of late Aug 2026. NOTE: HUBG has since
              been replaced by ODFL on the active watchlist — see
              Watchlist section above. Retained here as historical
              context; HUBG is no longer actively tracked, and its
              lingering earnings/legal records were expunged from
              nova_supplemental.json via prune_stale_tickers.py in Sept 2026.)

HIGH (8):     B     — Ontario class action certified, $3-7B exposure
              NEE   — Louisiana coastal litigation + FERC proceedings
              VALE  — Brumadinho criminal charges reinstated April 2026
              CHRW  — SCOTUS 9-0 Montgomery ruling, state tort liability
              BA    — DOJ guilty plea (fraud conspiracy, 737 MAX),
                      criminal exposure, deferred prosecution
              AMZN  — FTC antitrust + Anthropic regulatory (June 2026)
              CRM   — Backpage 300+ plaintiffs, trial Fall 2026
              CB    — Ontario class action certified
              AAPL  — EU DMA investigations (10% global revenue exposure),
                      DOJ antitrust suit, Epic Games criminal contempt referral
```

This section predates the current session and was not independently
re-verified — treat as historical unless refreshed.

---

### Known Issues / Watchlist

**Open as of Oct 26, 2026:**
- **SEC `companyfacts` lag (NEE, C, XEL, DUK, SRE, AEP)** — newest 10-Qs
  exist in the filings index but not in SEC's XBRL API, so the table is
  flagged STALE with the cause named. No tag change can recover them.
  Idea not yet tried: the `companyconcept` endpoint.
- **Nova reruns by name after they report:** MSFT, AMT, SCCO (10/27);
  Jay plans a Nova earnings run next week.
- **Atlas / Mercury data gaps:** Eurozone M3, Japan M2, UK M4 are
  ~3 years old (poison cross-country money comparisons); central-bank
  gold buying has no source; crypto-ETF flows pending (above).
- **Mercury data-gap self-report** — `pipeline_health.py` greps Mercury's
  "Data gaps" text for "energy price", "gold", "BDI", "baltic" as CRITICAL.
  The permanent central-bank-purchases note in `get_gold_drivers` is
  worded without those words on purpose, so it is listed as a gap
  without tripping that WARN every week. A genuine gold-price failure
  still trips it.
- **XOM Note 7 litigation extraction**, **LOW DOJ role** and **DE federal
  inquiry** (Nova legal) still unresolved.
- **Jansky small items:** GILD duplicate section 13, QSR section 13
  cross-reference, SCCO N/A insider rows, C SEC-vs-Yahoo EPS ($6.99 vs
  $10.26 — GAAP vs adjusted, now labeled), CMG docket pull before the
  10/28 print, "$500K approval" prose leakage (superseded-approval fix
  in `176253c` — not yet confirmed on a live run), a within-sector tier
  requirement.
- **SearXNG pool emptying** — mitigated by `searxng_preflight.py`; more
  engines and quota review pending; the weekly runs are manual, so the
  preflight is a step to run by hand at the start.
- **Housekeeping:** `macro_backdrop_2026-*.yaml` in `~/stock_dashboard`
  should be moved once into `reports/`; untracked
  `macro_briefing_2026-09-26.md` was moved out of the repo folder 10/26.
- **Not live-verified yet (deployed or tested with mocks only):**
  BDI weekday/HTML date parsing, ETF flow estimates (baselines only),
  `weekly_mercury.py` prompt wiring for `gold_drivers`/`etf_flows`.

- **`nova_legal.py` raw-field encoding (Aug 2026) — FIXED Nov 9, 2026.**
  `call_tool` now decodes `r.content` as UTF-8 (see Nov 9 entry). Records
  written before the fix keep the garbled raw fields until re-run.
- **`pipeline_health.py` Nova-earnings-coverage expectations (Aug 2026,
  possibly open)** — not yet confirmed whether this still treats partial
  earnings coverage as a gap; worth checking.
- **Buy/hold trade-pitch bias — fixed, not yet validated (Sept 2026)**
  — see `sector_ranking.py`/`weekly_mercury.py` notes above for the full
  fix. Real prompt changes shipped; no live pipeline run has confirmed a
  `REDUCE_POSITION` pitch actually appears yet. Also worth watching for
  overcorrection (too-eager reduce pitches) once it does start firing,
  not just confirming the count is no longer zero.
- **The DeepSeek V4 Flash 0731 self-narration/rewrite behavior is not
  fully resolved (Sept 2026, open)** — see Agent Profiles & Models →
  Reasoning effort for the full history. Current defenses (the
  `_salvage_ticker_entries()` recovery system, explicit anti-hedging
  prompt instructions) mitigate data loss when it happens but don't
  prevent the behavior itself. A single clean run doesn't prove it's
  gone — watch for recurrence, especially in any JSON-output call that
  hasn't yet been hardened with salvage/retry logic.
- **NVIDIA Nemotron trial failure, undiagnosed (Sept 2026, open,
  deprioritized)** — a one-off test of `nvidia/nemotron-3-ultra-550b-a55b:free`
  on Jansky's trade-decisions call produced a fixed 91-character
  response, identical before and after a retry, that never parsed. Raw
  response text was never captured (no debug-file saving on this call,
  and it wasn't preserved in terminal scrollback). Worth adding
  debug-file saving to `jansky_review.py`'s decisions call if this model
  (or any alternative to DeepSeek V4 Flash) is revisited.
- **`_salvage_ticker_entries()` duplicated across two files (Sept
  2026)** — identical implementation now lives in both
  `sector_ranking.py` and `jansky_review.py`, since these are
  independent scripts with no shared library. Minor tech debt: any
  future fix to this function needs to be applied in both places by
  hand. Same pattern already flagged for the ETF ticker list existing
  in four places.
- **Nova earnings coverage** — check current batch results directly
  rather than assuming a fixed rate; coverage varies with SearXNG engine
  health and which tickers are in a given `--stale-only` batch (foreign
  20-F filers and names without a fetchable wire-service release are
  structurally harder). Not itself a bug unless failure patterns look
  systemic (e.g. everything failing identically) rather than the normal
  mix of per-ticker misses.
- **MACD/Bollinger Band/volume** absent from technicals feed — webmcp
  enhancement needed
- **Foreign filer revenue** N/A in SEC XBRL (RIO, BHP, NVO, VALE, AEM)
  — expected limitation. Foreign filers ARE correctly handled for legal
  research (20-F path confirmed working, Aug 2026) — this XBRL-revenue
  gap is separate and still present.
- ~~**RBOB Gasoline / Heating Oil** — EIA v2 route still unreliable~~ —
  **fixed Sept 22, 2026**, see Resolved Issues below. FRED fallback
  (GASREGCOVW / DHOILNYH) remains in place as a safety net either way.
- **BoJ/BoC FRED rates** — BIS-sourced IR3TIB01 series lag ~1 quarter;
  BoJ shows 0.30% (actual differs), BoC shows stale values.
  Not a pipeline error — FRED data lag.
- **GOOG/GOOGL dual-class** — watchlist has GOOG only; GOOGL position in
  holdings is visible to Jupiter via `HOLDINGS_ALIASES`.
- **Mag7 trade pitches** — model occasionally produces `?` ticker in
  rankings JSON (malformed JSON artifact). `repair_sector_ranking.py`
  auto-detects and can repair individual sectors. Likely the same
  self-narration root cause as the broader Sept 2026 JSON corruption
  work — the salvage system should now catch this too, not yet
  specifically re-confirmed against this exact symptom.
- ~~**`Gold/Copper ratio` returning `0.00`**~~ — **fixed Sept 22, 2026**,
  see Resolved Issues below (was a metric-ton vs. pound unit bug, not a
  missing-data issue). (Note: the paired complaint in the same report,
  "Live Cattle NASS quote data error," is a `400 Bad Request` from the
  USDA NASS API, confirmed still present in the *retail/supplementary*
  NASS block, separate from and unaffected by the CME-futures section
  added above it — that one's a credential/API issue, not something
  fixable in code; still open.)
- **Metals staleness** — worth a fresh check; the original "agriculture/
  livestock/metals staleness" complaint turned out (on investigation) to
  be genuinely about agriculture and livestock specifically — both now
  resolved (see app4.py notes above). Metals weren't independently
  confirmed stale; `get_metals_prices()` wasn't part of this pass.
- **DXY/rates cross-source date mismatch** — same report, DXY dated one
  week behind the rates data within the same report. Not yet
  investigated.
- **Crypto ETF flow data (FBTC/IBIT) — partly addressed Oct 26, 2026.**
  `get_etf_flows` now estimates creations/redemptions from implied
  shares (`totalAssets / navPrice`) snapshotted each run (see MCP Server
  Details → app4.py). It is an approximation with a built-in lag: needs a
  snapshot at least 5 days old, so the first real numbers arrive with the
  next weekly run, and Yahoo's asset figure may update less often than
  daily ("cannot tell flat from stale"). No dedicated flow source
  (Farside / SoSoValue) is wired in. Jansky rated this gap HIGH for BITQ
  (the portfolio's most at-risk CCC exposure).
- **`mcp_servers`** commented out in `~/.hermes/config.yaml` on Jetson to
  prevent gateway startup warnings

---

### Resolved Issues (October 2026)

Commits: `4c66ec3` (Oct 17), `c8a0543` (Oct 20), `ffa16e9`, `176253c`,
`340f291`, `5a8ed17` (Oct 24), `1b6f096` (Oct 26). Items marked (live)
were confirmed against real output; the rest were tested with mocks.

- ✅ **Nova earnings records came from search snippets** — now SEC 8-K
  Item 2.02 / 6-K releases first (see `nova_earnings_call.py`). (live:
  SO, BHP stays web, VALE/RIO/NVO/AEM resolve)
- ✅ **6-K scan returned a cover page / missed VALE's release** — cover
  strip, name-hint ordering, 60-filing cap, 1.2 MB skip, weak fallback
  removed. (live)
- ✅ **6-K path skipped large results documents** — AEM (3.35 MB) and RIO
  (3.07 MB) fell to unreliable web search; NVO's H1 report likewise.
  Large HTML is now read. (live: AEM, RIO, NVO all resolve via SEC,
  Oct 31)
- ✅ **ETF flow proxy produced false inflows** — see the Oct 31 finding
  under `get_etf_flows`; stale-assets guard added. (live)
- ✅ **Mojibake in Nova SSE text** — `r.encoding = "utf-8"`. (live)
- ✅ **Recast/supplement filings treated as the quarter's release** —
  rejected with accurate reasons.
- ✅ **EPD SEC table frozen at 2011** — EPS concept discovery (`176253c`).
- ✅ **XOM resolved to a holding-company CIK** — multi-registrant
  fallback (`c8a0543`, app.py and app3.py).
- ✅ **Stale SEC table with no explanation** — lag attribution via the
  filings index (NEE, C).
- ✅ **Jupiter/Mercury calls failing with `--reasoning`** — removed
  (the current Jupiter model, deepseek-v4.1-flash via OpenRouter,
  rejects it with `invalid_params` and returns nothing). A 61-char
  "summary" used to print a green check and the run carried on for 128
  tickers; now anything under 800 chars is a failure and the run stops
  after 3 in a row (`ffa16e9`). Atlas YAML is also written dated into
  `reports/`.
- ✅ **Mercury "Crude inventory error:" (empty message)** — httpx timeout
  stringified to ""; longer timeout, retry, FRED fallback (`4c66ec3`).
- ✅ **Spot vs futures oil read as a broken feed** — both shown, labeled.
- ✅ **Atlas YAML missing CPI / Michigan expectations / oil** (`c8a0543`).
- ✅ **Jansky stale-flag detector false positives** — "no longer" no
  longer matches; "not current" is matched as a phrase (`176253c`).
- ✅ **Superseded approvals leaking into Jupiter prose** — `superseded`
  approvals are not injected (fix shipped; live confirmation pending).
- ✅ **REYN ownership showed 106%** (insider 74.1% + institutional 32.1%)
  — overlap warning and real free float 25.6%. (live)
- ✅ **VST revenue understated** — ASC 606 tag excludes hedging results;
  total `Revenues` now preferred per period; 2022/2021 annual revenue also
  corrected ($13.73B / $12.08B, were $15.63B / $17.70B). (live)
- ✅ **NEE revenue showed rounded contract-only figures** ($25.80B vs real
  $27.41B for 2025) — a pre-existing bug, not caused by the VST change;
  utility total tag ranked above the contract slice. (live: NEE, XEL, DUK)
- ✅ **Missing Q4 rows for non-calendar fiscal years (ADSK, MSFT, ...)**
  — fiscal-year-aware derivation. (live)
- ✅ **HON spin-off read as real growth** — scope-change, one-time-gain and
  unreliable-Q4 flags; Yahoo extreme-growth caution. (live)
- ✅ **Mercury had gold's price but not its drivers** — `get_gold_drivers`
  (live).
- ✅ **BDI reading with no verifiable date** — date parsing and 14-day
  age limit; stale reading kept out of the backdrop YAML.
- ✅ **Nova skipped tickers that had just reported (Oct 31)** — the 85-day
  window and the 30-day no-data cooldown were checked BEFORE the SEC lookup,
  so a company that reported this week stayed skipped if its saved record
  was <85 days old or in cooldown (37 tickers were in cooldown on Oct 31).
  `main()` now probes SEC (`probe_sec_release`, header-only) for every
  skipped ticker and promotes any whose newest release is more than 3 days
  newer than the saved `call_date`. Skipped-cooldown tickers are listed by
  name. This also closes the "reports again within 85 days" gap, so
  `STALE_DAYS` can stay at 85. (mock-tested; first live run pending)
- ✅ **Nova re-synthesized identical releases (Oct 31)** — AMD, PFE, SO,
  CI, AAPL, ... (88-93 days old, company not yet reported) were rewritten
  each run. `research_earnings` now returns `unchanged` when the SEC release
  date equals the saved `call_date` and the saved source is `sec_*`; the
  summary line shows `= Unchanged`. `--force` / named tickers still rewrite.
- ✅ **`diag_xbrl.py` could only show a fixed concept list** — `--scan`,
  `+Concept`.

### Changes (December 5, 2026 — second materiality run; winter wheat year tag; key hygiene)

Verdicts 59 ACCUMULATE / 61 WATCH / 8 AVOID (Nov 28: 59 / 64 / 5). Materiality: Immaterial 78,
Manageable 49, Material 1. FLUT is the first Material rating and is AVOID. High-legal names: 9 of 23
are ACCUMULATE (Nov 28: 15 of 24); the 7 that moved to WATCH did so for non-legal reasons in their
summaries. AMGN dropped off the High list (probably a Nova re-run; not checked). Jansky approved 7 of
8 pitches (8 of 8 decisions parsed, no duplicates); settled at the Dec 4 close, cash $30.10M (15.9%),
portfolio $189.49M.

- ✅ **UNH NEW $500,000 rejected by Jansky**: legal exposure (DOJ False Claims Act matter) sits on the
  same Medicare Advantage business as the thesis, no Nova record was cited for a new position, and the
  chart failed Jupiter's own standard. Left as rejected.
- ✅ **Weekly pitch cap, as the code reads** (`select_weekly_pitches` in `sector_ranking.py`): buys and
  reductions have separate caps (`max_weekly_pitches`, Jay's value 5, code default 7; `max_weekly_reductions`, same as the buy cap when absent). Ranking is
  `_pitch_score`: conviction score, +1.5 for a buy on an ACCUMULATE name, -0.5 for a buy on a WATCH
  name, plus up to 0.1 from the sector rank score. A buy on a WATCH name needs score >= 9
  (`watch_buy_min_score`). So the Dec 5 drops (MSFT score 8, C score 7) are explained by score
  ordering; which filter dropped MSFT was not checked in the log.
- ✅ **Winter wheat crop progress was reading last season's crop** (`mcp/app4.py`,
  `get_crop_progress`): it queried NASS with `year=current year`, but winter wheat is filed under its
  harvest year, so this autumn's ratings are tagged 2027. The fetcher stayed on the 2026-07-05 reading
  (47% poor/very poor), which Mercury's wheat thesis then used and Jansky flagged HIGH. Now winter
  wheat queries both years and keeps the newest week: week ending 2026-11-29 is 57% good/excellent,
  11% poor/very poor. Corn and soybeans stay current-year only. The Dec 5 Mercury report still has the
  wrong wheat thesis (no wheat trade was pitched).
- ✅ **API keys no longer printed by `httpx` request logging** (`mcp/app.py`, `app2.py`, `app3.py`,
  `app4.py`): `httpx` and `httpcore` loggers are set to WARNING. The INFO lines printed the full URL,
  key included (FRED, EIA, USDA NASS take the key as a query parameter).
- ✅ **`obsidian_config.json` still overrode `legal_stale_days` with 90** after the Nov 28 default
  change; set to 180 on the Jetson (the file is git-ignored via `*.json`, so it is not in any commit).
- ✅ **Nova freshness (Dec 12)**: `legal_stale_days` is now read from `obsidian_config.json` by
  `nova_legal.py`, `weekly_research.py` (including the "over N days old" text in Jupiter's stale note)
  and `pipeline_health.py` (fallback 180) through the new `staleness.py`. Added the pre-Jupiter gate
  `pipeline_health.py --nova-only` (run-order step 0c, capped at 10 names a week, oldest first) and
  `nova_legal.py --dry-run`. Default `nova_legal.py` stays event-only: flagged names with current
  records are listed with Jupiter's reason and a `--force` suggestion. Earnings logic unchanged.
- ✅ **Dec 19 (Jupiter run review):** the Delta Tracker's `MA FLIP` compared the whole MA Signal string
  (price-vs-MAs suffix and "N sessions ago" included), so 5 of 5 flags on Dec 19 were false. It now
  compares the 50D/200D structure only (`_ma_state` in `sector_ranking.py`). The dashboard's MA Signal tile
  shows a short label (Golden Cross / Death Cross / 50D above or below 200D, full text on hover; display
  only). Pitch-cap exact ties now use position weight (see the pitch cap section).
- ✅ **Financial-currency guard (Dec 19, `mcp/app.py`)**: NVO's price and EPS are USD but Yahoo gives
  revenue, FCF, cash and debt in DKK, so Price/Sales (0.51x), Price/FCF (3.9x) and EV ratios were about
  6.5x too cheap, and Jupiter rated NVO ACCUMULATE 9.0 partly on them (a $500k NEW_POSITION settled
  Dec 19). `_normalize_financial_currency()` runs in `get_stock_info`, `get_fundamentals` and
  `get_earnings`: when `financialCurrency` differs from `currency` it tests the numbers (revenue x margin
  vs EPS x shares), converts at Yahoo's FX rate only if they match the financial currency, recomputes
  P/S, P/FCF and EV ratios, withholds PEG, and prints a "Currency note" line. A scan of all 128 tickers
  (Dec 19) found exactly two mismatches: NVO (DKK) and VALE (BRL; its revenue showed as $215.8B against a
  $41B market cap, which is also what "VALE balance sheet" in Jansky's known-issues list was). Two tests vote:
  net income implied by revenue x margin vs EPS x shares, and book equity implied by debt/(D/E) vs market
  cap/(P/B). The first does not fit VALE (TTM one-offs); the second fits both. Convert only if one test
  says "financial currency" and none says "price currency". Corrected: NVO about 3.3x sales and 25x
  price/FCF; VALE about 1.1x sales and 26x price/FCF (was 0.19x and 4.8x). The annual revenue trend in
  `get_earnings` is not converted.
- ✅ **Pass 21 now sees Jansky's own earlier notes (Dec 19, `jansky_review.py`)**: `pass_trade_review(data,
  pass_notes)` attaches, for each pitched ticker, the paragraphs of this week's synthesis and of its sector
  review (Mercury's review for ETFs) that name it (`_pitched_ticker_findings`, at most 3 paragraphs per source,
  600 chars each, 12,000 chars in all, sized against the 128,000-byte argv budget). The prompt tells Jansky to
  weigh them: a pitch resting on inputs its own review called unreliable or "not actionable" should be rejected
  unless other verified grounds exist; a shaky thesis is not by itself a reason to reject a reduction. Cause: on
  Dec 19 Pass 21 approved NVO while Pass 20 called it not actionable, because Pass 21 never saw Pass 20.
- ℹ️ Pass 21 duplicate-VDE / "8 of 9" parse problem from Nov 28 did not recur; cause still unidentified.

**Outstanding items**
- Key-scrubbing helper: `raise_for_status()` (about 30 calls) puts the full URL, key included, in the
  exception text, and some handlers write it into tool output (for example `NASS UNAVAILABLE — {e}`),
  which lands in Mercury's research files and the report. Needs a shared function that strips
  `key=...` from error strings. Jay will rotate the keys (USDA, FRED, EIA) later.
- VDE collision and an ETF-pitch guard (Jupiter's pitch prompt shows ETFs; collision-safe approvals).
- Optional price-drift guard in settlement.
- Mercury: retire or source the stale EZ/Japan/UK money aggregates (2023-11 vintage) and the Baltic Dry
  scrape; Jansky asked for both.
- Jansky data-quality items not yet chased: FINRA short-interest and insider feeds (ALL, DLR, C, META,
  ADSK), MSFT docket date, five FCF reconciliation conflicts, VALE balance sheet, WELL earnings record,
  COST trim-versus-WATCH label.
- Jansky Telegram bot on Shogun may need the new OpenRouter key.

### Changes (November 28, 2026 — first run on the materiality prompt; settle at the weekend close)

First Saturday run with the Nov 23 Jupiter prompt (`d8c3466`). Verdicts went from 42 ACCUMULATE /
65 WATCH / 21 AVOID to 59 / 64 / 5 (counted from the sector listing and confirmed with
`verdict_mix.py`). Of the 24 High-legal names, 15 are now ACCUMULATE (AMGN, AMZN, BA, CHRW, CRM,
CVS, ELV, FCX, GOOG, IP, LLY, LMT, META, RTX, WFC); the other nine were WATCH (AAPL, BHP, BYD,
HUM, INTC, RIO, VST) or AVOID (FLUT, VALE), for non-legal reasons stated in their summaries.

- ✅ **Materiality line landed.** 128 of 128 summaries carry it (C's is mid-paragraph rather than
  on its own line). Ratings: Immaterial 70, Manageable 58, Material 0, Existential 0; all 24
  High-legal names are Manageable. No ACCUMULATE is rated Material or Existential. WFC, META, GOOG,
  CVS and ELV size the driving proceeding against market cap and free cash flow; LLY and VST say the
  exposure cannot be sized from the data. BA is borderline (Jupiter itself calls its settlement
  outflow a meaningful share of free cash flow on a 738% debt/equity balance sheet). The Material
  tier has not been exercised yet; watch whether it ever fires.
- ✅ **`verdict_mix.py` reads the Materiality line**: counts per rating, ACCUMULATE names rated
  Material/Existential (should be none), each High-legal name with verdict and rating, and tickers
  without a line. The regex accepts the line anywhere in the text.
- ✅ **`settle_portfolio.py --as-of DATE [--settle-date DATE]`**: prices the refresh and every fill at
  that date's close (or the last close before it), and stamps `trade_log` / `price_date` with the
  settle date (default: the as-of date). `--settle-date` alone is rejected. Reason: the Nov 21
  trades were settled on Monday Nov 23 at live prices, not at the weekend convention (previous
  Friday close).
- ✅ **Nov 23 settlement restated at the Nov 20 close** (one-off, `restate_settlement.py`): reversed the
  13 fills of 2026-11-23 from the trade log (share counts from the settlement printout; DVN's
  deleted position restored from its $50.73 average cost = $500,000 basis) and checked that cash
  returned to Jansky's pre-trade $26,894,228 ($26,894,227.55). Then
  `settle_portfolio.py --as-of 2026-11-20 --settle-date 2026-11-21` re-settled them, and
  `--skip-settlement` marked the book to the Nov 27 close ($189.30M, cash $28.50M = 15.1%). The file
  before the restatement is `neptune_holdings.bak_20261128.json`. Example: NVDA's $1M add filled at
  $125.53 (7,966 sh) instead of $164.23 (6,089 sh). The script is specific to that settlement.
- ✅ **Not a bug: the NVDA +19.9% Delta Tracker line.** NVDA really closed at $125.53 on Nov 20 and
  $165.05 on Nov 23. yfinance `.info` and `history()` agree on closes (checked for 7 tickers), so
  the "`.info` basis mismatch" suspicion was wrong. Design gap noted: a pitch is evaluated on the
  Saturday price and fills at the settle-time price, with no price-drift check.
- ✅ **Jansky dashboard badges were always FLAG for Nova and Jupiter** (`jansky_review.py`). Causes: (1)
  `build_report` counted Nova records with no date as 9999 days old, so every intentionally blank legal
  or earnings record made Nova "stale"; (2) any Python note on any ticker (loose stale wording, missing
  NOVA_FLAG_DATA line, a 90-day-old legal record) flagged the whole sector. Atlas and Mercury could
  never flag, because their badge was only "did the pass return text". Now:
  `apply_flag_policy()` gives a badge or an attention entry only for hard problems (missing or empty
  summary, no parseable verdict, stale wording plus genuinely stale Nova earnings, needs_research with no
  legal record); soft notes stay in the report JSON (`flags`) and in Jansky's prompt. Nova FLAGs only for
  dated stale earnings, missing earnings, or legal older than `legal_stale_days`, now 180 (was 90; matches
  "3-month-old legal is fine, re-run on a new legal event"). Jansky's per-ticker OK/FLAG prompt now says
  to FLAG only what could change a verdict or trade. The High/Critical Legal Risk box is removed from the
  tab. `rerender_jansky.py` re-renders the saved report with the current policy without re-running Jansky.
  `Jansky_SOUL.md`: legal staleness is >180 days and never a reason to recommend a refresh before that.
- ⚠️ **Open: Jansky pass 21 decision parse (Nov 28)** printed "8 of 9 decisions, rest PENDING" and
  listed VDE twice. `jansky_trade_feedback.json` is keyed by ticker, so a duplicate collapses to one
  entry. Pending: find which pitch was not decided and why VDE appears twice.

### Changes (November 23, 2026 — Jupiter legal materiality)

First run of the new verdict-definition prompt (`1781e88`, Nov 21): 42 ACCUMULATE / 65 WATCH /
21 AVOID (last week 1 / 123 / 4; sector listing, hand count). The prompt's rule "High or Critical
legal risk rules out ACCUMULATE" held: none of the 19 High-legal names from the Sept records was
ACCUMULATE (8 AVOID, 11 WATCH; CVS WATCH, FCX AVOID after this week's re-runs), and AVOID ran 42%
among High-legal names against 16% overall. Jay's call: legal risk is relative to company size
(AAPL, GOOG, AMZN etc. are not a concern) and at least half of the High names should be
ACCUMULATE-eligible. No quota was added (a forced quota caused the Sept verdict/summary mismatch).

- ✅ **Legal rule changed from severity to materiality** (`weekly_research.py`, Jupiter's prompt):
  - Section 9 gains a required line `Materiality:` rating the exposure Immaterial / Manageable /
    Material / Existential relative to this company's size (market cap, annual free cash flow,
    cash and liquidity in the DATA), naming the one proceeding that drives it. Material or
    Existential = worst case is a large share of equity value or earnings, or a structural remedy
    (injunction, breakup, product ban, loss of license), or unquantifiable exposure at a company
    too small or leveraged to absorb it.
  - ACCUMULATE: a High or Critical severity label from Nova or the 10-K no longer rules it out;
    Material or Existential exposure does. AVOID: "Material or Existential legal exposure relative
    to company size" replaces "High or Critical legal risk". MOMENTUM and the IMPORTANT RULES say
    "material legal exposure" / "judged relative to company size".
  - The Nova legal block injected into the prompt now ends with a note that Nova's risk level is
    severity and not scaled to company size. Nova's own rubric (`nova_legal.py`) is unchanged.
  - Jupiter's `SOUL.md` carried the old rule ("serious unresolved litigation is not an
    ACCUMULATE") and is updated to match: legal risk judged relative to company size, and Nova's
    risk level is severity, not materiality (`Jupiter_SOUL.md`; lives in the Jupiter profile, not
    in the repo).
  - Nov 21 High-legal names (24): 13 WATCH (AAPL AMGN AMZN BYD CRM CVS GOOG INTC LLY LMT RIO RTX
    WFC) and 11 AVOID (BA BHP CHRW ELV FCX FLUT HUM IP META VALE VST); none ACCUMULATE.
  - Verdict parsing is unchanged (`Overall Verdict` regex); nothing parses the Risk level or the
    new Materiality line. To check on the next run: `python3 verdict_mix.py --why` (ACCUMULATE
    count among High-legal names, and the stated reasons for the rest).

- ✅ **Jansky pass 10 (Banks) failed: `[Errno 7] Argument list too long: 'jansky'`** (Nov 23). Not
  a model-context limit: `_call_jansky` passes the whole prompt as one argv string, and Linux caps
  a single argv string at 131,072 BYTES (E2BIG; a kernel constant). Banks was 138,248 chars (9
  tickers); the new Jupiter prompt writes longer summaries (Materiality and Counter-case lines),
  and other sectors sat close (Real_Estate 123k, Insurance 122k chars). The Synthesis pass already
  had a byte budget; the sector passes did not. `pass_jupiter_sector` in `jansky_review.py` now
  builds the prompt, and if it exceeds `SECTOR_PROMPT_MAX_BYTES` (128,000 bytes, counted in UTF-8
  bytes, not chars; the Synthesis pass keeps its own 120,000) reviews the sector in the fewest
  balanced parts that fit, each with COMPLETE
  summaries (Banks: 4 + 5 tickers), labelled "[Part k/n: tickers]" in the sector note. Nothing is
  trimmed. The "Context: N chars" line counts characters, so it understates bytes when summaries
  hold box-drawing or em-dash characters. The other agents' prompts are well under the limit
  (Jupiter's data is capped at 85,000 chars). If Hermes' oneshot mode can read a prompt from stdin
  or a file, that would remove the limit and the split could be dropped. Mock-tested with
  Banks-sized, unicode-heavy and oversize sectors. Nov 23 re-run: Banks split 4 + 5, both OK
  (141,279 bytes). Insurance (124,363 bytes) and Real_Estate (126,453) were also split at the
  first 120,000 budget though they had run fine unsplit that morning, hence the 128,000 sector
  budget. `jansky -z -` does not read stdin (the model receives the literal "-"), so splitting
  is the only route past the limit.

- ✅ **Atlas's prose never mentioned oil; its summary prompt was cutting off the YAML**
  (`weekly_macro.py`, Nov 23). The macro YAML has had `wti_4w_change_pct` / `brent_4w_change_pct`
  / the Brent-WTI spread since Nov 9 (Nov 21: WTI -17.0, Brent -19.3), and Jupiter and Mercury
  read the YAML directly. But `generate_summary` sent `raw_text[:12000]` and the sixteen sections
  total ~19,200 chars, so the cut kept only 59% of Fed Communications and dropped the whole
  BUILD YAML BACKDROP section (oil, CPI as-of, the risk flags) before Atlas wrote a word. Jansky's
  "oil never made it into Atlas's backdrop" was therefore half right: in the YAML, not in the
  commentary. Fix: the cap is now 30,000 with a printed warning if it ever cuts, and Section 2
  (Inflation Picture) asks for oil when present: the 4-week move and Brent-WTI spread, a 10%+
  move treated as a headline factor, pass-through to PPI/CPI, breakevens and energy-linked
  sectors, and no cause the data does not state. Atlas's `SOUL.md` is deliberately NOT prepended
  to the oneshot prompt (see the comment in `generate_summary`), so the prompt in
  `weekly_macro.py` is what drives the weekly briefing; `Atlas_SOUL.md` carries the same
  guidance for consistency. Mock-tested: the YAML and the full Fed text now reach the prompt.

- ✅ **Jansky's `SOUL.md` brought up to date** (`Jansky_SOUL.md`, lives in the Jansky profile, not
  the repo): 21 passes (4-19 are the 16 sector passes, 20 synthesis, 21 trade review; split sectors
  arrive as "PART k of n"); a Pipeline Design Decision that SEC XBRL `companyfacts` lags the filings
  (known upstream lag, not a failed updater); and "Rating Methodology (In Development)" replaced by
  the shipped methodology (explicit verdict definitions, legal risk by Materiality line, Jansky must
  not flag ACCUMULATE on a High-severity name whose Materiality is Immaterial or Manageable, and
  still must not comment on the verdict distribution or recommend prompt changes).

### Resolved Issues (November 14, 2026 — Jansky's 11/14 review)

Context: this week's Jupiter run (10:38) used the OLD "stingy ACCUMULATE" prompt; the new
verdict-definition prompt in `weekly_research.py` was committed at 13:27 (`1781e88`) and has not
run yet. Verdict mix this week: 1 ACCUMULATE / 123 WATCH / 4 AVOID. Jay said to ignore Jansky's
Nova-record complaints this week (DDOG/FLUT/QSR summaries predated their new legal records).

- ✅ **Atlas CPI YoY printed N/A for all 128 tickers (regression from the Nov 9 date-matching)** —
  October 2026 CPI posted and FRED has no October 2025 CPI (shutdown), so the date-matched
  12-month change found no base and returned None. New `_yoy_latest` / `_yoy_asof_note` in
  `mcp/app2.py` return the YoY at the newest month that has a year-earlier value, with its date.
  The yaml now has `core_cpi_yoy_as_of` / `headline_cpi_yoy_as_of` and a risk flag explaining
  the gap; `get_cpi_data` and the macro snapshot show "as of" too; the core-CPI-vs-core-PCE gap
  compares both at the same month. Live: core 2.57, headline 3.72, as of 2026-09-01. (live)
- ✅ **CourtListener timeouts saved as data** — `fetch_courtlistener` returned
  `"Error fetching CourtListener data for '<name>': "` (empty message: httpx timeouts have an
  empty `str(e)`), and `nova_legal.py` only treated text starting with `ERROR` as a failure, so
  FCX/GE/RTX (last week) and QSR (today) were saved with a ✓. Fix: 60s timeout with one retry and
  the exception class in the message (`mcp/app3.py`); `nova_legal.py` retries any `Error...`
  result twice (8s, 20s) and marks it ✗. QSR/FCX/GE/RTX re-run clean. Still holding failed court
  text from before the fix: NVO, CMG, CVS. CMG and CVS re-ran clean; NVO failed for a different
  reason (next item). (live)
- ✅ **NVO CourtListener 400 Bad Request** — the company name "Novo Nordisk A/S" was not stripped
  of `A/S`, and the slash went into the query (`A%2FS`), which the dockets endpoint rejects.
  `fetch_courtlistener` (`mcp/app3.py`) now strips foreign legal forms (A/S, ASA, AB, AG, SE, N.V.,
  B.V., S.A., S.p.A., KGaA, Oyj, S.A.B. de C.V.), including stacked suffixes, and replaces any
  remaining `/` with a space. NVO re-run: court 6,779 chars (Ozempic/Wegovy product-liability suits,
  E.D. Pa.), risk Moderate, confidence Medium. Any foreign filer whose name had a slash or a European
  legal form had no court data before this. (live)
- ✅ **Jansky saw only 15 of 24 High/Critical Nova tickers** — `jansky_review.py` listed
  `high_risk[:15]` in the Nova pass prompt (dashboard `[:10]`); now 40 and 30.
- ✅ **`get_energy_prices` EIA rows were weekly averages** — with no `frequency` parameter the EIA
  v2 route returns its weekly series, each row the mean of that week's daily prices dated by the
  week's last day (Brent "100.41 [11-06]" = mean of Nov 2-6; the 11-06 close was 97.83). The
  4-week change therefore compared weekly averages (Mercury Brent -21.2%, weeks ending 10-09 vs
  11-06) while Atlas compared daily closes (-27.2%, 10-14 vs 11-11), and the same-date futures
  reconciliation compared an average with a close. `mcp/app4.py` now requests `frequency=daily`
  for RWTC, RBRTE and RNGWHHD (weekly fallback labeled "WEEKLY AVERAGE"; gasoline and heating
  oil stay weekly). Live: WTI 89.62 / Brent 92.14 [2026-11-11], 4-week -6.98% / -27.19% vs
  2026-10-14, matching Atlas. Values print with 2 decimals (EIA returned "3" for 3.00). (live)
- ℹ️ **GILD "duplicate" insider sale is real** — Dickinson and Mercier each sold 3,000 sh at
  $156.22 on 2026-10-16 with different owned-after (161,096 / 113,684). Separate filings; no dedupe
  bug. (`get_insider_trades` reads one reporting owner per filing; joint filings would be the
  case to watch.)
- ℹ️ **Summary artifacts** (`scan_summary_artifacts.py`): five real in 128 summaries (MRK leaked
  "wait, per Nova..."; ODFL "Nessun"; PKG "WestRock/Smuri"; CCK "ÜMildly"; NEE "Tata" which the
  scan misses). The scan also reports accented company names, "x" and "wait-and-see" as hits.
  No lint added; revisit after the new prompt runs.
- ℹ️ **Legal-risk label and the new ACCUMULATE rule** (for the rating methodology): the prompt
  says High/Critical legal risk rules out ACCUMULATE and lists it as a typical AVOID reason, but
  Nova's rubric defines High as "significant litigation with material exposure" with no scale
  against company size, so 24 of 110 records are High (including AMZN, AAPL, GOOG, META). The
  label also moves between runs (TSLA and GILD High -> Moderate on the same text, FCX Moderate ->
  High). Options: add a materiality scale and a separate enforcement tag to Nova's rubric, or let
  only Critical (or High + deteriorating fundamentals) bar ACCUMULATE. Jay is deciding offline.
- ℹ️ **For Jansky's SOUL.md / Jupiter prompt**: the Utilities/Citi "stale XBRL quarterly table" is
  the known SEC `companyfacts` lag (quarters are read from the filings by design), not a failed
  job; the 21 passes are Atlas, Mercury, Nova, 16 sector passes, synthesis and trade review (so
  SOUL.md should say 16 sector passes); transcript absence and intentional blank Nova legal
  records are by design and should not appear as section-11 gaps.
- Tools added: `show_jansky.py` (dump `jansky_latest.json` as text), `scan_summary_artifacts.py`.

### Resolved Issues (November 9, 2026 — Jansky's 11/7 review, first pass)

- ✅ **MA label said "DEATH CROSS" for names above both averages** (NEE, SO, DUK) —
  `get_technicals` labeled the STATE ma50<ma200 as a cross. It now looks back 30 sessions
  for a real crossover and prints `GOLDEN/DEATH CROSS on <date> (N sessions ago)`;
  otherwise `50D above/below 200D (… no cross in last 30 sessions)`, plus
  `| price above/below both MAs` or `between the MAs`. Fixed in `mcp/app.py`.
- ✅ **pipeline_health Mercury WARN "gold, baltic" was a false positive** — the check
  searched Mercury's gap text for keywords, so "gold basing thesis" (impact clause) and a
  10-day-old BDI print tripped it although `get_metals_prices` and `get_baltic_dry` returned
  data. It now judges each gap line: flag if `impact: HIGH`, or if the subject mentions a
  critical series AND says missing/unavailable. Today it correctly names soybean crop
  condition and the EIA crude conflict.
- ✅ **EIA spot vs futures "conflict"** — different dates, not bad data. (Nov 14 correction:
  the EIA rows were WEEKLY AVERAGES, not daily prints, so the Nov 9 basis numbers compared an
  average with a close; see the Nov 14 entry on `get_energy_prices`.) `get_energy_prices`
  (`mcp/app4.py`) now prints a same-date reconciliation: spot vs the futures close on EIA's
  print date, and the futures move since (Oct 30: WTI basis +$1.47, Brent +$3.53; futures
  since −17.7% / −22.4%). The old "Brent–WTI summary" sentence that blamed Dated Brent
  premium was removed. EIA spot series came back WEEKLY (Friday dates) and the 4-week change
  now prints its comparison date. (Nov 14: those weekly rows are averages, so the basis numbers
  above are superseded; spot is now requested daily.)
- ✅ **Yahoo returns N/A for Free Cash Flow / Total Cash / Total Debt intermittently**
  (15 of 128 names Saturday: 9 banks/insurers where FCF is not meaningful, plus VST, PKG,
  PENN, EPD, MCD, SPG). `get_fundamentals` falls back to SEC XBRL (`_xbrl_cash_debt_fcf`):
  latest cash and long-term debt instant from 10-Q/10-K; FCF = last fiscal year operating
  cash flow minus capex, labeled "SEC XBRL FY ending …". EV multiples and Current Ratio
  are not filled. Banks stay N/A by design. The six non-banks were refetched.
- ✅ **Foreign filers (AEM, VALE, RIO) showed "No quarterly EPS data found"** — they file
  20-F/40-F + 6-K and have no 10-Q, so SEC XBRL has no quarterly series. `get_sec_earnings`
  now says so and points to `get_sec_earnings_release` (novamcp). Fixed in `mcp/app.py`.
- ✅ **Dollar index "4-week/13-week change" were 4/13 trading days** — `DTWEXBGS` is a daily
  series and the code used `vals[-5]`/`vals[-14]`. Now real 28/91 calendar days with the base
  date printed; fed `get_forex_rates` and the backdrop YAML (`dollar_index.stance`,
  `dxy_4week_change_pct`). Fixed in `mcp/app4.py`.
- ✅ **FRED index-counting bugs (class fix)** — `_pct_change` in `mcp/app2.py` and `mcp/app4.py`
  counted observations, wrong for any series with a gap. FRED has NO Oct 2025 CPI value
  (shutdown), so "12 back" from Sep 2026 was a 13-month change (CPI YoY overstated ~0.2-0.3
  pts; core CPI 2.79% -> 2.57%, headline now 3.72%). `_pct_change` now finds its base by date
  (monthly = same month, quarterly = 3×periods months, weekly = 7×periods days ±3) and returns
  None if that base month is absent (so the Oct 2026 CPI YoY, due mid-November, will print
  nothing because Oct 2025 does not exist). Also fixed: CPI/PCE YoY trend lists
  (`_yoy_pairs`), the Fed balance-sheet "52-week change" (asked for 13 rows, fetched 12, never
  printed), Atlas WTI/Brent 4-week change (28 calendar days, both cut at the common latest
  date), and the BDI FRED fallback 4-week change. Expect CPI YoY and oil 4w numbers in the
  next Atlas run to differ from last week's.
- ℹ️ Core CPI (2.57%) still below core PCE (3.12%): likely the known shutdown distortion in
  the Oct/Nov 2025 CPI (October rents carried forward, depressing shelter) rather than a bug;
  it should fade as those months leave the 12-month window. Atlas should treat it as a caveat.
- ✅ **Yahoo short interest failed plausibility for 10 of 128 tickers every week** (NEE BAC C WFC
  USB CFG ALL BA SPG DLR: garbage like "697 shares short" or a -100% month-over-month).
  `get_short_interest` now falls back to FINRA's own published file
  (`cdn.finra.org/equity/otcmarket/biweekly/shrtYYYYMMDD.csv`, pipe-delimited, quoted fields;
  semi-monthly settlement dates, newest available tried first, cached 12h) and labels the output
  "FINRA … settlement <date>". Prior comparison is the previous settlement (~2 weeks), not a
  month. If FINRA also fails the old "UNAVAILABLE" message remains. Live check Nov 9: BAC 1.29%
  of float (settlement 2026-10-15), DLR 2.17%, NEE 2.98%. Fixed in `mcp/app.py` (`_finra_short`).
- ✅ **AEM legal text came from a FY2012 20-F** — AEM files 40-Fs; its only 20-F is from 2013.
  `get_legal_proceedings` now refuses a 20-F that is not the filer's newest annual report (or is
  >800 days old) with a "No 10-K/20-F legal-proceedings text …" message, so `nova_legal.py`
  falls back to its other sources. 40-F AIF exhibits are not parsed (Nova web research covers
  them). Nova's `get_legal_proceedings_deep` returns "could not be extracted" for AEM (honest).
- ✅ **Yahoo EPS history for RIO had only 2003-2008 quarters** — `get_earnings` now omits the
  table with a one-line explanation when the newest quarter is >400 days old.
- ✅ **jansky_review.py stale-language matcher tuned from real contexts** (`diag_stale.py`
  shows the text around each hit, every occurrence): suppressed "historical, not current"
  (MTB, COP), analyst-target talk "street targets are stale vs. price" (CHRW), "stale
  employment … matters" (LNG), XBRL-stale-but-recovered-from-R-pages notes (NEE, SO, AEP, PLD,
  DLR), EPD's "partly stale" technical note, and "predating/predated". Remaining legitimate
  hits after Saturday's pack: RIO (fixed at source above) and AEM (fixed above).
- ✅ **Nova legal records** re-run with `--force` for RTX, TSLA, FCX, ABBV, IP, JPM, XOM and
  Jupiter summaries refreshed with `repair_summaries.py --refetch`.
- ℹ️ Barrick Q3 6-K not yet filed as of Nov 9 (latest is Aug 17). Recheck.
- ℹ️ Jupiter-prompt items for the offline calibration work: tell Jupiter that missing FCF
  for banks/insurers means "not applicable", not a data gap.

### Resolved Issues (November 7, 2026)

- ✅ **NVO's Q3 6-K rejected as "no results headline"** (Novo filed Nov 4;
  Nova kept the Aug 4 record) — the results words sat just past the 600-char
  headline window (see 6-K details above). Fixed in `mcp/app3.py`; NVO now returns
  FILING_DATE 2026-11-04 and Nova synthesized it. The first explanation (the
  cover strip cutting too deep) was wrong: the strip was correct. `diag_strip6k.py`
  showed the real offset.
- ✅ **Other foreign filers reviewed** — AEM (Nov 2) and VALE (Oct 30) current;
  RIO (H1, Jul 29) and Barrick (Q2, Aug 11) correct for their cadence (Barrick's Q3
  is due around Nov 10-12); BHP files no results 6-K (the Aug 19 6-K is the Annual
  Report) so it stays on web search, whose record (FY26, call date 2026-08-18)
  is current. "No data" for BHP between its Feb and Aug reports is expected.
- ✅ **Legal-proceedings extraction wrong or empty for ~10% of the watchlist** (DLR,
  JBHT, EOG, GE, DE, GXO, TXRH, CB, CI, PNW, LSTR flagged by Jupiter) — see the Nov 7
  additions under `get_legal_proceedings` above. COP, WELL and CBRE were already right.
  Next week's Jupiter run gets the better text; this week's summaries were written from
  the old extractions.
- ℹ️ `hermes update` to v0.23.0 and the `platform 'cli'` warning: harmless.
  `diag_strip6k.py` hit a pre-3.12 f-string error on the Jetson; f-string
  expressions must not contain backslashes or the enclosing quote character.

- ✅ **Atlas yaml flags added** (`build_macro_backdrop`, `mcp/app2.py`): C&I lending standards
  (`DRTSCILM`, key metrics `ci_lending_standards_net_tightening_pct` and `_date`; flag wording
  scales with magnitude: marginal <=5, moderate 5-20, significant >20), core CPI below core
  PCE (`core_pce_minus_core_cpi_pts`, flag when the gap is >0.25 pts; likely cause named as
  shutdown-era CPI distortion while the CPI date is before 2026-12-01, stated as "likely"),
  and Brent/WTI divergence >8 pts with the spread at window start and end
  (`brent_wti_spread_start_of_window_usd`; Brent -14.7% vs WTI +3.5% was a spread move from
  $29.20 on 2026-10-06 to $7.39 on 2026-11-03, not bad data). The 4-week oil change is cut at the
  common latest date (`oil_4w_change_window_end`). `none_identified` only prints if no flag fires.
  `diag_oil.py` prints the raw WTI/Brent series side by side. (live)
- ℹ️ **ETF flow window grows by itself.** `etf_share_snapshots.json` holds source-tagged
  snapshots (10/26, 10/31, 11/03, 11/07), so the 28-day base is the oldest snapshot until history
  reaches four weeks; no code change needed. A daily cron would hit the `hist[-26:]` cap.
- ✅ **`nova_legal.py` mojibake** — `call_tool` used `r.text`; requests falls back to
  ISO-8859-1 for `text/event-stream` with no charset, so UTF-8 dashes and box characters
  were stored as "â..." in `sec_deep_result`, `doj_raw` etc. and also reached Nova's
  synthesis input. It now decodes `r.content` as UTF-8 (same as `weekly_research.py`).
  `check_mcp_tool.py` and `test_mercurymcp.py` still use `r.text` but only print. (live)
- ✅ **Nova legal text cut at 7,000 chars (GILD)** — see "Input limits" under `nova_legal.py`.
  The cut-off only existed from Nov 7 (commit `a4cdf25`), so only records written Nov 7-9
  were affected: ABBV FCX GE GXO PNW RTX TSLA GILD, all re-run. (Older records came from
  novamcp's own extraction and were not cut this way.) `diag_legal_offsets.py TICKER` shows where
  key terms fall in the stored 10-K text. `scan_nova_legal.py` over-flags (it listed 53 "CUT"
  tickers because it ignores record dates); use the dates above, not the scan's CUT tag.
- ✅ **Nova legal news returned only homepages/Wikipedia** — on this SearXNG, the general
  category returned bing navigational results (gilead.com, Wikipedia, a Handmaid's Tale wiki) for
  every legal query and ignored the query words, so GILD's Oct 22 $45M Texas settlement never
  appeared. The news category (bing news) returned the stories. `search_legal_news`
  (`mcp/app3.py`) now runs three short news-category queries (1-year window, legal suffix
  stripped from the name), keeps only hits naming the company (first word of the core name),
  and falls back to the old general queries when fewer than 4 results remain. `_ddg_search` has
  optional `categories`/`time_range` (SearXNG only). On this instance brave.news, google news,
  reuters and startpage news were failing (rate limit/CAPTCHA/HTTP) and mojeek was blocked, so
  bing news is the one dependable engine; the braveapi engine answers only sometimes.
  `diag_searx.py` and `diag_news_queries.py` probe this. ~100 records dated Sept/Oct keep their
  old junk-prone news until next refresh (Jay will re-run others next week). (live, GILD)
- ✅ **GILD legal record refreshed:** Texas qui tam (Health Choice Advocates, Medicaid) settled
  for $45M on Oct 22, 2026 with no admission (Bloomberg Law, JD Supra, Fierce Pharma). The 10-K
  predates it; the record now says settled and still lists the TDF mass tort (~23,000
  plaintiffs, March 2027 bellwether), the Phase I antitrust appeal and the Aetna trial
  (March 2027). Risk Moderate (was High under the cut-off-free older text); Nova's own judgment.
  Note: its text says the settlement came "ahead of its August 2026 trial", which is inference.
- ℹ️ **CourtListener returned ~60 chars for FCX, GE and RTX on the second run** (first run:
  5,000-6,000), dropping research_confidence to Medium for FCX and GE. Likely rate limiting;
  not investigated.
- ℹ️ **Open items:** short-interest FINRA fallback live (BAC 1.29%, DLR 2.17%, NEE 2.98%);
  Barrick Q3 6-K due; Jupiter-prompt list (Jansky items 12/13, banks' FCF "not applicable");
  Jansky dollar -0.10% vs live +0.23% unreconciled; SOUL.md sector count (15 passes vs 16
  sectors) to confirm. The re-runs of other tickers are planned for next week.

### Resolved Issues (November 3, 2026 — Jansky's 10/31 review)

- ✅ **Short-interest garbage slipped through** (USB/CFG/ALL/DLR/BA showed
  -99% to -100% month-over-month; ALL was consumed unflagged) — the level
  passed the float check, so the *prior-month* field was the bad one.
  `get_short_interest` now quarantines the whole record on a MoM change of
  -90% or worse / +900% or more, or an implausible prior-month figure. (live)
- ✅ **"Nova has records but Jupiter says none" on WYNN/PENN/LMT/HON/MTB/CSCO**
  — not structural: `nova_legal.py` must run after Jupiter (it needs the
  flags), so first-time legal records land after the summaries. It now ends
  by printing `python3 repair_summaries.py <tickers>` to regenerate those
  summaries with the new data.
- ✅ **Nova earnings summary dropped at 91+ days after Nova last touched it**
  — `weekly_research.py` gated the earnings block on `research_date` (90d)
  while the code below it already aged the record by call date (warn 120d,
  drop 365d). A release still being the latest quarter vanished between day
  91 and 120, worse since the "unchanged" skip stopped re-touching records.
  The gate now uses call date only. (mock-tested)
- ✅ **UNH/HUM/TJX/CZR/AMT earnings records were stale (web-search, April-July)**
  — re-run with named tickers; UNH (10/13), CZR/AMT (10/27) and TJX (8/19)
  now come from SEC 8-Ks. VALE correctly stayed "unchanged". (live)
- ✅ **Mercury ETF pitch contradicted its own summary** (IAU "macro driver has
  flipped" vs the summary's decoupling finding) — the pitch prompt now has a
  CONSISTENCY rule: agree with the summary, label a driver as level vs change,
  never cite an unverified flow input. (prompt-only; check next Mercury run)
- ✅ **ETF flow proxy replaced by issuer share counts** — see
  `get_etf_flows` above. (live baselines 11/03)

- ✅ **SEC `companyfacts` lag (NEE/SO/DUK/AEP/SRE/PNW/C/REYN)** — `companyconcept`
  is the same dataset, so the fix reads the filings' own income-statement R
  pages. See `get_sec_earnings` above. (live)
- ✅ **DUK Item 3 not extracted** — an exhibit (subsidiary list, 7,718 chars) was
  preferred over the 10-K; exhibit regex fixed in `app.py` and `app3.py`. (live)
- ✅ **FSLR legal text cut mid-matter / wrong section** — three successive wrong
  anchors (risk-factor pointer, Item 3's closing pointer, an MD&A pointer);
  fixed by taking the real Item 3 first. Truncation marker added. (live)
- ✅ **CBRE and XOM legal not extracted** — short Item 3 ending at Item 4 (CBRE);
  Item 3 stub pointing to Note 7, and the ticker resolving to a holding company
  with no 10-K (XOM). (live)
- ✅ **AEP's +35.1% institutional change** — two holders at +138%/+113% pulled the
  mean; the signal uses the median and warns. (live)
- ✅ **DPZ 52-week-low reference** — `52W Low` is now in the technicals feed; the
  quoted low is Yahoo's $282.00. (live; Jupiter's wording not yet compared)
- ✅ **Weekly cap treating reductions like buys** — separate caps and verdict
  rules; see "Weekly pitch cap and verdict rules". (sandbox replay; not yet run
  live)

Not code bugs / still open from that review: the TRIM/REDUCE verdict-taxonomy
question (a "WATCH-TRIM" qualifier is the cheap option; Jay is fine with sells
inside WATCH for now), Atlas not linking its oil shock to its PPI warning, and a
4-week DXY history. Jay is working offline on an accumulate-ranking methodology
and does not want Jupiter's prompt changed yet (the "be stingy with accumulate"
prompt is why the list is ~99% WATCH, which he likes as a baseline).

### Resolved Issues (September 2026)

- ✅ **Dashboard verdict badge mismatched Jupiter's actual stated
  verdict** — `verdictClass()`/`verdictLabel()` did a naive whole-text
  `.includes('ACCUMULATE')` check that false-positived whenever the
  prose discussed and rejected that verdict (e.g. "...ACCUMULATE is
  wrong here" while the real verdict was WATCH). Fixed by parsing the
  actual "Overall Verdict" line via regex instead of scanning the whole
  document for a bare keyword.
- ✅ **Jupiter self-correction/rewrite spiral corrupting live reports**
  — a real MGM ticker report showed Jupiter deciding mid-generation its
  own draft had errors and rewriting the whole thing, in the process
  drifting real numbers (PEG 0.51→2.49, 2023 EPS $3.19→$3.52),
  fabricating an institutional-ownership data point that didn't exist
  in the source, and splicing a stray Vietnamese word into English
  prose. Root-caused through several incorrect theories (see Agent
  Profiles & Models → Reasoning effort for the full history) — final
  state: `--reasoning high` on prose calls, an explicit single-pass/
  no-self-correction instruction added to Jupiter's synthesis prompt,
  and (separately) a salvage-based recovery layer for the JSON calls
  where the behavior turned out to be more damaging.
- ✅ **`sector_ranking.py`'s JSON calls (ranking + trade pitches)
  frequently failing or corrupting data** — multi-stage fix: removed
  `--reasoning high` from these two calls specifically (confirmed via
  debug capture to cause truncation, unlike the prose calls it helped);
  added explicit anti-hedging prompt instructions; built
  `_salvage_ticker_entries()`, a bracket-depth-aware per-entry JSON
  recovery function that salvages intact ticker entries from an
  otherwise-broken response instead of losing the whole sector; added a
  completeness check to `_validate_ranking()` so a salvaged-but-
  incomplete result triggers a retry rather than silently passing; fixed
  `save_debug()` to overwrite per run instead of accumulating every
  failure since June. Validated clean on the four previously-worst
  sectors (Packaging, Logistics, Mining, Healthcare) — treat as
  "defenses working," not "root cause eliminated."
- ✅ **Jansky's trade-decisions JSON call losing real decisions** — this
  call had no retry logic at all (unlike `sector_ranking.py`'s, even
  before that file's own Sept 2026 hardening); a real run lost 22 of 24
  trade decisions to a parse failure with zero recovery attempt. Ported
  the same `_salvage_ticker_entries()` function and added a retry with a
  stricter re-prompt. A follow-up run then revealed a second, distinct
  failure mode — a syntactically valid but incomplete response (2 of 24
  tickers, only the ones already flagged as problems) that the original
  fix didn't catch since it only triggered on parse failure, not
  incompleteness. Fixed by requiring the full expected count for
  success, retrying on a short result too, and merging (not replacing)
  results across the original and retry attempts.
- ✅ **8 weeks of trade pitches with zero `REDUCE_POSITION`
  recommendations** — root-caused to two concrete prompt issues in both
  `sector_ranking.py` (Jupiter) and `weekly_mercury.py` (Mercury): the
  JSON schema shown to the model only ever included a buy-shaped worked
  example, never a reduce one, and Jupiter's rules additionally
  hardcoded buy-framed language ('"I recommend we buy $X..."') with no
  reduce equivalent. Fixed in both files: added a genuine
  `REDUCE_POSITION` example to each schema, made the phrasing guidance
  action-neutral, added a required instruction to actively review held
  positions for weakness before pitching, and connected cash-floor
  pressure explicitly to the need for reduce candidates. Not yet
  validated against a live pipeline run.
- ✅ **`nova_earnings_call.py` retrying ~66 unfindable tickers every
  week** — added `last_search_attempted`/`last_search_result` tracking
  on every `no_data` outcome and a separate 30-day cooldown
  (`NO_DATA_RETRY_DAYS`) before re-attempting a ticker with no findable
  source, independent of the normal 85-day `call_date` staleness window.
- ✅ **Jansky flagging earnings as urgently stale even when Nova had
  already checked that week** — added a shared
  `_earnings_recently_attempted()` helper, applied at all four places
  Jansky evaluates earnings staleness, that suppresses the flag when a
  genuine recent search attempt exists — regardless of whether it found
  anything new.
- ✅ **Sector-ranking verdict/summary desync (mandatory quota bug)** —
  `sector_ranking.py`'s ranking prompt forced a mechanical
  1-2 ACCUMULATE / N-3 WATCH / 1-2 AVOID split on every sector regardless
  of what each ticker's own Jupiter summary actually concluded (48%
  mismatch rate per Jansky's executive briefing, 28 dangerous-direction
  cases). Fixed by extracting each ticker's stated verdict from its own
  summary as ground truth, instructing the model the verdict is already
  decided, and hard-overriding the LLM's output verdict with the stated
  one as a final safety net. See `sector_ranking.py` → Verdict
  ground-truth override above for the full writeup.
- ✅ **Mercury backdrop yaml disagreeing with Mercury's own prose summary
  for WTI, natgas, corn, and BDI** — `build_mercury_backdrop()` was
  independently re-fetching each of these from different sources/units
  than the tools used for the prose summary. Fixed by having the backdrop
  builder parse the same already-fetched tool output instead of
  re-fetching independently. Also fixed, discovered in the process: a
  missing `import re` that crashed the call outright, a mislabeled corn
  unit ($/mt label on a $/bu value), and a BDI extraction bug that picked
  a historical reference value over the real current one. See
  `mcp/app4.py` above for the full writeup.
- ✅ **Jansky rejecting 100% of pitched trades (34/34) with identical
  boilerplate rationale** — traced to `jansky_review.py`'s trade-review
  Pass 21 second (JSON decisions) call falsely assuming conversational
  continuity with the first (narrative review) call, when `_call_jansky()`
  is actually a fresh stateless subprocess call every time. Fixed by
  embedding the actual review text into the second prompt. See
  `jansky_review.py` → Stateless second-call context bug above.
- ✅ **Stale ticker data lingering after a watchlist swap (HUBG → ODFL)**
  — `nova_supplemental.json` doesn't self-prune when a ticker leaves
  `watchlist.json`, unlike the research/rankings files, which keeps
  tripping staleness checks on a name that's no longer researched. New
  `prune_stale_tickers.py` utility added as a repeatable fix for this
  going forward — see Script Reference above.

### Resolved Issues (September 22, 2026 — Jansky's 10-item action list)

Jay had Jansky produce a numbered "PIPELINE RECOMMENDATIONS" action list
in its weekly executive briefing; working through all 10 items surfaced
six more real bugs, two prompt-design gaps, and confirmed one item
(`nova_legal_refresh.py`) doesn't exist — Jansky hallucinated the
filename (the real script is `nova_legal.py`).

- ✅ **Jansky recommending earnings reruns on tickers already in Nova's
  30-day no-data cooldown** — `_earnings_recently_attempted()` used a
  flat 7-day window regardless of outcome, shorter than
  `nova_earnings_call.py`'s real 30-day `NO_DATA_RETRY_DAYS` cooldown.
  Fixed to check `last_search_result == "no_new_data_found"` and apply
  the matching 30-day window in that case. See `jansky_review.py` above.
- ✅ **`_check_stale_language()` self-confirming false positive** — the
  direct root cause of the item above: five of ten `STALE_LANGUAGE`
  phrases were also in the list meant to *confirm* a genuine flag, so
  Jupiter correctly explaining old data was excluded/handled
  self-flagged as if it were live staleness. Confirmed false positives
  in five sectors. Fixed by moving those five words to a new
  suppression list. See `jansky_review.py` above.
- ✅ **`NOVA_FLAG_DATA:` casing bug (JBHT)** — case-sensitive regex
  silently dropped the flag on a casing variant, breaking Section 9
  parsing for that ticker. Added `re.IGNORECASE`.
- ✅ **Hermes CLI runtime/memory-system narration leaking into Jupiter
  reports** (PKG, CCK, REYN, AEP, XEL) — confirmed via real leaked text;
  new `_strip_harness_noise()` anchors on the report's structural start
  rather than exact wording. See `weekly_research.py` above.
- ✅ **Stop-loss thesis framed on a daily-close convention for a
  weekly-monitored portfolio (INTC)** — added explicit
  weekly-close-only framing instruction to Section 13's prompt. This is
  a written thesis in the report, not an executed order.
- ✅ **SEC annual-revenue feed returning 2012-2017 data (BALL, DUK)** —
  `get_annual()`'s sequential tag-fallback chain landed on a
  pre-ASC-606 tag with no recency check. Fixed by merging all revenue
  tags plus a genuine full-year duration guard. See `mcp/app.py` above.
- ✅ **"Fiscal-vs-calendar quarter re-sequencing" (IBM)** — actually a
  structurally missing Q4 in every ticker's quarterly table (10-Qs never
  cover Q4). Fixed by deriving Q4 as annual minus Q1-Q3, tagged as
  derived. See `mcp/app.py` above.
- ✅ **RBOB Gasoline / Heating Oil EIA 404s** — extra invalid path
  segments in the route URL; every other route in the function used a
  clean pattern. See `mcp/app4.py` above.
- ✅ **Gold/Copper ratio returning 0.00** — copper price is USD/metric
  ton, code assumed USD/lb; fixed the unit conversion. See `mcp/app4.py`
  above.
- ⚠️ **Beat/miss EPS table missing across whole sectors (Semis,
  Healthcare)** — added a `get_earnings_dates()` fallback for
  yfinance's increasingly-empty `earnings_history`. **Not yet confirmed
  live** — verify against a previously-missing ticker.
- ℹ️ **Analyst-count "mismatch" in 5+ tickers** — not a bug; Yahoo's
  price-target panel and rating panel are separate analyst counts that
  don't have to agree. Added an explanatory note instead of two
  unreconciled numbers.
- ℹ️ **JPM legal-record "injection failure"** — inspected the actual
  JPM record Jay provided (current as of 2026-09-21) against
  `_build_nova_preamble()`'s logic; the injection code looks correct for
  a record shaped like this. Likely just a stale/missing record at the
  time that week's report ran, since refreshed — **not independently
  confirmed as a code bug**; revisit if it recurs on a fresh run.
- ℹ️ **V's earnings call "Q1 mislabeled Q2"** — likely not a bug. Visa's
  fiscal year ends September 30, so a call covering Jan-Mar legitimately
  *is* fiscal Q2 on Visa's own calendar. Not independently reconfirmed
  against Visa's actual source release.

---

### Resolved Issues (August 2026)

- ✅ **Encoding/mojibake bug** — `weekly_macro.py`, `weekly_mercury.py`,
  `weekly_research.py` all switched from `r.text` to
  `r.content.decode('utf-8', ...)` for MCP tool responses. Root cause:
  `requests` defaults to Latin-1 decoding for a `text/event-stream`
  response with no explicit `charset=`, corrupting UTF-8 special
  characters (box-drawing lines, em-dashes, etc.) into mojibake.
- ✅ **`novamcp` silently bypassing SearXNG** — missing
  `SEARCH_PROVIDER`/`SEARXNG_URL` systemd env vars caused
  `nova_earnings_call.py`/`nova_legal.py` search to call DuckDuckGo
  directly. Fixed via systemd drop-in override.
- ✅ **Nova earnings staleness check using the wrong field** —
  `earnings_is_current()` compared against `research_date` (when Nova
  last touched a record) instead of `call_date` (the actual earnings
  call). Records could go stale by a full quarter or more while
  permanently reading as "current."
- ✅ **Ticker/watchlist count** — grew from 127 to 128 (V/Visa added to
  Banks); all four agent SOUL.md files updated.
- ✅ **`repair_summaries.py` false-positive on "timed out"** — removed
  from `BROKEN_SIGNATURES`; was flagging healthy summaries that
  correctly discussed a different agent's timeout in their own prose.
- ✅ **`nova_earnings_call.py` search/fetch reliability** — company-name
  quoting, quarter-guess off-by-one, `parse_call_date()` year validation
  + abbreviated-month support, search retry with delay, fetch-failure
  diagnostics, Jina Reader fallback for JS-rendered pages, self-admitted-
  failure detection. See full writeup under Script Reference above.
- ✅ **`--skills hermes-cli` removed** from all 10 subprocess call sites
  across 7 scripts — confirmed the skill never actually existed/worked;
  a Hermes version update that started hard-erroring on unrecognized
  skills (rather than silently ignoring them) was what surfaced this.
- ✅ **Mercury CJK/garbled-text corruption** — root-caused to
  `reasoning_effort: medium` competing with output token budget on long
  synthesis calls; fixed via `--reasoning low` on both `mercury -z`
  subprocess calls. **Correction (Sept 2026):** `low` was later found to
  likely be a silent no-op for this model (only `high`/`xhigh` are
  actually supported per OpenRouter) — the improvement here was probably
  coincidental, not caused by this specific flag value. See Agent
  Profiles & Models → Reasoning effort for the full corrected story.
- ✅ **Mercury backdrop BDI/crypto fields showing N/A/Unknown despite
  real data existing elsewhere in the same report** — both traced to
  `build_mercury_backdrop()` using its own separate, weaker data-fetch
  paths instead of reusing the already-working `get_baltic_dry()` /
  `get_crypto_prices()` logic. Fixed to match.
- ✅ **`get_crypto_news` hardcoded engine list excluding `braveapi`** —
  removed the `engines=` restriction.
- ✅ **Atlas had no way to see Fed speeches/statements/events** — added
  `get_fed_communications()` tool + Section 1 prompt instruction;
  confirmed working (correctly surfaced a Jackson Hole speech in
  testing, and correctly reports "no signal" rather than fabricating
  content when search returns nothing).
- ✅ **`get_energy_prices()` impossible crude inventory figure** — the
  EIA query had no facet filters, so "weekly change" was silently
  diffing two unrelated series (confirmed via live API test: "Ending
  Stocks Excluding SPR" vs. "Stocks in Transit from Alaska"). Fixed by
  adding `duoarea`/`product`/`process` facets to pin the query to
  exactly `WCESTUS1`.
- ✅ **Three more hardcoded `engines=google,bing,duckduckgo` restrictions
  found and removed** — `get_wasde_summary()`, `get_crop_progress()`,
  `get_noaa_drought()`, all excluding `braveapi` the same way
  `get_crypto_news()` did. Same fix pattern applied.
- ✅ **Agricultural/livestock pricing switched from stale monthly FRED
  series to daily yfinance futures** — the "7/1 date on an 8/29 report"
  staleness complaint was largely inherent to the FRED World Bank/BLS
  source's real publication lag, not a fetch bug. Now uses CBOT/ICE/CME
  futures (corn, soybeans, wheat, cotton, sugar, coffee, cocoa, OJ,
  live cattle, lean hogs, feeder cattle) as primary, FRED as fallback.
  All values confirmed live against the Jetson, matching Mercury's own
  independently-sourced narrative figures closely. `get_livestock_prices()`
  also gained real CME futures data it was previously missing entirely
  despite its docstring claiming to track it.
- ✅ **`get_etf_data()` never actually tracking FBTC/IBIT** — a trailing
  comment claimed they were "consolidated here," but they were never
  added to the actual ticker list. Fixed, plus synced the same fix
  across `obsidian_config.json` and two hardcoded fallback copies in
  `weekly_mercury.py` that separately gate what Mercury is allowed to
  pitch trades on. Confirmed live: both tickers now return real price/
  AUM/returns data.

### Resolved Issues (June 22, 2026)

- ✅ **TRADES tab blank** — inline `style="display:none;"` on panel div
  overrides CSS `.ticker-panel.active { display: block }`. Fixed by removing
  inline style from all new fragment panel divs.
- ✅ **Jansky trade decisions all PENDING** — Jansky's APPROVE/REJECT output
  format varies between runs. Fixed by splitting Pass 21 into two calls:
  narrative review + dedicated JSON-only decisions call.
- ✅ **Nova earnings — wrong article selected** — CFO appointments, product
  launches, and wrong-company articles were passing relevance checks. Fixed by:
  (1) Nova URL-picking step before any fetching, (2) date sanitization rejecting
  future/implausible dates.
- ✅ **MU date parsing bug** — URL path `/2026/02/24/` parsed as year 3244.
  Fixed by `_sanitize_sort_date()` capping dates to today and rejecting pre-2020.
  (Note: a related-shape bug recurred Aug 2026 with an article-ID digit
  sequence parsed as year 3338 — see `parse_call_date()` fix above; the
  sanitizer caught the sort-order impact both times, but the underlying
  parse function itself needed the Aug 2026 fix to stop producing garbage
  in the first place.)
- ✅ **AMCR CFO appointment selected over earnings** — CFO press release ranked
  higher due to future date (2026-06-30). Fixed by date sanitization + Nova
  URL-picking.
- ✅ **Atlas Outlook tab — completion note instead of briefing** — Atlas MEMORY.md
  described her as producing two deliverables, causing her to write a status
  note to stdout. Fixed by removing SOUL.md prepend from `generate_summary()`
  and cleaning up the MEMORY.md entry.
- ✅ **SearXNG not auto-starting on reboot** — fixed with
  `docker update --restart unless-stopped searxng`
- ✅ **Hardcoded ticker/sector counts** — all `120`, `128`, `15 sectors`,
  `16 sectors` references replaced with dynamic computation from `watchlist.json`
  throughout the pipeline.
- ✅ **GOOGL position invisible to Jupiter** — fixed via `HOLDINGS_ALIASES`
  in `weekly_research.py`; Jupiter sees combined GOOG + GOOGL Alphabet exposure.
- ✅ **repair_summaries.py** — added `--refetch` flag for full data re-fetch
  when MCP connection dropped mid-run; added bad-data auto-detection
  (stock_info < 250 chars = stub response).

### Resolved Issues (June 17, 2026)

- ✅ **SECTORS + DELTA tabs missing** — fixed via fragment architecture;
  `sector_ranking.py` now writes `sectors_delta_fragment.html`
- ✅ **Dividend yield double-multiplication** — LRCX 28%→0.28%, BYD 87%→0.88%,
  GE 56%→None; fixed in `mcp/app.py`
- ✅ **DXY (DTWEXBGS) 400 error** — FRED_API_KEY added to `mcp/.env`
- ✅ **BoE/RBA/SNB FRED series retired** — replaced with IR3TIB01 series
- ✅ **Orange Juice FRED series retired** — replaced with APU0000713111
- ✅ **Rubber FRED series retired** — replaced with PRUBBUSDM
- ✅ **BDI numeric extraction** — regex now extracts value from SearXNG
  snippets; no more "missing data" errors when SearXNG returns results
- ✅ **MCP servers consolidated** — all four moved to `stock_dashboard/mcp/`
- ✅ **pipeline_health.py Nova staleness** — now uses `research_date` not
  `call_date`; threshold 90d; section 13 regex fixed (`13.` not `## 13.`)
  (Note: this predates and is superseded by the Aug 2026 fix to
  `nova_earnings_call.py`'s OWN staleness check, which uses the opposite
  field mapping for a different reason — see Nova Supplemental JSON
  Structure section above. The two checks measure different things:
  pipeline_health.py asks "how old is the underlying earnings call,"
  nova_earnings_call.py's internal check needed to ask the same thing
  but was accidentally asking "how recently did Nova touch this record"
  instead, which is now fixed to match.)
- ✅ **Nova earnings stale records** — MU, TEAM, AMCR all refreshed
  June 17, 2026

---

### Reporting Structure

```
Jay (Founder & Portfolio Manager)
└── Jansky (Head of AI Operations)
    ├── Jupiter  — Equity Research (128 stocks, 16 sectors)
    │              Pitches equity trades to Jansky weekly
    ├── Mercury  — Currencies, Cryptocurrencies & Commodities + ETFs (15)
    │              Pitches ETF trades to Jansky weekly
    ├── Nova     — Legal & Earnings Intelligence (earnings coverage
    │              partial as of Aug 2026 — treated as nice-to-have,
    │              not required, by both Jupiter and Jansky)
    └── Atlas    — Macroeconomic Advisor (now includes Fed Communications
                   search as of Aug 2026)
```

---

*Have a great week Jay. The signal is always there.*
*— Jansky*
