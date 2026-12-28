"""Locked holdout periods. Every loader must pass its data through `drop_locked`.

Only change LOCKED by adding a dated note to PHASE0_SPEC.md's change log first. Opening a holdout
for the final test sets FR_OPEN_HOLDOUT to its name, once, at the end of Phase 5.
"""
from __future__ import annotations

import os

import pandas as pd

# name -> (first locked date, last locked date), inclusive. Holdout B is pending approval in
# PHASE0_SPEC.md; it's locked now because releasing it later is free and un-seeing it isn't.
LOCKED: dict[str, tuple[str, str]] = {
    "A_2026Q4": ("2026-10-01", "2026-12-31"),
    "B_2022": ("2022-01-01", "2022-12-31"),
}

# Holdout B may still be used as warm-up history for features (moving averages, momentum);
# it may never supply targets or evaluation dates.
WARMUP_ALLOWED = {"B_2022"}


def _open() -> set[str]:
    return {s.strip() for s in os.environ.get("FR_OPEN_HOLDOUT", "").split(",") if s.strip()}


def locked_mask(dates, *, warmup: bool = False) -> pd.Series:
    """True where a date falls in a locked period. `dates` may be dates, strings or tz-aware
    timestamps (converted to New York dates)."""
    d = pd.to_datetime(pd.Series(dates))
    if d.dt.tz is not None:
        d = d.dt.tz_convert("America/New_York").dt.tz_localize(None)
    d = d.dt.normalize()
    mask = pd.Series(False, index=d.index)
    opened = _open()
    for name, (start, end) in LOCKED.items():
        if name in opened or (warmup and name in WARMUP_ALLOWED):
            continue
        mask |= (d >= pd.Timestamp(start)) & (d <= pd.Timestamp(end))
    return mask


def drop_locked(df: pd.DataFrame, col: str, *, warmup: bool = False) -> pd.DataFrame:
    """Remove rows whose `col` date is in a locked period."""
    keep = ~locked_mask(df[col], warmup=warmup).to_numpy()
    return df.loc[keep]


def assert_unlocked(dates, what: str = "evaluation dates") -> None:
    """Raise if any target/evaluation date is in a locked period (warm-up never applies here)."""
    m = locked_mask(dates)
    if m.any():
        bad = pd.to_datetime(pd.Series(dates))[m.to_numpy()]
        raise PermissionError(f"{what} touch a locked holdout ({m.sum()} rows, e.g. {bad.iloc[0]})")
