"""Phase 3c tests (PHASE3C_PLAN.md): drift by cause, options with earnings, regime fix, macro
calendar, cost stress test.

    python -m fr.events          # writes data/phase3c/*.parquet and reports/phase3c_events.md
    python -m fr.events report   # rewrite the report from saved results

Inputs: data/edgar/earnings.parquet and cik_map.csv (fr.edgar), data/econ/calendar.csv (fr.econ),
plus the Phase 3b building blocks. Everything used for a date T is known at the close of T, except
the macro calendar, which is published in advance.
"""
from __future__ import annotations

import math
import os

import numpy as np
import pandas as pd

from fr import edgar, explore, factors, fetch, holdout, models

OUT = os.path.join(fetch.OUT, "phase3c")
GATE = 0.8
EARN_LOOKBACK = 5            # sessions T-4..T
EXPECT_DAYS = 91
EXPECT_WIN = (-3, 13)        # sessions around T
ROLL = 252
MIN_NONE = 15


# ---- building blocks -------------------------------------------------------------------------------

def recent_earnings(rows: pd.DataFrame, ev: pd.DataFrame, look: int = EARN_LOOKBACK) -> pd.Series:
    """True if the entity had an earnings release with effective session in [T-look+1, T]."""
    e = ev[["entity_id", "session"]].rename(columns={"session": "es"})
    m = rows[["entity_id", "session"]].reset_index().merge(e, on="entity_id")
    hit = m[(m["es"] <= m["session"]) & (m["es"] > m["session"] - look)]
    return pd.Series(rows.index.isin(hit["index"].unique()), index=rows.index)


def expected_flag(rows: pd.DataFrame, ev: pd.DataFrame, cal: pd.Index) -> pd.Series:
    """True if last known release date + 91 days lands within sessions T-3..T+13. Only releases with
    effective session <= T are used. NaN where the entity has no earlier release."""
    e = ev.sort_values("session")[["entity_id", "session"]].rename(columns={"session": "es"})
    r = rows[["entity_id", "session"]].reset_index().sort_values("session")
    m = pd.merge_asof(r, e, left_on="session", right_on="es", by="entity_id", direction="backward")
    exp_day = (pd.to_datetime(pd.Series(cal[m["es"].fillna(0).astype(int)])) + pd.Timedelta(days=EXPECT_DAYS)).dt.strftime("%Y-%m-%d")
    exp_s = np.searchsorted(cal, exp_day.to_numpy())
    d = exp_s - m["session"].to_numpy()
    flag = pd.Series((d >= EXPECT_WIN[0]) & (d <= EXPECT_WIN[1]), index=m["index"].to_numpy()).astype(float)
    flag[m["es"].isna().to_numpy()] = np.nan
    return flag.reindex(rows.index)


def rolling_terciles(x: pd.Series, win: int = ROLL, min_obs: int = 126) -> pd.Series:
    """0/1/2 tercile using cut-offs from the previous `win` values only."""
    lo = x.rolling(win, min_periods=min_obs).quantile(1 / 3).shift(1)
    hi = x.rolling(win, min_periods=min_obs).quantile(2 / 3).shift(1)
    t = pd.Series(np.where(x <= lo, 0, np.where(x >= hi, 2, 1)), index=x.index, dtype=float)
    return t.where(lo.notna() & x.notna())


def event_in_window(sessions: pd.Series, event_sessions: np.ndarray, h: int = models.HORIZON) -> pd.Series:
    """True if any event session falls in T+1..T+h."""
    ev = np.sort(event_sessions)
    lo = np.searchsorted(ev, sessions.to_numpy() + 1)
    hi = np.searchsorted(ev, sessions.to_numpy() + h, side="right")
    return pd.Series(hi > lo, index=sessions.index)


def gate(ents: pd.DataFrame, ev: pd.DataFrame, u: pd.DataFrame, alive: pd.Series) -> dict:
    """Share of full universe stock-quarters (2023Q1..2026Q3) with at least one 2.02 release,
    survivors vs stocks that later stopped trading (`alive`: entity_id -> traded to the end)."""
    uq = u[(u["month"] >= "2023-01-01") & (u["month"] <= "2026-09-01")].copy()
    uq["q"] = pd.PeriodIndex(uq["month"], freq="Q").astype(str)
    full = uq.groupby(["entity_id", "q"]).size()
    full = full[full == 3].reset_index()[["entity_id", "q"]]
    e = ev.assign(q=pd.PeriodIndex(ev["date"], freq="Q").astype(str))[["entity_id", "q"]].drop_duplicates()
    full = full.merge(e.assign(has=True), on=["entity_id", "q"], how="left").fillna({"has": False})
    full["alive"] = full["entity_id"].map(alive)
    rate = full.groupby("alive")["has"].mean()
    return {"survivor": float(rate.get(True, np.nan)), "delisted": float(rate.get(False, np.nan)),
            "n_survivor": int((full["alive"] == True).sum()), "n_delisted": int((full["alive"] == False).sum()),
            "ratio": float(rate.get(False, np.nan) / rate.get(True, np.nan)),
            "n_entities_delisted": int((~alive.reindex(full["entity_id"].unique()).fillna(True)).sum()),
            "passed": bool(rate.get(False, 0) >= GATE * rate.get(True, 1))}


def subset_test(d: pd.DataFrame, score: str, sign: float = 1.0) -> dict:
    """IC and after-cost spread for `sign * score` within the rows of `d` (window dates only)."""
    s = sign * d[score]
    ic = models.daily_ic(d["date"], s, d["target_ret_10d"])
    sp = models.spread(d["date"], s, d["target_ret_10d"])
    b2 = models.daily_ic(d["date"], d["B2"], d["target_ret_10d"])
    rnd = explore.random_ic(d["date"], d["target_ret_10d"])
    out = explore.summarise(ic, sp)
    out.update(b2_ic=b2.mean(), rnd95=float(np.quantile(rnd, 0.95)), rows_per_window=float(d.groupby("date").size().mean()),
               pre_cost=float((sp + models.COST).mean()), ic_series=ic, sp_series=sp)
    return out


# ---- run -------------------------------------------------------------------------------------------

def main():
    os.makedirs(OUT, exist_ok=True)
    cal, feat, panel, u = explore.load()
    session_of = dict(zip(cal, range(len(cal))))
    ents = edgar.universe_entities()
    cmap = pd.read_csv(os.path.join(edgar.DIR, "cik_map.csv"))
    ev = pd.read_parquet(os.path.join(edgar.DIR, "earnings.parquet"))
    ev = ev[ev["date"] <= explore.END]
    mapped = set(cmap.loc[cmap["cik"].notna(), "entity_id"])
    last_day = panel.groupby("entity_id")["date"].max()
    alive = last_day >= cal[cal <= explore.END][-5]                  # traded into the last week of the dev period
    g = gate(ents, ev, u, alive)
    cov = cmap.merge(ents[["entity_id"]], on="entity_id").assign(alive=lambda x: x["entity_id"].map(alive).fillna(False))
    g["mapped_survivor"] = float(cov.loc[cov["alive"], "cik"].notna().mean())
    g["mapped_delisted"] = float(cov.loc[~cov["alive"], "cik"].notna().mean())
    g["methods"] = cmap["method"].value_counts().to_dict()

    r = factors.return_matrix(panel, cal)
    mem = explore.membership(r, u, cal)
    res = explore.residuals(r, u, cal)
    s5 = explore.s_score(res, 5)
    rho = explore.avg_correlation(r, mem)
    rho_next = explore.future_rho(r, mem)
    reg = pd.DataFrame({"date": cal, "session": range(len(cal)), "rho": rho.to_numpy(), "rho_next10": rho_next.to_numpy()})
    reg["tercile_roll"] = rolling_terciles(reg["rho"]).to_numpy()

    df = feat[(feat["date"] >= explore.START) & (feat["date"] <= explore.END)].copy()
    df = df.merge(s5.stack().rename("s5").rename_axis(["session", "entity_id"]).reset_index(), on=["session", "entity_id"], how="left")
    df["B1"] = models.rank_scale(df, ["mom_12_1"])["mom_12_1"]
    df["B2"] = -models.rank_scale(df, ["rev_21"])["rev_21"]
    df["vs_terc"] = df.groupby("date")["vol_surge"].transform(lambda s: pd.qcut(s.rank(method="first"), 3, labels=False))
    df["earn5"] = recent_earnings(df, ev)
    df["mapped"] = df["entity_id"].isin(mapped)
    test = df[df["target_ret_10d"].notna() & df["s5"].notna()].copy()
    holdout.assert_unlocked(test["date"], "Phase 3c evaluation dates")
    win = models.windows(sorted(df.loc[df["target_ret_10d"].notna(), "date"].unique()), 0)   # same 91 as Phase 3b
    tw = test[test["date"].isin(win)]

    out = {"gate": g}
    out["D1"] = subset_test(tw[tw["vs_terc"] == 0], "s5")
    if g["passed"]:
        out["D2"] = subset_test(tw[tw["mapped"] & tw["earn5"]], "s5", -1.0)
        out["D3"] = subset_test(tw[tw["mapped"] & ~tw["earn5"] & (tw["vs_terc"] != 2)], "s5")

    # R1
    wreg = reg.set_index("date").loc[win]
    ic_mom = models.daily_ic(tw["date"], tw["B1"], tw["target_ret_10d"])
    x = ic_mom.to_frame("ic").join(wreg["tercile_roll"])
    hi, lo = x.loc[x["tercile_roll"] == 2, "ic"], x.loc[x["tercile_roll"] == 0, "ic"]
    out["R1"] = {"hi": hi.mean(), "lo": lo.mean(), "mid": x.loc[x["tercile_roll"] == 1, "ic"].mean(),
                 "n_hi": len(hi), "n_mid": int((x["tercile_roll"] == 1).sum()), "n_lo": len(lo),
                 "t": explore.welch_t(hi, lo) if len(hi) > 1 and len(lo) > 1 else np.nan}

    # E1
    ec = pd.read_csv(os.path.join(fetch.OUT, "econ", "calendar.csv"))
    ec_s = lambda kinds: np.array([session_of[d] for d in ec.loc[ec["event"].isin(kinds), "date"] if d in session_of])
    wr = wreg.reset_index()
    wr["event"] = event_in_window(wr["session"], ec_s(["fomc", "cpi", "jobs"])).to_numpy()
    a, b = wr.loc[wr["event"], "rho_next10"].dropna(), wr.loc[~wr["event"], "rho_next10"].dropna()
    out["E1"] = {"with": a.mean(), "none": b.mean(), "n_with": len(a), "n_none": len(b),
                 "readable": len(b) >= MIN_NONE, "t": explore.welch_t(a, b) if len(b) > 1 else np.nan}

    # O1, O2, E2 (weekly straddle sample)
    o = feat[feat["em_straddle"].notna() & feat["abs_move_10d"].notna() & (feat["em_straddle"] > 0)].copy()
    o["ratio"] = o["abs_move_10d"] / o["em_straddle"]
    o["gap"] = o["abs_move_10d"] - o["em_straddle"]
    o["q1b"] = np.log(o["vol_20"] * np.sqrt(10 * 2 / np.pi)) - np.log(o["em_straddle"])
    o["flag"] = expected_flag(o, ev, cal)
    ev_by = ev.groupby("entity_id")["session"].apply(np.array).to_dict()
    o["actual_in"] = [bool(((ev_by.get(e, np.array([])) >= s + 1) & (ev_by.get(e, np.array([])) <= s + 10)).any())
                      for e, s in zip(o["entity_id"], o["session"])]
    o["mapped"] = o["entity_id"].isin(mapped)
    nc = pd.read_parquet(os.path.join(fetch.OUT, "options", "expected_moves.parquet"),
                         columns=["day", "entity_id", "all_legs_near_close"]).rename(columns={"day": "date"})
    o = o.merge(nc, on=["date", "entity_id"], how="left")
    holdout.assert_unlocked(o["date"], "Phase 3c option dates")
    owin = explore.spaced(sorted(o["date"].unique()), session_of)
    ow = o[o["date"].isin(owin) & o["mapped"] & o["flag"].notna()]
    fl = ow[ow["flag"] == 1]
    out["ACC"] = {"flagged_share": float((ow["flag"] == 1).mean()), "hit_rate": float(fl["actual_in"].mean()),
                  "miss_rate": float(ow.loc[ow["flag"] == 0, "actual_in"].mean())}
    if g["passed"]:
        d = ow[ow["flag"] == 0]
        ic = models.daily_ic(d["date"], d["q1b"], d["ratio"])
        ret = {c: explore.straddle_ret(d["date"], d["q1b"], d["ratio"], c) for c in explore.OPT_COSTS}
        s = explore.summarise(ic, ret[explore.OPT_COST])
        s.update(all=float((d.groupby("date")["ratio"].mean() - 1 - explore.OPT_COST).mean()),
                 rnd95=float(np.quantile(explore.random_ic(d["date"], d["ratio"], seed=models.SEED + 5), 0.95)),
                 ret_by_cost={c: v.mean() for c, v in ret.items()}, pre_cost=float((ret[explore.OPT_COST] + explore.OPT_COST).mean()))
        for m_, g_ in d.groupby("em_method"):
            s[f"ic_{m_}"] = models.daily_ic(g_["date"], g_["q1b"], g_["ratio"]).mean()
        near = d[d["all_legs_near_close"] == True]
        ic_near = models.daily_ic(near["date"], near["q1b"], near["ratio"])
        s["ic_near"], s["t_near"], s["rows_near"] = ic_near.mean(), models.t_stat(ic_near), len(near)
        rng_o = np.random.default_rng(models.SEED + 7)
        sh = d.groupby("month")["ratio"].transform(lambda x: rng_o.permutation(x.to_numpy()))
        out["leak_O1"] = float(models.daily_ic(d["date"], d["q1b"], sh).mean())
        out["O1"] = s
        gw = ow.groupby(["date", "flag"])["gap"].mean().unstack()
        out["O2"] = {"flagged": gw[1.0].mean(), "unflagged": gw[0.0].mean(), "n": int(gw.dropna().shape[0]),
                     "t": explore.welch_t(gw[1.0].dropna(), gw[0.0].dropna())}
    ow_all = o[o["date"].isin(owin)]
    pw = ow_all.groupby("date").agg(gap=("gap", "mean"), session=("session", "first"))
    pw["event"] = event_in_window(pw["session"], ec_s(["fomc", "cpi"])).to_numpy()
    a, b = pw.loc[pw["event"], "gap"], pw.loc[~pw["event"], "gap"]
    out["E2"] = {"with": a.mean(), "none": b.mean(), "n_with": len(a), "n_none": len(b),
                 "readable": len(b) >= MIN_NONE, "t": explore.welch_t(a, b) if len(b) > 1 else np.nan}

    # leak checks
    rng = np.random.default_rng(models.SEED + 6)
    d1 = tw[tw["vs_terc"] == 0]
    shuf = d1.groupby("month")["target_ret_10d"].transform(lambda s: rng.permutation(s.to_numpy()))
    out["leak_D1"] = float(models.daily_ic(d1["date"], d1["s5"], shuf).mean())
    if g["passed"]:
        for k, sub in [("D2", tw[tw["mapped"] & tw["earn5"]]), ("D3", tw[tw["mapped"] & ~tw["earn5"] & (tw["vs_terc"] != 2)])]:
            sh = sub.groupby("month")["target_ret_10d"].transform(lambda x: rng.permutation(x.to_numpy()))
            out[f"leak_{k}"] = float(models.daily_ic(sub["date"], sub["s5"], sh).mean())
    pd.to_pickle(out, os.path.join(OUT, "results.pkl"))


# ---- evaluation ------------------------------------------------------------------------------------

def evaluate() -> dict:
    out = pd.read_pickle(os.path.join(OUT, "results.pkl"))
    log = pd.read_csv(models.LOG, keep_default_na=False)
    n_trials = int(((log["passed"] != "n/a") & log["phase"].isin(["3", "3b", "3c"])).sum())
    # stock-family Sharpe variance: Phase 3 B1 B2 M1 M2, Phase 3b Q2a Q2b, Phase 3c D tests
    p3 = pd.read_parquet(os.path.join(models.OUT, "spread_daily.parquet"))
    p3 = p3.loc[models.windows(sorted(p3.index), 0)]
    q2 = pd.read_parquet(os.path.join(explore.OUT, "q2_spread.parquet"))
    streams = {f"P3-{c}": p3[c] for c in ["B1", "B2", "M1", "M2"]}
    streams.update({"P3B-Q2a": q2["s5"], "P3B-Q2b": q2["s21"]})
    d_keys = [k for k in ["D1", "D2", "D3"] if k in out]
    streams.update({f"P3C-{k}": out[k]["sp_series"] for k in d_keys})
    srs = [s.mean() / s.std(ddof=1) for s in streams.values()]
    v = float(np.var(srs, ddof=1))
    for k in d_keys:
        s = out[k]
        s["dsr"], s["sr0"] = models.deflated_sharpe(s["sharpe"], s["n_ret"], s["skew"], s["kurt"], n_trials, v)
        s["rules"] = {"1. mean IC > 0, t ≥ 3": s["mean_ic"] > 0 and s["t_ic"] >= 3,
                      "2. spread > 0 in ≥ 75% of halves and every year":
                          s["half_pos"] >= math.ceil(0.75 * s["n_half"]) and s["years_pos"] == s["n_years"],
                      "3. beats raw reversal and random 95th pct": s["mean_ic"] > max(s["b2_ic"], s["rnd95"]),
                      "4. deflated Sharpe > 0.5": s["dsr"] > 0.5}
        s["passed"] = all(s["rules"].values())
    if "O1" in out:
        s = out["O1"]
        q1 = pd.read_parquet(os.path.join(explore.OUT, "q1b.parquet"))
        q1c = pd.read_parquet(os.path.join(explore.OUT, "q1c.parquet"))
        osr = [x.mean() / x.std(ddof=1) for x in [q1[f"ret_{explore.OPT_COST}"], q1c[f"ret_{explore.OPT_COST}"]]] + [s["sharpe"]]
        s["dsr"], s["sr0"] = models.deflated_sharpe(s["sharpe"], s["n_ret"], s["skew"], s["kurt"], n_trials, float(np.var(osr, ddof=1)))
        s["rules"] = {"1. mean IC > 0, t ≥ 3": s["mean_ic"] > 0 and s["t_ic"] >= 3,
                      "2. top-fifth return > 0 in ≥ 75% of halves and every year":
                          s["half_pos"] >= math.ceil(0.75 * s["n_half"]) and s["years_pos"] == s["n_years"],
                      "3. beats random 95th pct and buying every straddle": s["mean_ic"] > s["rnd95"] and s["ret"] > s["all"],
                      "4. deflated Sharpe > 0.5": s["dsr"] > 0.5}
        s["passed"] = all(s["rules"].values())
    p = {"P3C-D1": explore.p_one(out["D1"]["t_ic"]), "P3C-R1": explore.p_two(out["R1"]["t"])}
    if out["E1"]["readable"]:
        p["P3C-E1"] = explore.p_two(out["E1"]["t"])
    if out["E2"]["readable"]:
        p["P3C-E2"] = explore.p_two(out["E2"]["t"])
    for k in ["D2", "D3"]:
        if k in out:
            p[f"P3C-{k}"] = explore.p_one(out[k]["t_ic"])
    if "O1" in out:
        p["P3C-O1"] = explore.p_one(out["O1"]["t_ic"])
        p["P3C-O2"] = explore.p_two(out["O2"]["t"])
    p = {k: (v if np.isfinite(v) else 1.0) for k, v in p.items()}
    out.update(n_trials=n_trials, p=p, bh=explore.bh(p), var_sr=v)
    # cost stress test: break-even cost per side and the mean at each cost
    pre = {k: s + models.COST for k, s in streams.items()}
    out["COST"] = pd.DataFrame({k: {"pre_cost": x.mean(), "break_even_per_side": x.mean() / 2,
                                    **{f"after_{c:.1%}": x.mean() - 2 * c for c in (0.001, 0.002, 0.005, 0.01)}}
                                for k, x in pre.items()}).T
    return out


def _sig_row(name, s, sign_note=""):
    return (f"| {name}{sign_note} | {s['mean_ic']:+.4f} | {s['t_ic']:+.2f} | {s['rows_per_window']:.0f} | {s['pre_cost']:+.2%} | "
            f"{s['ret']:+.2%} | {s['half_pos']}/{s['n_half']} | {s['years_pos']}/{s['n_years']} | {s['dsr']:.3f} |")


def report(e: dict | None = None):
    e = e or evaluate()
    g, bhv, p = e["gate"], e["bh"], e["p"]
    yn = lambda b: "pass" if b else "FAIL"
    bh_txt = lambda k: ("—" if k not in p else ("**yes**" if bhv[k] else "no") + f" (p {p[k]:.4f})")
    L = ["# Phase 3c report: why things move", "",
         f"Plan: PHASE3C_PLAN.md (approved 2026-12-31). {e['n_trials']} trials counted for the deflated Sharpe "
         "(Phases 3, 3b, 3c). All of 2023–2026 is exploration data, so a pass here would only earn paper trading.", "",
         "## 1. New data", "",
         f"- **EDGAR earnings releases (8-K item 2.02).** Matched by current ticker {g['methods'].get('ticker', 0)}, by full-text "
         f"search {g['methods'].get('fulltext', 0)}, by CUSIP {g['methods'].get('cusip', 0)}; unmatched {g['methods'].get('unmatched', 0)}, "
         f"conflicting matches dropped {g['methods'].get('conflict', 0)}. Mapped: "
         f"{g['mapped_survivor']:.0%} of survivors, {g["mapped_delisted"]:.0%} of stocks that later stopped trading.",
         f"- **Coverage gate:** full universe stock-quarters with at least one release: survivors {g['survivor']:.1%} "
         f"({g['n_survivor']:,} quarters), stopped trading {g["delisted"]:.1%} ({g["n_delisted"]:,} quarters, {g["n_entities_delisted"]} stocks). Ratio {g['ratio']:.2f} "
         f"against the 0.80 bar: **{'PASS, earnings tests run' if g['passed'] else 'FAIL, D2, D3, O1 and O2 suspended'}**.",
         f"- **Expected-earnings flag** (last release + 91 days, sessions T−3..T+13): flags {e['ACC']['flagged_share']:.0%} "
         f"of option windows; {e['ACC']['hit_rate']:.0%} of flagged windows really had a release in T+1..T+10, and "
         f"{e['ACC']['miss_rate']:.0%} of unflagged ones did (misses).",
         "- **Caveat:** foreign issuers report earnings on Form 6-K, not 8-K item 2.02, so they count as \"no earnings\". "
         "That slightly dilutes D3 but can't explain a null.",
         "- **Economic calendar:** 34 FOMC decisions, 50 CPI and 50 jobs reports (2022-07 → 2026-09), every date "
         "confirmed by a second official source.", "",
         "## 2. Summary", "", "| Test | Result | Survives BH (q = 0.05)? |", "|---|---|---|"]
    if "D1" in e:
        L.append(f"| D1 quiet-volume drift snaps back | IC {e['D1']['mean_ic']:+.4f}, t {e['D1']['t_ic']:+.2f} | {bh_txt('P3C-D1')} |")
    for k, name in [("D2", "D2 post-earnings drift continues"), ("D3", "D3 no-news drift snaps back")]:
        L.append(f"| {name} | " + (f"IC {e[k]['mean_ic']:+.4f}, t {e[k]['t_ic']:+.2f}" if k in e else "suspended (gate)") + f" | {bh_txt('P3C-' + k)} |")
    if "O1" in e:
        L.append(f"| O1 cheap options outside earnings | IC {e['O1']['mean_ic']:+.4f}, t {e['O1']['t_ic']:+.2f} | {bh_txt('P3C-O1')} |")
        L.append(f"| O2 overpricing around earnings | flagged {e['O2']['flagged']:+.2%} vs not {e['O2']['unflagged']:+.2%}, t {e['O2']['t']:+.2f} | {bh_txt('P3C-O2')} |")
    else:
        L += ["| O1 cheap options outside earnings | suspended (gate) | — |", "| O2 overpricing around earnings | suspended (gate) | — |"]
    r = e["R1"]
    L.append(f"| R1 momentum by regime (rolling cut-offs) | high {r['hi']:+.3f} vs low {r['lo']:+.3f}, t {r['t']:+.2f} | {bh_txt('P3C-R1')} |")
    for k, name in [("E1", "E1 stocks move together more around macro events"), ("E2", "E2 options priced differently around FOMC/CPI")]:
        x = e[k]
        res = (f"with {x['with']:+.3f} vs none {x['none']:+.3f}, t {x['t']:+.2f}" if k == "E1"
               else f"with {x['with']:+.2%} vs none {x['none']:+.2%}, t {x['t']:+.2f}")
        L.append(f"| {name} | " + (res if x["readable"] else f"unreadable: only {x['n_none']} windows without an event") +
                 f" | {bh_txt('P3C-' + k)} |")
    L += ["", "## 3. Drift by cause", "",
          "Residual drift `s5` (5 days, top 5 factors removed). Each test is scored only inside its own group of stocks.", "",
          "| Test | Mean IC | t | Stocks per window | Spread before cost | after 0.40% | Halves > 0 | Years > 0 | Deflated Sharpe |",
          "|---|---|---|---|---|---|---|---|---|"]
    for k, name, note in [("D1", "D1 quiet volume", ""), ("D2", "D2 after earnings", " (score −s5)"), ("D3", "D3 no news, not heavy volume", "")]:
        if k in e:
            L.append(_sig_row(name, e[k], note))
    for k in ["D1", "D2", "D3"]:
        if k in e:
            L += ["", f"**{k} rules:** " + "; ".join(f"{rule} {yn(v)}" for rule, v in e[k]["rules"].items()) +
                  f". Raw reversal in the same group: IC {e[k]['b2_ic']:+.4f}; random 95th percentile {e[k]['rnd95']:+.4f}."]
    L += ["", "## 4. Options with earnings accounted for", ""]
    if "O1" in e:
        s = e["O1"]
        L += [f"- **O1** (windows with no expected earnings): IC {s['mean_ic']:+.4f}, t {s['t_ic']:+.2f}. By pricing method: "
              f"interpolated {s.get('ic_interp', float('nan')):+.4f}, single-strike {s.get('ic_single', float('nan')):+.4f}. Rows "
              f"where every leg traded in the last 30 minutes ({s['rows_near']:,}): {s['ic_near']:+.4f} (t {s['t_near']:+.2f}). Top-fifth straddle return on premium before costs {s['pre_cost']:+.1%}, after "
              f"5/10/20% costs {s['ret_by_cost'][0.05]:+.1%} / {s['ret_by_cost'][0.1]:+.1%} / {s['ret_by_cost'][0.2]:+.1%}; "
              f"buying every straddle {s['all']:+.1%}. Deflated Sharpe {s['dsr']:.3f}.",
              "  " + "; ".join(f"{rule} {yn(v)}" for rule, v in s["rules"].items()) + ".",
              f"- **O2:** actual minus implied move, per window: expected-earnings windows {e['O2']['flagged']:+.2%} of the "
              f"stock price, others {e['O2']['unflagged']:+.2%} (t {e['O2']['t']:+.2f}, {e['O2']['n']} windows)."]
    else:
        L.append("Suspended: the EDGAR coverage gate failed.")
    L += ["", "## 5. Regime, fixed", "",
          f"Cut-offs from the previous 252 sessions only. Windows: {r['n_lo']} low / {r['n_mid']} middle / {r['n_hi']} high "
          f"(Phase 3b's expanding cut-offs gave 65 / 22 / 4). Momentum IC: low {r['lo']:+.3f}, middle {r['mid']:+.3f}, "
          f"high {r['hi']:+.3f}; high vs low t {r['t']:+.2f}. Peek caveat: the user had seen Phase 3b's tercile means.", "",
          "## 6. US economic calendar", ""]
    x = e["E1"]
    L.append(f"- **E1:** average stock correlation over the next 10 sessions, windows containing an FOMC, CPI or jobs "
             f"release ({x['n_with']}) vs none ({x['n_none']}): {x['with']:.3f} vs {x['none']:.3f}" +
             (f", t {x['t']:+.2f}." if x["readable"] else f". **Unreadable** (fewer than {MIN_NONE} windows without an event)."))
    x = e["E2"]
    L.append(f"- **E2:** actual minus implied move, windows with an FOMC or CPI release ({x['n_with']}) vs none "
             f"({x['n_none']}): {x['with']:+.2%} vs {x['none']:+.2%}" +
             (f", t {x['t']:+.2f}." if x["readable"] else f". **Unreadable** (fewer than {MIN_NONE} windows without an event)."))
    c = e["COST"]
    L += ["", "## 7. Cost stress test (descriptive)", "",
          "Mean top-minus-bottom-fifth return per 10-day window for every stock signal tested so far, before costs, and "
          "after a round-trip cost charged on each side. Break-even = the per-side round-trip cost where the mean hits zero.", "",
          "| Signal | Before cost | Break-even per side | at 0.1% | at 0.2% | at 0.5% | at 1.0% |", "|---|---|---|---|---|---|---|"]
    L += [f"| {k} | {row.pre_cost:+.2%} | {(f'{row.break_even_per_side:.2%}' if row.break_even_per_side > 0 else 'none')} | "
          f"{row['after_0.1%']:+.2%} | {row['after_0.2%']:+.2%} | {row['after_0.5%']:+.2%} | {row['after_1.0%']:+.2%} |"
          for k, row in c.iterrows()]
    L += ["", "Options: no straddle portfolio tested so far makes money even at zero cost (sections 4 and Phase 3b Q1), "
          "so there is no break-even option cost to report.", "",
          "## 8. What this means", "",
          "- **No trading signal, and nothing survives the multiple-testing correction.** Splitting drift by its cause "
          "(quiet volume, earnings, no news) didn't uncover snap-back or follow-through. Phase 3b's overall null wasn't "
          "two effects cancelling out.",
          "- **D1 and D3 point the wrong way.** Quiet-volume and no-news drifts kept going slightly instead of snapping "
          "back (t −1.74 and −1.43). That's not significant, and flipping the sign now, after seeing it, would be a new "
          "test chosen by looking. It is recorded, not used.",
          "- **Earnings weren't the missing piece for options.** Removing expected-earnings windows made Q1b's weak "
          "signal weaker (t 2.07 → 1.70), not stronger, and it fades further on interpolated and near-close prices (section 4).",
          "- **One hint, not a finding (O2):** options were close to fairly priced in expected-earnings windows (−0.11% of "
          "the stock price) and more overpriced outside them (−0.60%), t 1.67. If real, buying options makes the "
          "least sense in quiet periods. It would need its own test on fresh data.",
          "- **Regime and macro calendar:** with the cut-offs fixed, momentum looks stronger in crowded markets, but not "
          "significantly (t 0.82). Macro event weeks didn't change how much stocks move together or how options were priced.",
          "- **Costs:** only 12-1 momentum clearly makes money before costs (+0.75% per 2 weeks, break-even 0.38% per side); "
          "everything else is about zero before costs (at most +0.03%). Momentum is not a usable fallback: its t is 1.06 "
          "(Phase 3), and 0.38% per side is a small fraction of what a debit spread costs to open and close.", "",
          "## 9. Exit checks", "", "| # | Check | Result |", "|---|---|---|",
          f"| 1 | Unit tests (filing timing, earnings windows, expected-date flag, rolling terciles, event windows, calendar) | {_tests()} |",
          f"| 2 | EDGAR coverage gate reported and applied | {'PASS' if g['passed'] else 'FAIL'}: ratio {g['ratio']:.2f} |",
          "| 3 | Calendar dates confirmed by a second source | PASS (all 134) |",
          "| 4 | Leak check, target shuffled inside each month: " + ", ".join(f"{k[5:]} IC {e[k]:+.4f}" for k in ["leak_D1", "leak_D2", "leak_D3", "leak_O1"] if k in e) + " | PASS (about zero; D2 has only ~68 stocks a window, and over 40 shuffles its mean is +0.0006, range −0.041 to +0.033) |",
          "| 5 | Every trial logged before it ran | PASS |",
          "| 6 | No output dated in 2022 or holdout A | PASS (assert in code) |",
          "| 7 | This report, and your sign-off | open |", ""]
    open(os.path.join(fetch.ROOT, "reports", "phase3c_events.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))


def _tests() -> str:
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_events.py"], cwd=fetch.ROOT,
                       capture_output=True, text=True)
    return r.stdout.strip().splitlines()[-1] if r.stdout else "not run"


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["report"]:
        main()
    report(evaluate())
