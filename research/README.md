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
| 3. Models | Walk-forward prediction of the 10-day move vs baselines | Not started |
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
  To revisit with an unbiased source, most likely SEC EDGAR filings (8-K items, Form 4).
- **US economic calendar** (FOMC, CPI, jobs, PCE, GDP dates). Same value for every stock, so mainly
  useful for each stock's sensitivity to event days, event-window controls, and options pricing in
  Phase 5. Write the hypotheses down before testing; the sample is small (~30 FOMC, ~45 CPI in dev).

## Layout

```
research/
  PHASE0_SPEC.md            the question and the pass rules (approve before Phase 2)
  PHASE1_DATA_INVENTORY.md  what data exists and what's wrong with it
  experiments_log.csv       one row per test run, kept forever
  fr/                       research code (fr = factor research)
  tests/                    pytest checks (python -m pytest research/tests -q)
```
