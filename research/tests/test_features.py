import numpy as np
import pandas as pd
import pytest

from fr import features

N = 300
CAL = pd.Index(pd.bdate_range("2023-01-02", periods=N).strftime("%Y-%m-%d"))


@pytest.fixture(autouse=True)
def _no_open_holdout(monkeypatch):
    monkeypatch.delenv("FR_OPEN_HOLDOUT", raising=False)


def make_panel(n_ent=3, seed=0, n=N):
    rng = np.random.default_rng(seed)
    rows = []
    for e in range(n_ent):
        r = rng.normal(0, 0.02, n)
        close = 50 * np.exp(np.cumsum(r))
        open_ = close * np.exp(rng.normal(0, 0.005, n))
        rows.append(pd.DataFrame({"entity_id": f"E{e}#1", "symbol": f"E{e}", "session": np.arange(n),
                                  "date": CAL[:n], "open": open_, "high": close, "low": close, "close": close,
                                  "volume": rng.integers(1e5, 1e6, n), "div_factor": 1.0,
                                  "ret_1d": np.r_[np.nan, close[1:] / close[:-1] - 1], "ret_valid": True}))
    return pd.concat(rows, ignore_index=True)


def make_spy(n=N, seed=9):
    c = 400 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.01, n)))
    return pd.DataFrame({"session": np.arange(n), "spy_open": c * 0.999, "spy_close": c})


def test_short_windows_match_direct_formulas():
    p = make_panel(1)
    f = features.compute(p, make_spy())
    lr = np.log1p(p["ret_1d"])
    t = 100
    assert f.loc[t, "rev_5"] == pytest.approx(lr[t - 4:t + 1].sum())
    assert f.loc[t, "rev_21"] == pytest.approx(lr[t - 20:t + 1].sum())
    assert f.loc[t, "mom_12_1"] == pytest.approx(np.nan, nan_ok=True)          # needs 252 sessions
    assert f.loc[260, "mom_12_1"] == pytest.approx(lr[260 - 251:260 - 20].sum())
    assert f.loc[t, "max_21"] == pytest.approx(lr[t - 20:t + 1].max())
    assert f.loc[t, "vol_20"] == pytest.approx(lr[t - 19:t + 1].std(ddof=0))


def test_windows_do_not_cross_entities():
    p = make_panel(2)
    f = features.compute(p, make_spy()).set_index(["entity_id", "session"])
    assert np.isnan(f.loc[("E1#1", 3), "rev_5"])        # E1's first rows can't borrow E0's history
    assert np.isfinite(f.loc[("E1#1", 6), "rev_5"])


def test_beta_and_idiosyncratic_vol():
    spy = make_spy()
    lr = np.r_[np.nan, 2 * np.log(spy["spy_close"].to_numpy()[1:] / spy["spy_close"].to_numpy()[:-1])]
    close = 50 * np.exp(np.nancumsum(lr))
    p = make_panel(1).assign(close=close, open=close, ret_1d=np.r_[np.nan, close[1:] / close[:-1] - 1])
    f = features.compute(p, spy)
    assert f.loc[N - 1, "beta_252"] == pytest.approx(2.0, rel=1e-6)
    assert f.loc[N - 1, "ivol_60"] == pytest.approx(0.0, abs=1e-6)


def test_truncation_features_never_use_later_rows():
    p, spy = make_panel(3, seed=4), make_spy()
    full = features.compute(p, spy).set_index(["entity_id", "session"])
    for t in (30, 150, 270):
        cut = features.compute(p[p["session"] <= t], spy).set_index(["entity_id", "session"])
        a = full.xs(t, level="session")
        b = cut.xs(t, level="session")
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)


def test_lookahead_flags_are_not_inputs():
    p, spy = make_panel(2, seed=5), make_spy()
    q = p.assign(ret_valid=False, move_label="spike_reversal")
    pd.testing.assert_frame_equal(features.compute(p, spy), features.compute(q, spy))


def test_missing_session_is_a_gap_not_skipped():
    p = make_panel(1)
    p = p[~p["session"].isin(range(95, 101))]                 # 6 missing sessions
    f = features.compute(p, make_spy()).set_index("session")
    assert np.isnan(f.loc[101, "rev_5"])                        # window 97..101 mostly empty


# ---- target -------------------------------------------------------------------------------------

def tgt(p, cal=CAL):
    return features.targets(p, make_spy(len(cal)), cal).set_index(["entity_id", "session"])


def test_target_open_to_close_with_dividend():
    p = make_panel(1)
    p.loc[105, "div_factor"] = 1.02
    t = tgt(p).loc[("E0#1", 100)]
    expect = p.loc[110, "close"] / p.loc[101, "open"] * 1.02 - 1
    assert t["target_ret_10d"] == pytest.approx(expect) and not t["target_delisted"]


def test_dividend_on_entry_day_is_already_in_the_open():
    p = make_panel(1)
    p.loc[101, "div_factor"] = 1.05
    t = tgt(p).loc[("E0#1", 100)]
    assert t["target_ret_10d"] == pytest.approx(p.loc[110, "close"] / p.loc[101, "open"] - 1)


def test_stock_that_stops_trading_exits_at_last_close():
    p = make_panel(1)
    p = p[p["session"] <= 104]                                  # last bar T+4
    t = tgt(p).loc[("E0#1", 100)]
    assert t["target_delisted"]
    assert t["target_ret_10d"] == pytest.approx(p.loc[104, "close"] / p.loc[101, "open"] - 1)
    assert np.isnan(tgt(p).loc[("E0#1", 104), "target_ret_10d"])   # can't enter after the last bar


def test_gap_or_voided_return_in_window_is_nan():
    p = make_panel(1)
    gap = p[p["session"] != 105]
    assert np.isnan(tgt(gap).loc[("E0#1", 100), "target_ret_10d"])
    bad = p.copy()
    bad.loc[107, "ret_valid"] = False
    assert np.isnan(tgt(bad).loc[("E0#1", 100), "target_ret_10d"])
    assert np.isfinite(tgt(bad).loc[("E0#1", 90), "target_ret_10d"])


def test_window_past_calendar_end_is_nan_not_delisted():
    t = tgt(make_panel(1)).loc[("E0#1", N - 5)]
    assert np.isnan(t["target_ret_10d"]) and not t["target_delisted"]


def test_no_targets_in_locked_2022():
    cal = pd.Index(pd.bdate_range("2022-12-01", periods=60).strftime("%Y-%m-%d"))
    p = make_panel(1, n=60).assign(date=cal)
    t = features.targets(p, make_spy(60), cal).set_index("session")
    first_ok = cal.get_loc(cal[cal >= "2023-01-01"][0])
    assert t.loc[: first_ok - 2, "target_ret_10d"].isna().all()          # entry in 2022 -> no target
    assert t.loc[first_ok + 1: first_ok + 20, "target_ret_10d"].notna().all()
