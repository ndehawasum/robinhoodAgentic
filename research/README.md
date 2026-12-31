# Market factor research

A phased project to understand what drives stock moves over about 2 weeks, using statistics first
(cleaning, factor analysis/PCA, prediction models), then chart features, then stock and debit-spread
trading. It replaces tuning the Setup Playbook, which showed no edge.

Every phase ends with written pass/fail checks. We move on when the checks pass, not when the
calendar says so.

| Phase | Goal | Status |
|---|---|---|
| 0. Question | Target, universe, holdout, pass rules, written before results | **Approved 2026-12-28** ([PHASE0_SPEC.md](PHASE0_SPEC.md)) |
| 1. Data | Inventory, cleaning, validation tests, quality report | **Signed off 2026-12-28. Stock data clean; options checked; news blocked by survivorship gap** ([PHASE1_DATA_INVENTORY.md](PHASE1_DATA_INVENTORY.md)) |
| 2. Factors | Features, correlations, factor analysis/PCA, stability over time | **Signed off 2026-12-30. All exit checks pass; Phase 3 drops `ivol_60`** ([reports/phase2_factors.md](reports/phase2_factors.md)) ([PHASE2_PLAN.md](PHASE2_PLAN.md)) |
| 3. Models | Walk-forward prediction of the 10-day move vs baselines | **Signed off 2026-12-31. Run 2026-12-30: no model passes** ([reports/phase3_models.md](reports/phase3_models.md)); signed off 2026-12-31 ([PHASE3_PLAN.md](PHASE3_PLAN.md)). Phase 3b run 2026-12-31: no trading signal; 2 structural findings ([reports/phase3b_explore.md](reports/phase3b_explore.md)); signed off 2026-12-31 ([PHASE3B_PLAN.md](PHASE3B_PLAN.md)). Phase 3c run 2026-12-31: no signal, nothing survives BH ([reports/phase3c_events.md](reports/phase3c_events.md)); signed off 2026-12-31 ([PHASE3C_PLAN.md](PHASE3C_PLAN.md)) |
| 4. Charts | Does adding chart-pattern features improve the Phase 3 model? | Not started |
| 5. Trading | Stock and debit-spread backtest, then paper trading, then the holdout | Not started |

## Rules for every phase

- **The holdout is locked.** No code may load or score dates inside a locked period
  (`fr/holdout.py`, enforced by `tests/test_holdout.py`). It's opened once, at the end of Phase 5.
- **Every test is logged** in `experiments_log.csv`, failures included. The number of tests sets how
  high the bar is (Harvey, Liu & Zhu 2016: t > 3).
- **Fit on the past only.** Scaling, PCA and models are fit on trailing windows and applied forward.
- **Fix errors, keep the tails.** Bad prints and identity breaks get fixed. Big real moves stay.
- **Success means expectancy after costs that beats a random baseline,** not win rate.

## Parked ideas (not in Phases 2-3; revisit later)

- **News / events.** Alpaca news history is survivor-biased (see PHASE1_DATA_INVENTORY.md section 5).
  Earnings releases from SEC EDGAR (8-K item 2.02) were tested in Phase 3c instead; other 8-K items
  and Form 4 insider filings remain untested.
- **US economic calendar:** tested in Phase 3c (FOMC, CPI, jobs; no effect found). PCE and GDP dates
  were not collected.

## Layout

```
research/
  PHASE0_SPEC.md            the question and the pass rules (approve before Phase 2)
  PHASE1_DATA_INVENTORY.md  what data exists and what's wrong with it
  experiments_log.csv       one row per test run, kept forever
  fr/                       research code (fr = factor research)
  tests/                    pytest checks (python -m pytest research/tests -q)
  scheduler/                launchd installer for the daily quote collector (fr/quotes.py)
```

## Daily quote collector

Installed 2026-12-31, first collecting run 2027-01-04 10:15: weekdays at 10:15 and 15:45 New York time, it saves bid/ask for the
universe and its 10–30-day options to `data/quotes/` (Alpaca free feeds: IEX stocks, delayed
indicative options). It reads quotes only. The Mac must be awake at those times; missed runs are
skipped, not run late. Log: `data/quotes/collector.log`. Install or remove with
`./scheduler/install_collector.sh [remove]`.
