import pandas as pd
import pytest

from fr import holdout


@pytest.fixture(autouse=True)
def _no_open_holdout(monkeypatch):
    monkeypatch.delenv("FR_OPEN_HOLDOUT", raising=False)


def test_holdout_a_dropped_including_edges():
    df = pd.DataFrame({"date": ["2026-09-30", "2026-10-01", "2026-12-31", "2027-01-04"]})
    assert holdout.drop_locked(df, "date")["date"].tolist() == ["2026-09-30", "2027-01-04"]


def test_holdout_b_dropped_unless_warmup():
    df = pd.DataFrame({"date": ["2021-12-31", "2022-06-01", "2023-01-03"]})
    assert holdout.drop_locked(df, "date")["date"].tolist() == ["2021-12-31", "2023-01-03"]
    assert len(holdout.drop_locked(df, "date", warmup=True)) == 3


def test_warmup_never_opens_holdout_a():
    df = pd.DataFrame({"date": ["2026-11-02"]})
    assert holdout.drop_locked(df, "date", warmup=True).empty


def test_utc_timestamps_use_new_york_date():
    # 2026-10-01 02:00 UTC is still 2026-09-30 in New York, so it's allowed.
    df = pd.DataFrame({"ts": pd.to_datetime(["2026-10-01T02:00:00Z", "2026-10-01T14:00:00Z"])})
    assert len(holdout.drop_locked(df, "ts")) == 1


def test_assert_unlocked_raises_on_evaluation_dates():
    holdout.assert_unlocked(["2023-05-01", "2026-09-30"])
    with pytest.raises(PermissionError):
        holdout.assert_unlocked(["2023-05-01", "2026-10-15"])
    with pytest.raises(PermissionError):
        holdout.assert_unlocked(["2022-03-01"])


def test_open_holdout_env(monkeypatch):
    monkeypatch.setenv("FR_OPEN_HOLDOUT", "A_2026Q4")
    holdout.assert_unlocked(["2026-10-15"])
    with pytest.raises(PermissionError):
        holdout.assert_unlocked(["2022-03-01"])
