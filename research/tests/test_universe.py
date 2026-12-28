import numpy as np
import pandas as pd

from fr import universe

CAL = pd.Index(pd.bdate_range("2024-01-01", "2024-04-30").strftime("%Y-%m-%d"))


def make_panel(n_symbols=5):
    rows = []
    for k in range(n_symbols):
        for s, d in enumerate(CAL):
            rows.append((f"S{k}#1", f"S{k}", d, s, 10.0 + k, 1000 * (k + 1)))
    p = pd.DataFrame(rows, columns=["entity_id", "symbol", "date", "session", "close", "volume"])
    raw = p[["symbol", "date"]].assign(raw_close=p["close"])
    return p, raw


def run(p, raw, top_n=3, non_common=(), months=("2024-03-01",)):
    old = universe.TOP_N
    universe.TOP_N = top_n
    try:
        return universe.build(p, raw, CAL, set(non_common), set(p["symbol"]), list(months))
    finally:
        universe.TOP_N = old


def test_ranks_by_dollar_volume():
    p, raw = make_panel()
    u = run(p, raw)
    assert u["symbol"].tolist() == ["S4", "S3", "S2"]


def test_no_lookahead_future_data_does_not_change_the_universe():
    p, raw = make_panel()
    base = run(p, raw)
    p2 = p.copy()
    p2.loc[(p2["symbol"] == "S0") & (p2["date"] >= "2024-03-01"), "volume"] = 10**9   # huge, but in the future
    assert run(p2, raw)["symbol"].tolist() == base["symbol"].tolist()


def test_raw_price_filter_and_non_common_exclusion():
    p, raw = make_panel()
    raw.loc[(raw["symbol"] == "S4"), "raw_close"] = 3.0          # sub-$5 on a raw basis
    u = run(p, raw, non_common={"S3"})
    assert u["symbol"].tolist() == ["S2", "S1", "S0"]


def test_entity_must_trade_on_last_session_before_month():
    p, raw = make_panel()
    last = CAL[CAL.searchsorted("2024-03-01") - 1]
    p = p[~((p["symbol"] == "S4") & (p["date"] == last))]          # delisted the day before
    assert "S4" not in run(p, raw)["symbol"].tolist()
