"""Pull DFW reservoir levels (TWDB) and river flows (USGS), run the water balance,
and write data/snapshot.json for the web page.

Usage:  python scripts/fetch.py
"""
from __future__ import annotations

import calendar
import csv
import io
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "system.json"
DATA = ROOT / "data"
CACHE = DATA / "cache"

TWDB_URL = "https://www.waterdatafortexas.org/reservoirs/individual/{slug}-30day.csv"
USGS_URL = ("https://waterservices.usgs.gov/nwis/dv/?format=json&sites={sites}"
            "&parameterCd=00060&statCd=00003&period=P35D&siteStatus=all")
UA = "dfw-reservoir-watch/1.0 (personal dashboard)"

CFS_TO_AFD = 1.98347        # 1 cubic foot per second for a day = 1.98347 acre-feet
MGD_TO_AFD = 3.06889        # 1 million gallons per day = 3.06889 acre-feet per day
WINDOW = 7                  # days averaged for the balance


def get(url: str, timeout: int = 60, tries: int = 3) -> str:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # network hiccup: back off and retry
            last = e
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"{url}: {last}")


def fetch_reservoir(slug: str) -> tuple[list[dict], str, float | None]:
    """Return 30 daily rows for one reservoir. Falls back to the last good copy."""
    cache = CACHE / f"{slug}.csv"
    try:
        text = get(TWDB_URL.format(slug=slug))
        cache.write_text(text, encoding="utf-8")
        status = "live"
    except Exception as e:
        if not cache.exists():
            return [], f"error: {e}", None
        text, status = cache.read_text(encoding="utf-8"), "cached"
    # Full (conservation) pool elevation is stated in the file header, e.g. "#     322.0 feet above NGVD29"
    m = re.search(r"Conservation pool elevation\(s\) used:\s*\n#\s*([\d.]+)", text)
    pool = float(m.group(1)) if m else None
    body = "\n".join(l for l in text.splitlines() if l and not l.startswith("#"))
    rows = []
    for r in csv.DictReader(io.StringIO(body)):
        try:
            rows.append({
                "date": r["date"],
                "level": float(r["water_level"]),
                "area": float(r["surface_area"]),
                "storage": float(r["reservoir_storage"]),
                "cons": float(r["conservation_storage"]),
                "pct": float(r["percent_full"]),
                "capacity": float(r["conservation_capacity"]),
                "dead": float(r["dead_pool_capacity"]),
            })
        except (KeyError, ValueError):
            continue  # TWDB leaves blanks on days with no reading
    return rows, status, pool


def fetch_gages(sites: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    cache = CACHE / "usgs.json"
    try:
        raw = get(USGS_URL.format(sites=",".join(sorted(sites))), timeout=90)
        cache.write_text(raw, encoding="utf-8")
    except Exception:
        if not cache.exists():
            return out
        raw = cache.read_text(encoding="utf-8")
    for ts in json.loads(raw)["value"]["timeSeries"]:
        site = ts["sourceInfo"]["siteCode"][0]["value"]
        vals = []
        for v in ts["values"][0]["value"]:
            try:
                q = float(v["value"])
            except ValueError:
                continue
            if q >= 0:  # USGS uses -999999 for missing
                vals.append([v["dateTime"][:10], q])
        out[site] = {"name": ts["sourceInfo"]["siteName"], "series": vals}
    for s in out.values():
        ser = s["series"]
        s["latest"] = ser[-1][1] if ser else None
        s["latestDate"] = ser[-1][0] if ser else None
        tail = [q for _, q in ser[-WINDOW:]]
        s["avg7"] = sum(tail) / len(tail) if tail else None
    return out


IV_URL = "https://waterservices.usgs.gov/nwis/iv/?format=json&sites={sites}&parameterCd=00060&period=PT12H&siteStatus=all"


def fetch_now(sites: list[str]) -> dict[str, dict]:
    """Most recent 15-minute flow reading per gauge (provisional USGS data), with its time."""
    try:
        raw = json.loads(get(IV_URL.format(sites=",".join(sorted(sites))), timeout=90))
    except Exception as e:
        print(f"latest readings unavailable: {e}")
        return {}
    out = {}
    for ts in raw["value"]["timeSeries"]:
        site = ts["sourceInfo"]["siteCode"][0]["value"]
        for v in reversed(ts["values"][0]["value"]):
            try:
                q = float(v["value"])
            except ValueError:
                continue
            if q >= 0:
                out[site] = {"cfs": q, "time": v["dateTime"]}
                break
    return out


STAT_URL = ("https://waterservices.usgs.gov/nwis/stat/?format=rdb&sites={sites}"
            "&statReportType=daily&statTypeCd=median,p25,p75&parameterCd=00060")


def fetch_normals(sites: list[str], day: date) -> dict[str, dict]:
    """Long-term 25th/50th/75th percentile flow for this calendar day, per site.
    The statistics change once a day, so they are cached by date."""
    cache = CACHE / f"normals-{day.isoformat()}.json"
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    tried = set(saved.pop("_tried", [])) | set(saved)
    todo = [s for s in sites if s not in tried]   # only gauges not looked up yet today
    out: dict[str, dict] = {}
    for i in range(0, len(todo), 10):  # the stat service takes small batches best
        try:
            text = get(STAT_URL.format(sites=",".join(todo[i:i + 10])), timeout=90)
        except Exception:
            continue
        rows = [l.split("\t") for l in text.splitlines() if l and not l.startswith("#")]
        if len(rows) < 3:
            continue
        head = rows[0]
        col = {k: head.index(k) for k in ("site_no", "month_nu", "day_nu", "count_nu", "p25_va", "p50_va", "p75_va")}
        for r in rows[2:]:
            try:
                if int(r[col["month_nu"]]) != day.month or int(r[col["day_nu"]]) != day.day:
                    continue
                site, n = r[col["site_no"]], int(r[col["count_nu"]])
                if site in out and out[site]["years"] >= n:
                    continue  # keep the longest record when a site has several series
                out[site] = {"p25": float(r[col["p25_va"]]), "p50": float(r[col["p50_va"]]),
                             "p75": float(r[col["p75_va"]]), "years": n}
            except (ValueError, IndexError):
                continue
    if todo:
        merged = {**saved, **out, "_tried": sorted(tried | set(todo))}
        cache.write_text(json.dumps(merged), encoding="utf-8")
    return {**saved, **out}


def gage_sum(terms, gages):
    """Sum of signed 7-day mean flows (cfs). Returns (total, parts, missing)."""
    total, parts, missing = 0.0, [], []
    for site, sign in terms:
        g = gages.get(site)
        if not g or g.get("avg7") is None:
            missing.append(site)
            continue
        total += sign * g["avg7"]
        parts.append({"site": site, "name": g["name"], "sign": sign, "cfs": round(g["avg7"], 1)})
    return total, parts, missing


def main() -> int:
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    DATA.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True)
    today = date.today()
    month = today.month - 1
    season = cfg["seasonal"][month]
    evap_ft_day = cfg["evapInchesPerMonth"][month] / 12 / calendar.monthrange(today.year, today.month)[1]

    res_ids = [r["id"] for r in cfg["reservoirs"]]
    with ThreadPoolExecutor(max_workers=6) as pool:
        fetched = dict(zip(res_ids, pool.map(fetch_reservoir, res_ids)))

    sites = set(cfg["keyGages"])
    for r in cfg["reservoirs"]:
        sites.update(s for s, _ in r["in"] + r["out"])
    for rv in cfg["rivers"]:
        sites.update(p[3] for p in rv["points"] if p[0] == "pt" and p[3])
    gages = fetch_gages(sorted(sites))
    now = fetch_now(sorted(gages))
    for site, n in now.items():
        if site in gages:
            gages[site]["now"] = n
    normals = fetch_normals(sorted(gages), today)
    for site, g in gages.items():
        n = normals.get(site)
        if n:
            g["normal"] = n
            g["pctNormal"] = round(100 * g["avg7"] / n["p50"]) if g.get("avg7") is not None and n["p50"] > 0 else None

    # Modeled draws: customer demand (seasonally adjusted) split across sources.
    draws: dict[str, list] = {rid: [] for rid in res_ids}
    customers = []
    for c in cfg["customers"]:
        mgd = c["avgMgd"] * season
        customers.append({**c, "mgdNow": round(mgd, 1)})
        for src, share in c["sources"]:
            if src in draws:
                draws[src].append({"to": c["name"], "mgd": round(mgd * share, 1), "basis": c.get("basis")})
    t_out: dict[str, list] = {rid: [] for rid in res_ids}
    t_in: dict[str, list] = {rid: [] for rid in res_ids}
    for t in cfg["transfers"]:
        if t["from"] in t_out:
            t_out[t["from"]].append({"to": t["to"], "name": t["name"], "mgd": t["avgMgd"], "basis": t.get("basis")})
        if t["to"] in t_in:
            t_in[t["to"]].append({"from": t["from"], "name": t["name"], "mgd": t["avgMgd"], "basis": t.get("basis")})

    reservoirs = []
    for r in cfg["reservoirs"]:
        rows, status, pool = fetched[r["id"]]
        item = {k: r[k] for k in ("id", "name", "owner", "lat", "lon", "rights")}
        item["label"] = r.get("label", "below")
        item["excludeFromTotals"] = r.get("excludeFromTotals", False)
        item["status"] = status
        item["fullPool"] = pool
        if not rows:
            reservoirs.append(item)
            continue
        last = rows[-1]
        item.update({
            "date": last["date"], "level": last["level"], "area": last["area"],
            "pct": last["pct"], "cons": last["cons"], "capacity": last["capacity"],
            "flood": max(0.0, last["storage"] - last["dead"] - last["capacity"]),
            "series": [[x["date"], x["level"], x["pct"], x["cons"]] for x in rows],
        })
        first = rows[0]
        item["chg30ft"] = round(last["level"] - first["level"], 2)
        item["chg30pct"] = round(last["pct"] - first["pct"], 1)

        # ---- water balance over the last WINDOW days (acre-feet per day) ----
        k = min(WINDOW, len(rows) - 1)
        if k >= 1:
            ds = (rows[-1]["storage"] - rows[-1 - k]["storage"]) / k
            area = sum(x["area"] for x in rows[-1 - k:]) / (k + 1)
            q_in, in_parts, in_miss = gage_sum(r["in"], gages)
            q_out, out_parts, out_miss = gage_sum(r["out"], gages)
            evap = area * evap_ft_day
            draw_mgd = sum(d["mgd"] for d in draws[r["id"]])
            tout_mgd = sum(t["mgd"] for t in t_out[r["id"]])
            tin_mgd = sum(t["mgd"] for t in t_in[r["id"]])
            explained = (q_in - q_out) * CFS_TO_AFD - evap - (draw_mgd + tout_mgd - tin_mgd) * MGD_TO_AFD
            item["balance"] = {
                "days": k,
                "dS": round(ds, 1),
                "gagedIn": round(q_in * CFS_TO_AFD, 1), "inParts": in_parts, "inMissing": in_miss,
                "gagedOut": round(q_out * CFS_TO_AFD, 1), "outParts": out_parts, "outMissing": out_miss,
                "evap": round(evap, 1),
                "draws": draws[r["id"]], "drawAfd": round(draw_mgd * MGD_TO_AFD, 1),
                "transfersOut": t_out[r["id"]], "transfersIn": t_in[r["id"]],
                "transferNetAfd": round((tin_mgd - tout_mgd) * MGD_TO_AFD, 1),
                "residual": round(ds - explained, 1),
                "netDrawMgd": round(draw_mgd + tout_mgd - tin_mgd, 1),
            }
            # Runway: days until empty if the observed 7-day trend held, capped for display.
            item["runwayDays"] = round(last["cons"] / -ds) if ds < -1 else None
        reservoirs.append(item)

    def total(filter_fn):
        sel = [r for r in reservoirs if "cons" in r and not r["excludeFromTotals"] and filter_fn(r)]
        cons = sum(r["cons"] for r in sel)
        cap = sum(r["capacity"] for r in sel)
        cons30 = sum(r["series"][0][3] for r in sel)
        return {"cons": round(cons), "capacity": round(cap), "pct": round(100 * cons / cap, 1) if cap else None,
                "chg30pct": round(100 * (cons - cons30) / cap, 1) if cap else None, "count": len(sel)}

    owners = {}
    for oid, o in cfg["owners"].items():
        demand = sum(c["mgdNow"] for c in customers if c["owner"] == oid)
        owners[oid] = {**o, **total(lambda r, oid=oid: r["owner"] == oid), "demandMgd": round(demand, 1)}
    region = total(lambda r: True)
    region["demandMgd"] = round(sum(c["mgdNow"] for c in customers), 1)

    snapshot = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "month": today.strftime("%B"), "seasonalFactor": season, "evapFtPerDay": round(evap_ft_day, 4),
        "window": WINDOW, "region": region, "owners": owners,
        "reservoirs": reservoirs, "customers": customers, "transfers": cfg["transfers"],
        "extraNodes": cfg["extraNodes"], "rivers": cfg["rivers"], "keyGages": cfg["keyGages"],
        "gages": {s: {k: v for k, v in g.items()} for s, g in gages.items()},
    }
    tmp = DATA / "snapshot.json.tmp"
    tmp.write_text(json.dumps(snapshot, separators=(",", ":")), encoding="utf-8")
    tmp.replace(DATA / "snapshot.json")
    bad = [r["id"] for r in reservoirs if r["status"] != "live"]
    print(f"snapshot written: {len(reservoirs)} reservoirs, {len(gages)} gages; not live: {bad or 'none'}")
    write_health(reservoirs, gages, today)
    return 0


def write_health(reservoirs, gages, today) -> None:
    """Record anything that would leave the page showing old or missing data. The page still publishes;
    the workflow's last step reads this file and fails the run (GitHub then emails the owner) if problems is not empty."""
    problems = []
    for r in reservoirs:
        if r["status"] != "live":
            problems.append(f"{r['name']}: lake level not fetched this run ({r['status']})")
        elif r.get("date") and (today - date.fromisoformat(r["date"])).days > 3:
            problems.append(f"{r['name']}: newest lake level is from {r['date']}")
    stale = [s for s, g in gages.items() if not g.get("latestDate") or (today - date.fromisoformat(g["latestDate"])).days > 3]
    if len(stale) > len(gages) // 4:
        problems.append(f"{len(stale)} of {len(gages)} river gauges have no daily value in 3 days")
    if not any("now" in g for g in gages.values()):
        problems.append("No latest (15-minute) gauge readings were returned")
    (DATA / "health.json").write_text(json.dumps({"checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                 "problems": problems}, indent=1), encoding="utf-8")
    print("health:", "OK" if not problems else f"{len(problems)} problem(s)")
    for pr in problems:
        print("  -", pr)


if __name__ == "__main__":
    sys.exit(main())
