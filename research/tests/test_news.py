import pandas as pd
import pytest

from fr import news

CAL = pd.Index(["2024-07-01", "2024-07-02", "2024-07-03", "2024-07-05", "2024-07-08"])
PANEL = pd.DataFrame({"entity_id": ["AAA#1"] * 5, "symbol": "AAA", "session": range(5)})


@pytest.fixture(autouse=True)
def _no_open_holdout(monkeypatch):
    monkeypatch.delenv("FR_OPEN_HOLDOUT", raising=False)


def run(rows):
    df = pd.DataFrame(rows, columns=["symbol", "first_published_at", "headline", "source", "id"])
    return news.clean(df, CAL, PANEL)


def test_known_session_is_first_close_at_or_after_publish():
    out, _ = run([("AAA", "2024-07-01T19:59:00Z", "a", "b", 1),     # 15:59 NY -> that day's close
                  ("AAA", "2024-07-01T20:01:00Z", "b", "b", 2),     # 16:01 NY -> next session
                  ("AAA", "2024-07-04T15:00:00Z", "c", "b", 3)])    # holiday -> next session (07-05)
    assert out.set_index("id")["known_date"].to_dict() == {1: "2024-07-01", 2: "2024-07-02", 3: "2024-07-05"}


def test_half_day_close_is_13_00():
    out, _ = run([("AAA", "2024-07-03T17:30:00Z", "a", "b", 1)])     # 13:30 NY on a half day
    assert out["known_date"].iloc[0] == "2024-07-05"


def test_duplicates_recaps_and_unknown_tickers():
    out, stats = run([("AAA", "2024-07-01T14:00:00Z", "AAA Shares Are Trading Higher; Why the stock is up", "b", 1),
                      ("AAA", "2024-07-01T14:00:00Z", "AAA Shares Are Trading Higher; Why the stock is up", "b", 1),
                      ("AAA", "2024-07-02T14:00:00Z", "AAA Shares jump after FDA approval", "b", 2),
                      ("AAA", "2024-07-02T15:00:00Z", "AAA announces FDA approval", "b", 3),
                      ("ZZZ", "2024-07-02T15:00:00Z", "unknown ticker", "b", 4)])
    assert stats["duplicates_dropped"] == 1 and stats["no_entity_dropped"] == 1
    assert out.set_index("id")["is_recap"].to_dict() == {1: True, 2: True, 3: False}


def test_holdout_a_news_is_dropped():
    cal = pd.Index(["2026-09-30", "2026-10-01"])
    panel = pd.DataFrame({"entity_id": ["AAA#1"] * 2, "symbol": "AAA", "session": [0, 1]})
    df = pd.DataFrame([("AAA", "2026-09-30T15:00:00Z", "x", "b", 1), ("AAA", "2026-10-01T15:00:00Z", "y", "b", 2)],
                      columns=["symbol", "first_published_at", "headline", "source", "id"])
    out, _ = news.clean(df, cal, panel)
    assert out["id"].tolist() == [1]


def test_repeated_index_from_concat_keeps_all_rows():
    a = pd.DataFrame([("AAA", "2024-07-01T14:00:00Z", "a", "b", 1)],
                     columns=["symbol", "first_published_at", "headline", "source", "id"])
    b = a.assign(id=2)
    out, stats = news.clean(pd.concat([a, b]), CAL, PANEL)     # both rows have index 0
    assert sorted(out["id"]) == [1, 2] and stats["no_entity_dropped"] == 0


def test_weekly_counts_include_empty_weeks():
    out = pd.DataFrame({"known_date": ["2024-07-01", "2024-07-15"], "id": [1, 2]})
    w = news.weekly_counts(out, "2024-07-01")
    assert w.tolist() == [1, 0, 1]
