"""US economic calendar (PHASE3C_PLAN.md §1b): FOMC decisions, CPI and jobs-report dates.

    python -m fr.econ        # parses saved pages in data/econ/ -> data/econ/calendar.csv

Primary sources: the Fed's FOMC calendar page; BLS news-release archives (release date in each
archived file name). Second sources: each FOMC decision's statement page on federalreserve.gov
(must exist), and the BLS published yearly release schedules. These releases are scheduled and
announced in advance, so knowing them at T isn't look-ahead. PCE and GDP dates weren't collected:
no Phase 3c test uses them.
"""
from __future__ import annotations

import os
import re

import pandas as pd
import requests

from fr import edgar, fetch

DIR = os.path.join(fetch.OUT, "econ")
START, END = "2022-07-01", "2026-09-30"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July",
                                      "August", "September", "October", "November", "December"], 1)}


def fomc_dates(html: str) -> list[str]:
    """Decision (second) day of each scheduled meeting; notation votes are not meetings."""
    out = []
    for y in range(2021, 2028):
        i = html.find(f"{y} FOMC Meetings")
        if i < 0:
            continue
        j = html.find("FOMC Meetings", i + 20)
        seg = html[i:j if j > 0 else len(html)]
        for mon, days in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', seg, re.S):
            if "notation" in days.lower() or "-" not in days:
                continue
            last_mon = mon.split("/")[-1].strip()
            last_day = int(re.match(r"\d+", days.split("-")[-1].strip()).group())
            m = MONTHS.get(last_mon) or next(v for k, v in MONTHS.items() if k.startswith(last_mon[:3]))
            out.append(f"{y}-{m:02d}-{last_day:02d}")
    return sorted(set(out))


def bls_archive_dates(html: str, prefix: str) -> list[str]:
    """Release dates from archive file names such as cpi_01152025.htm."""
    ds = re.findall(rf"/news\.release/archives/{prefix}_(\d{{2}})(\d{{2}})(\d{{4}})\.htm", html)
    return sorted({f"{y}-{m}-{d}" for m, d, y in ds})


def bls_schedule_dates(html: str, title: str) -> list[str]:
    out = set()
    for tr in html.split("<tr")[1:]:
        d = re.search(r"\w+, (\w+) (\d{1,2}), (\d{4})", tr)
        t = re.search(r"<strong>([^<]+)</strong>", tr)
        if d and t and t.group(1).strip() == title:
            m, day, y = d.groups()
            out.add(f"{y}-{MONTHS[m]:02d}-{int(day):02d}")
    return sorted(out)


def fed_statement_exists(day: str) -> bool:
    url = f"https://www.federalreserve.gov/newsevents/pressreleases/monetary{day.replace('-', '')}a.htm"
    return edgar.get(url).status_code == 200


def build() -> pd.DataFrame:
    rd = lambda f: open(os.path.join(DIR, f)).read()
    fomc = [d for d in fomc_dates(rd("fomc_current.html")) if START <= d <= END]
    cpi = [d for d in bls_archive_dates(rd("bls_cpi_archive.html"), "cpi") if START <= d <= END]
    jobs = [d for d in bls_archive_dates(rd("bls_empsit_archive.html"), "empsit") if START <= d <= END]
    sched = {"cpi": set(), "jobs": set()}
    for y in range(2022, 2027):
        h = rd(f"sched_{y}.html")
        sched["cpi"] |= set(bls_schedule_dates(h, "Consumer Price Index"))
        sched["jobs"] |= set(bls_schedule_dates(h, "Employment Situation"))
    rows = [{"date": d, "event": "fomc", "checked": fed_statement_exists(d)} for d in fomc]
    rows += [{"date": d, "event": "cpi", "checked": d in sched["cpi"]} for d in cpi]
    rows += [{"date": d, "event": "jobs", "checked": d in sched["jobs"]} for d in jobs]
    cal = pd.DataFrame(rows).sort_values(["date", "event"]).reset_index(drop=True)
    cal.to_csv(os.path.join(DIR, "calendar.csv"), index=False)
    return cal


if __name__ == "__main__":
    c = build()
    print(c.groupby("event").agg(n=("date", "size"), checked=("checked", "mean"), first=("date", "min"), last=("date", "max")))
    print(c[~c["checked"]])
