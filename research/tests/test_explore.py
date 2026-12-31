import numpy as np
import pandas as pd
import pytest

from fr import explore, models


def simulate_bars(spread=0.01, days=400, ticks=200, seed=0):
    """Efficient log price random walk; trades print at bid or ask (± half spread)."""
    rng = np.random.default_rng(seed)
    p = np.cumsum(rng.normal(0, 0.02 / np.sqrt(ticks), days * ticks)).reshape(days, ticks)
    trade = p + rng.choice([-1, 1], size=p.shape) * spread / 2
    dates = pd.bdate_range("2023-01-02", periods=days).strftime("%Y-%m-%d")
    return pd.DataFrame({"entity_id": "X#1", "session": np.arange(days), "date": dates,
                         "high": np.exp(trade.max(1)), "low": np.exp(trade.min(1)), "close": np.exp(trade[:, -1])})


def test_abdi_ranaldo_recovers_known_spread():
    for true in (0.005, 0.02):
        est = explore.abdi_ranaldo(simulate_bars(true))
        assert est["spread"].median() == pytest.approx(true, rel=0.35)


def test_abdi_ranaldo_ignores_split_jumps():
    b = simulate_bars(0.01)
    b.loc[200:, ["high", "low", "close"]] /= 4                      # 4:1 split
    est = explore.abdi_ranaldo(b)
    assert est["spread"].max() < 0.05


def test_avg_correlation_planted():
    rng = np.random.default_rng(1)
    t, n, rho = 300, 200, 0.3
    m = rng.normal(size=(t, 1))
    r = pd.DataFrame(0.01 * (np.sqrt(rho) * m + np.sqrt(1 - rho) * rng.normal(size=(t, n))))
    mem = pd.DataFrame(True, index=r.index, columns=r.columns)
    est = explore.avg_correlation(r, mem, 63)
    assert est.iloc[100:].mean() == pytest.approx(rho, abs=0.04)


def test_terciles_use_only_past_values():
    x = pd.Series(np.random.default_rng(2).normal(size=400))
    full = explore.terciles(x, 50)
    for t in (60, 200, 399):
        assert explore.terciles(x.iloc[: t + 1], 50).iloc[t] == full.iloc[t]
    assert full.iloc[:50].isna().all()


def planted_factor_returns(t=400, n=120, k=2, seed=3):
    rng = np.random.default_rng(seed)
    b = rng.normal(size=(n, k))
    f = rng.normal(0, 0.01, size=(t, k))
    e = rng.normal(0, 0.01, size=(t, n))
    cal = pd.Index(pd.bdate_range("2023-01-02", periods=t).strftime("%Y-%m-%d"))
    ents = [f"E{i}" for i in range(n)]
    r = pd.DataFrame(f @ b.T + e, columns=ents)
    months = sorted({d[:7] + "-01" for d in cal})
    u = pd.DataFrame([(m, e_) for m in months for e_ in ents], columns=["month", "entity_id"])
    return r, u, cal, e


def test_residuals_remove_planted_factors():
    r, u, cal, e = planted_factor_returns()
    res = explore.residuals(r, u, cal, k=2)
    ok = res.notna().all(axis=1)
    assert ok.sum() > 100
    got, true = res[ok].to_numpy(), e[ok.to_numpy()]
    assert np.corrcoef(got.ravel(), true.ravel())[0, 1] > 0.95
    assert np.abs(np.corrcoef(got.ravel(), (r[ok].to_numpy() - true).ravel())[0, 1]) < 0.1


def test_residuals_leave_pure_noise_mostly_alone():
    rng = np.random.default_rng(4)
    r, u, cal, _ = planted_factor_returns()
    noise = pd.DataFrame(rng.normal(0, 0.01, r.shape), columns=r.columns)
    res = explore.residuals(noise, u, cal, k=2)
    ok = res.notna().all(axis=1)
    assert np.corrcoef(res[ok].to_numpy().ravel(), noise[ok].to_numpy().ravel())[0, 1] > 0.97


def test_residuals_truncation():
    r, u, cal, _ = planted_factor_returns()
    full = explore.s_score(explore.residuals(r, u, cal, k=2), 5)
    for t in (200, 330):
        cut = r.copy()
        cut.iloc[t + 1:] = np.nan
        part = explore.s_score(explore.residuals(cut, u, cal, k=2), 5)
        pd.testing.assert_series_equal(full.iloc[t], part.iloc[t])


def test_s_score_formula():
    res = pd.DataFrame({"a": np.r_[np.full(60, 0.0), [0.01, 0.02, -0.01, 0.03, 0.01]]})
    res.iloc[:60, 0] = np.random.default_rng(5).normal(0, 0.01, 60)
    s = explore.s_score(res, 5).iloc[-1, 0]
    sd = res.iloc[-60:, 0].std()
    assert s == pytest.approx(-0.06 / (sd * np.sqrt(5)))


def test_straddle_return_arithmetic():
    d = pd.Series(["a"] * 10)
    score = pd.Series(np.arange(10.0))
    ratio = pd.Series(np.r_[np.ones(8), 1.5, 2.0])            # top two moved 1.5x and 2x the implied move
    assert explore.straddle_ret(d, score, ratio, 0.10)["a"] == pytest.approx((0.5 + 1.0) / 2 - 0.10)


def test_spaced_windows_never_overlap():
    days = ["d0", "d1", "d2", "d3", "d4"]
    session = {"d0": 0, "d1": 5, "d2": 11, "d3": 15, "d4": 21}   # holiday shift between d1 and d2
    assert explore.spaced(days, session) == ["d0", "d2", "d4"]


def test_benjamini_hochberg():
    p = {"a": 0.001, "b": 0.02, "c": 0.04, "d": 0.5}
    assert explore.bh(p) == {"a": True, "b": True, "c": False, "d": False}     # 0.04 > 0.05·3/4
    assert explore.p_two(1.96) == pytest.approx(0.05, abs=1e-3) and explore.p_one(3) < 0.0014


def test_welch_and_spearman_t():
    a, b = np.array([1.0, 2, 3, 4]), np.array([0.0, 1, 2, 3])
    assert explore.welch_t(a, b) == pytest.approx(1 / np.sqrt(2 * (5 / 3) / 4))
    assert explore.spearman_t(0.5, 27) == pytest.approx(0.5 * np.sqrt(25 / 0.75))


def test_avg_correlation_truncation():
    rng = np.random.default_rng(6)
    r = pd.DataFrame(rng.normal(0, 0.01, (200, 50)))
    mem = pd.DataFrame(True, index=r.index, columns=r.columns)
    full = explore.avg_correlation(r, mem)
    for t in (40, 150):
        cut = r.copy()
        cut.iloc[t + 1:] = np.nan
        assert explore.avg_correlation(cut, mem).iloc[t] == pytest.approx(full.iloc[t])
