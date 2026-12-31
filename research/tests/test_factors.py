import numpy as np
import pandas as pd
import pytest

from fr import factors


def factor_returns(t=252, n=400, k=3, seed=0, noise=1.0):
    rng = np.random.default_rng(seed)
    f = rng.normal(0, 1, (t, k)) * np.array([3.0, 1.5, 1.2][:k])
    b = rng.normal(0, 1, (n, k))
    b[:, 0] = 1 + 0.3 * rng.normal(size=n)                       # a market factor everyone loads on
    return f @ b.T * 0.01 + rng.normal(0, noise * 0.01, (t, n))


def test_mp_edge_formula():
    assert factors.mp_edge(1000, 250) == pytest.approx((1 + 2) ** 2)


def test_pure_noise_has_no_factors():
    z = factors.standardise(np.random.default_rng(1).normal(size=(252, 400)))
    lam, _ = factors.eigen(z)
    rng = np.random.default_rng(2)
    null = factors.shuffle_null(z, rng).max()
    k0 = int((lam > null).sum())
    c = factors.count_factors(lam, 400, 252, null, factors.residual_null(z, _, k0, rng).max())
    assert c["n_resid"] == 0 and c["n_shuffle_plain"] == 0


def test_planted_factors_are_found():
    z = factors.standardise(factor_returns())
    lam, vec = factors.eigen(z)
    rng = np.random.default_rng(3)
    null = factors.shuffle_null(z, rng).max()
    c = factors.count_factors(lam, z.shape[1], z.shape[0], null,
                              factors.residual_null(z, vec, int((lam > null).sum()), rng).max())
    assert c["n_resid"] == 3


def test_eigen_matches_correlation_matrix():
    z = factors.standardise(np.random.default_rng(4).normal(size=(50, 80)))
    lam, _ = factors.eigen(z)
    ref = np.sort(np.linalg.eigvalsh(np.corrcoef(z.T)))[::-1][:50]
    assert np.allclose(lam[:49], ref[:49], atol=1e-8)


def test_principal_cosines_ignore_rotation_and_sign():
    rng = np.random.default_rng(5)
    a = np.linalg.qr(rng.normal(size=(100, 3)))[0]
    rot = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    assert np.allclose(factors.principal_cosines(a, -a @ rot), 1)
    b = np.linalg.qr(rng.normal(size=(100, 3)))[0]
    assert factors.principal_cosines(a, b).mean() < 0.5


def test_winsorise_is_same_day_only():
    x = np.array([[1.0, 2, 3, 100], [1, 2, 3, 4]])
    w = factors.winsorise_rows(x, (0.0, 0.75))
    assert w[0, 3] < 100 and w[1].tolist() == [1, 2, 3, 3.25]


def test_rank_corr_by_day():
    d = pd.DataFrame({"date": ["a"] * 4 + ["b"] * 4, "x": [1, 2, 3, 4, 1, 2, 3, 4], "y": [1, 2, 3, 4, 4, 3, 2, 1]})
    c = factors.rank_corr_by_day(d, ["x", "y"])
    assert c.loc["x", "y"] == pytest.approx(0.0) and c.loc["x", "x"] == pytest.approx(1.0)


def test_weak_factor_under_a_dominant_market_counts_with_both_nulls():
    # market takes ~half the variance; a second factor sits between the scaled and unscaled edges
    rng = np.random.default_rng(7)
    t, n = 252, 400
    mkt, f2 = rng.normal(size=(t, 1)), rng.normal(size=(t, 1))
    b2 = rng.normal(size=(1, n))
    x = mkt * 1.0 + f2 @ b2 * 0.12 + rng.normal(size=(t, n))
    z = factors.standardise(x)
    lam, vec = factors.eigen(z)
    raw_edge = factors.mp_edge(n, t)
    rng = np.random.default_rng(8)
    null = factors.shuffle_null(z, rng).max()
    sigma2 = factors.noise_variance(lam, n, null)
    assert sigma2 * raw_edge < lam[1] < raw_edge                 # the case the unscaled null misses
    c = factors.count_factors(lam, n, t, null, factors.residual_null(z, vec, int((lam > null).sum()), rng).max())
    assert c["n_resid"] == 2 and c["n_shuffle_plain"] == 1 and c["n_mp_unscaled"] == 1
