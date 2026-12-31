"""SEC EDGAR earnings-release dates (PHASE3C_PLAN.md §1a).

    python -m fr.edgar map      # entity -> CIK (data/edgar/cik_map.csv)
    python -m fr.edgar fetch    # filing histories for every mapped CIK (data/edgar/sub/*.json)
    python -m fr.edgar build    # 8-K item 2.02 events -> data/edgar/earnings.parquet

Requests identify the requester (SEC policy) with SEC_USER_AGENT from the repo .env, at most ~8 a
second. Filings dated in a locked holdout are dropped on load; 2022 stays as warm-up history.
"""
from __future__ import annotations

import collections
import json
import os
import time

import numpy as np
import pandas as pd
import requests

from fr import fetch, holdout

def _ua() -> str:
    """SEC requires a contact in the User-Agent. Set SEC_USER_AGENT in the repo .env (git-ignored)."""
    fetch.fa.load_env()
    ua = os.environ.get("SEC_USER_AGENT")
    if not ua:
        raise SystemExit("set SEC_USER_AGENT (e.g. \"project-name you@example.com\") in the repo .env")
    return ua
DIR = os.path.join(fetch.OUT, "edgar")
SUB = os.path.join(DIR, "sub")
MIN_SHARE = 0.5                  # full-text match: top company must hold half the hits
CLOSE_ET = "16:00"
_last = [0.0]


def get(url: str, params: dict | None = None) -> requests.Response:
    for attempt in range(5):
        wait = 0.13 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            r = requests.get(url, params=params, headers={"User-Agent": _ua()}, timeout=60)
        except requests.RequestException:            # dropped connection: back off and retry
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (429, 500, 502, 503):
            time.sleep(2 ** attempt)
            continue
        return r
    raise RuntimeError(f"giving up: {url} {params}")


# ---- mapping ---------------------------------------------------------------------------------------

def universe_entities() -> pd.DataFrame:
    u = pd.read_parquet(os.path.join(fetch.OUT, "universe_monthly.parquet"), columns=["month", "entity_id", "symbol"])
    u = u[(u["month"] >= "2022-07-01") & (u["month"] <= "2026-09-01")]
    return u.groupby("entity_id").agg(symbol=("symbol", "last"), first=("month", "min"), last=("month", "max")).reset_index()


_CACHE = os.path.join(DIR, "fts_cache.jsonl")
_cache: dict | None = None


def fts_candidates(query: str, forms: str, start="2021-01-01", end="2026-09-30") -> collections.Counter:
    """Companies named in full-text search hits for `query`, cached on disk so a rerun resumes."""
    global _cache
    if _cache is None:
        _cache = {}
        if os.path.exists(_CACHE):
            for line in open(_CACHE):
                k, v = json.loads(line)
                _cache[k] = v
    key = f"{query}|{forms}"
    if key in _cache:
        return collections.Counter({int(a): b for a, b in _cache[key].items()})
    c = _fts(query, forms, start, end)
    _cache[key] = c
    with open(_CACHE, "a") as f:
        f.write(json.dumps([key, c]) + "\n")
    return c


def _fts(query, forms, start, end) -> collections.Counter:
    r = get("https://efts.sec.gov/LATEST/search-index",
            {"q": f'"{query}"', "forms": forms, "dateRange": "custom", "startdt": start, "enddt": end})
    if r.status_code != 200:
        return collections.Counter()
    hits = r.json().get("hits", {}).get("hits", [])
    c = collections.Counter()
    for h in hits:
        for n in h["_source"].get("display_names", []):
            if "(CIK " in n:
                c[int(n.split("(CIK ")[1].rstrip(")"))] += 1
    return c


def pick(c: collections.Counter) -> tuple[int | None, float]:
    if not c:
        return None, 0.0
    cik, n = c.most_common(1)[0]
    return cik, n / sum(c.values())


def cmd_map():
    os.makedirs(DIR, exist_ok=True)
    ents = universe_entities()
    tk = get("https://www.sec.gov/files/company_tickers.json").json()
    current = {v["ticker"].upper(): int(v["cik_str"]) for v in tk.values()}
    ca = pd.read_parquet(os.path.join(fetch.OUT, "corporate_actions.parquet"))
    cusip = {}
    for sc, cc in [("acquiree_symbol", "acquiree_cusip"), ("symbol", "cusip"), ("old_symbol", "old_cusip")]:
        if sc in ca and cc in ca:
            for s, c in ca[[sc, cc]].dropna().itertuples(index=False):
                cusip.setdefault(s, c)
    rows = []
    for e in ents.itertuples():
        sym = e.symbol.replace(".", "-")
        row = {"entity_id": e.entity_id, "symbol": e.symbol, "first": e.first, "last": e.last,
               "cik_ticker": current.get(sym), "cik_fts": None, "fts_share": 0.0, "cik_cusip": None}
        if row["cik_ticker"] is None or e.last < "2026-09-01":
            row["cik_fts"], row["fts_share"] = pick(fts_candidates(e.symbol, "10-K,10-Q"))
            if e.symbol in cusip:
                row["cik_cusip"] = pick(fts_candidates(cusip[e.symbol], "SC 13G,SC 13G/A,SC 13D"))[0]
        rows.append(row)
    m = pd.DataFrame(rows)
    m.to_csv(os.path.join(DIR, "cik_candidates.csv"), index=False)
    print(m.notna().mean())


def resolve(m: pd.DataFrame, filed: dict) -> pd.DataFrame:
    """Choose one CIK per entity. A candidate must have filed a 10-K or 10-Q during the entity's
    universe life (this rejects tickers reused by a later company)."""
    def alive(cik, first, last):
        d = filed.get(int(cik)) if pd.notna(cik) else None
        if not d:
            return False
        lo = pd.Timestamp(first) - pd.DateOffset(months=6)
        hi = pd.Timestamp(last) + pd.DateOffset(months=6)
        return any(lo <= pd.Timestamp(x) <= hi for x in d)

    out = []
    for r in m.itertuples():
        cik, how = None, "unmatched"
        if pd.notna(r.cik_ticker) and alive(r.cik_ticker, r.first, r.last):
            cik, how = int(r.cik_ticker), "ticker"
        elif pd.notna(r.cik_fts) and r.fts_share >= MIN_SHARE and alive(r.cik_fts, r.first, r.last):
            cik, how = int(r.cik_fts), "fulltext"
            if pd.notna(r.cik_cusip) and int(r.cik_cusip) != cik:
                cik, how = None, "conflict"
        elif pd.notna(r.cik_cusip) and alive(r.cik_cusip, r.first, r.last):
            cik, how = int(r.cik_cusip), "cusip"
        out.append({"entity_id": r.entity_id, "cik": cik, "method": how})
    return m[["entity_id", "symbol", "first", "last"]].merge(pd.DataFrame(out), on="entity_id")


# ---- filings ---------------------------------------------------------------------------------------

def cmd_fetch():
    os.makedirs(SUB, exist_ok=True)
    m = pd.read_csv(os.path.join(DIR, "cik_candidates.csv"))
    ciks = set()
    for c in ["cik_ticker", "cik_fts", "cik_cusip"]:
        ciks |= set(m[c].dropna().astype(int))
    for i, cik in enumerate(sorted(ciks)):
        path = os.path.join(SUB, f"{cik}.json")
        if os.path.exists(path):
            continue
        r = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if r.status_code != 200:
            continue
        js = r.json()
        pages = [js["filings"]["recent"]]
        for f in js["filings"].get("files", []):
            if f.get("filingTo", "") >= "2021-07-01":
                p = get(f"https://data.sec.gov/submissions/{f['name']}")
                if p.status_code == 200:
                    pages.append(p.json())
        keep = ["form", "items", "filingDate", "acceptanceDateTime"]
        flat = {k: sum((pg.get(k, []) for pg in pages), []) for k in keep}
        json.dump({"cik": cik, "name": js.get("name"), "filings": flat}, open(path, "w"))
        if i % 200 == 0:
            print(i, len(ciks), flush=True)


def load_filings() -> pd.DataFrame:
    rows = []
    for f in os.listdir(SUB):
        js = json.load(open(os.path.join(SUB, f)))
        d = pd.DataFrame(js["filings"])
        d["cik"] = js["cik"]
        rows.append(d)
    d = pd.concat(rows, ignore_index=True)
    return d[d["filingDate"] >= "2021-07-01"]


def effective_session(accept_utc: pd.Series, cal: pd.Index) -> pd.Series:
    """Session at which the market could first react: the acceptance day if before 16:00 New York
    time and a trading day, else the next trading day."""
    t = pd.to_datetime(accept_utc, utc=True).dt.tz_convert("America/New_York")
    day = t.dt.strftime("%Y-%m-%d")
    after = t.dt.strftime("%H:%M") >= CLOSE_ET
    pos = np.searchsorted(cal, day.to_numpy())                          # first session >= day
    is_session = (pos < len(cal)) & (cal[np.minimum(pos, len(cal) - 1)] == day.to_numpy())
    pos = np.where(is_session & after.to_numpy(), pos + 1, pos)
    return pd.Series(np.where(pos < len(cal), pos, -1), index=accept_utc.index)


def cmd_build():
    from fr.clean import calendar
    cal = calendar()
    d = load_filings()
    filed = d[d["form"].isin(["10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F"])].groupby("cik")["filingDate"].apply(list).to_dict()
    m = resolve(pd.read_csv(os.path.join(DIR, "cik_candidates.csv")), filed)
    m.to_csv(os.path.join(DIR, "cik_map.csv"), index=False)
    e = d[d["form"].isin(["8-K", "8-K/A"]) & d["items"].fillna("").str.contains("2.02", regex=False)].copy()
    e = e[e["form"] == "8-K"]                                           # amendments repeat the original
    e["session"] = effective_session(e["acceptanceDateTime"], cal)
    e = e[e["session"] >= 0]
    e["date"] = cal[e["session"].to_numpy()]
    e = holdout.drop_locked(e, "date", warmup=True)
    e = e[e["date"] <= "2026-09-30"]
    ev = m.dropna(subset=["cik"]).astype({"cik": int}).merge(e[["cik", "session", "date", "acceptanceDateTime"]], on="cik")
    ev = ev.drop_duplicates(["entity_id", "session"])
    ev.to_parquet(os.path.join(DIR, "earnings.parquet"), index=False)
    print(m["method"].value_counts().to_dict(), len(ev))


if __name__ == "__main__":
    import sys
    {"map": cmd_map, "fetch": cmd_fetch, "build": cmd_build}[sys.argv[1]]()
