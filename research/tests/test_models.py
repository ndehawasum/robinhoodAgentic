import math
import statistics

import numpy as np
import pandas as pd
import pytest

from fr import models


def test_rank_scale_range_and_fill():
    df = pd.DataFrame({"date": ["d1"] * 5 + ["d2"] * 3, "x": [5, 1, 3, np.nan, 2, 10, 20, 30]})
    r = models.rank_scale(df, ["x"])["x"]
    assert r.iloc[1] == -0.5 and r.iloc[0] == 0.5 and r.iloc[3] == 0.0      # NaN -> middle
    assert list(r.iloc[5:]) == [-0.5, 0.0, 0.5]
    assert np.isnan(models.rank_scale(df, ["x"], fill=None)["x"].iloc[3])


def test_daily_ic_is_spearman_per_date():
    rng = np.random.default_rng(0)
    d = pd.DataFrame({"date": np.repeat(["a", "b"], 50), "s": rng.normal(size=100)})
    d["y"] = np.where(d["date"] == "a", d["s"] ** 3, -d["s"])                  # monotone: +1 and -1
    d.loc[3, "y"] = np.nan
    ic = models.daily_ic(d["date"], d["s"], d["y"])
    assert ic["a"] == pytest.approx(1.0) and ic["b"] == pytest.approx(-1.0)
    x = d[d["date"] == "a"].dropna()
    noise = rng.normal(size=len(x))
    direct = pd.Series(x["s"].to_numpy()).rank().corr(pd.Series(noise).rank())
    assert models.daily_ic(x["date"], x["s"], pd.Series(noise, index=x.index))["a"] == pytest.approx(direct)


def test_spread_top_minus_bottom_fifth_after_cost():
    d = pd.DataFrame({"date": "a", "s": np.arange(10), "r": np.arange(10) / 100})
    sp = models.spread(d["date"], d["s"], d["r"])
    assert sp["a"] == pytest.approx((0.085 - 0.005) - 0.004)                  # top 2 vs bottom 2


def test_ridge_matches_direct_solve():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(200, 4))
    y = x @ [1, -2, 0, 0.5] + 3 + rng.normal(size=200)
    b, c = models.ridge(x, y, 5.0)
    xa = np.c_[x, np.ones(200)]
    pen = np.diag([5.0] * 4 + [0.0])
    direct = np.linalg.solve(xa.T @ xa + pen, xa.T @ y)
    assert np.allclose(b, direct[:4]) and c == pytest.approx(direct[4])
    assert np.allclose(models.ridge(x, y, 0.0)[0], np.linalg.lstsq(xa, y, rcond=None)[0][:4])


def test_deflated_sharpe_worked_example():
    # SR 0.3 per window, 68 windows, normal returns, 7 trials with Sharpe variance 0.01
    dsr, sr0 = models.deflated_sharpe(0.3, 68, 0.0, 3.0, 7, 0.01)
    z = statistics.NormalDist()
    e_max = 0.1 * ((1 - 0.5772156649) * z.inv_cdf(1 - 1 / 7) + 0.5772156649 * z.inv_cdf(1 - 1 / (7 * math.e)))
    assert sr0 == pytest.approx(e_max) and 0.1 < sr0 < 0.2
    assert dsr == pytest.approx(z.cdf((0.3 - e_max) * math.sqrt(67) / math.sqrt(1 + 0.5 * 0.09)))
    assert models.deflated_sharpe(0.3, 68, 0.0, 3.0, 50, 0.01)[0] < dsr       # more trials, lower DSR
    assert models.deflated_sharpe(0.0, 68, 0.0, 3.0, 7, 0.01)[0] < 0.5


def test_windows_do_not_overlap():
    d = [f"d{i:03d}" for i in range(35)]
    assert models.windows(d, 0) == ["d000", "d010", "d020", "d030"]
    assert models.windows(d, 3)[1] == "d013"


def make_panel(n_dates=400, n_stocks=40, seed=2):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2023-01-02", periods=n_dates)
    df = pd.DataFrame({"date": np.repeat(dates.strftime("%Y-%m-%d"), n_stocks),
                       "session": np.repeat(np.arange(n_dates), n_stocks)})
    df["month"] = df["date"].str[:7] + "-01"
    df["exit_session"] = df["session"] + models.HORIZON
    for f in models.FEATS:
        df[f] = rng.uniform(-0.5, 0.5, len(df))
    df["target_ret_10d"] = 0.05 * df["rev_5"] + rng.normal(0, 0.05, len(df))
    return df


def test_purge_no_training_target_closes_in_test_month():
    df = make_panel()
    months = sorted(df["month"].unique())[13:16]
    _, fits = models.walk_forward(df, months)
    assert (fits["max_train_exit"] < fits["test_start_session"]).all()
    # and the boundary is tight: the last training date is exactly 11 sessions before the test start
    for _, f in fits.iterrows():
        tr = models.train_dates(df["session"], f["test_start_session"])
        assert df.loc[tr, "session"].max() == f["test_start_session"] - models.HORIZON - 1


def test_walk_forward_finds_a_planted_signal():
    df = make_panel()
    months = sorted(df["month"].unique())[13:16]
    sc, fits = models.walk_forward(df, months)
    assert (fits["sign_rev_5"] == 1).all() and (fits["w_rev_5"].abs() > fits[[f"w_{f}" for f in models.FEATS if f != "rev_5"]].abs().max(axis=1)).all()
    test = df.iloc[sc["row"]]
    ic = {k: models.daily_ic(test["date"], pd.Series(sc[k].to_numpy(), index=test.index), test["target_ret_10d"]).mean()
          for k in ["M1", "M2"]}
    assert ic["M2"] > 0.2                  # the planted signal alone is worth about 0.28
    assert 0.03 < ic["M1"] < ic["M2"]      # equal weights dilute one real feature among 14


def test_random_baseline_reproducible():
    df = make_panel(60, 30)
    d = sorted(df["date"].unique())[:20]
    a, b = models.random_ics(df, d, n=5), models.random_ics(df, d, n=5)
    assert np.array_equal(a, b) and abs(a.mean()) < 0.1
