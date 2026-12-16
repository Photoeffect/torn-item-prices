#!/usr/bin/env python3
"""Hourly Torn item price collector (runs in GitHub Actions, stdlib only).

Sources
  * weav3r.dev/api/marketplace   - keyless; Torn market value + cheapest bazaar for every item (1 call)
  * api.torn.com/v2/market/{id}/itemmarket - optional, needs TORN_API_KEY (Public access is enough);
    cheapest item market listings for each watchlist item (1 call per item)

Output (in --out dir)
  hourly.json      watchlist items, last 14 days, one row per run
  daily.json       watchlist items, last 400 days, one row per UTC day
  daily-all.json   every item, last 400 days: market value and cheapest bazaar (archive for research)
  meta.json        last run time and status
"""
import argparse, json, os, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

UA = "torn-item-prices-collector/1.0"
HOURLY_DAYS, DAILY_DAYS = 14, 400
HOURLY_FIELDS = ["ts", "mv", "imLow", "imQty", "bzLow", "bzCount"]
DAILY_FIELDS = ["date", "mv", "imLow", "imMin", "bzMin"]  # mv/imLow = last seen that day, *Min = lowest seen that day


def get_json(url, headers=None, tries=3):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt == tries - 1:
                raise
            print(f"retry {url.split('?')[0]}: {e}", file=sys.stderr)
            time.sleep(3 * (attempt + 1))


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def fetch_weav3r():
    d = get_json("https://weav3r.dev/api/marketplace")
    out = {}
    for it in d.get("items", []):
        iid = it.get("item_id")
        if iid is None or iid <= 0:
            continue
        out[str(iid)] = {
            "mv": it.get("market_price") or None,
            "bzLow": it.get("lowest_price"),
            "bzCount": it.get("total_bazaars") or 0,
        }
    return out


def fetch_itemmarket(iid, key):
    """Return (lowest price, units listed within 2% of lowest) or (None, None)."""
    d = get_json(f"https://api.torn.com/v2/market/{iid}/itemmarket?limit=20",
                 headers={"Authorization": f"ApiKey {key}"})
    if "error" in d:
        raise RuntimeError(f"Torn API error {d['error']}")
    listings = (d.get("itemmarket") or {}).get("listings") or []
    prices = [(l.get("price"), l.get("amount") or 1) for l in listings if l.get("price")]
    if not prices:
        return None, None
    low = min(p for p, _ in prices)
    qty = sum(a for p, a in prices if p <= low * 1.02)
    return low, qty


def nmin(a, b):
    vals = [v for v in (a, b) if v is not None]
    return min(vals) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    now = int(time.time())
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    watch = list(load(a.watchlist, {}).get("items", {}).keys())
    key = os.environ.get("TORN_API_KEY", "").strip()
    status = {"ts": now, "weav3r": "ok", "torn": "no key" if not key else "ok", "errors": []}

    try:
        w = fetch_weav3r()
    except Exception as e:  # keep going with Torn data only
        w = {}
        status["weav3r"] = f"failed: {e}"

    im = {}
    if key:
        for iid in watch:
            try:
                im[iid] = fetch_itemmarket(iid, key)
            except Exception as e:
                status["errors"].append(f"{iid}: {e}")
                if "error" in str(e) and ("code': 2" in str(e) or "code': 13" in str(e)):
                    status["torn"] = "key rejected"
                    break  # invalid key: stop, Torn bans IPs that keep using bad keys
            time.sleep(0.7)  # ~85 calls/min max, well under Torn's 100/min

    # hourly (watchlist)
    hourly = load(os.path.join(a.out, "hourly.json"), {"fields": HOURLY_FIELDS, "items": {}})
    cutoff = now - HOURLY_DAYS * 86400
    for iid in watch:
        ww = w.get(iid, {})
        low, qty = im.get(iid, (None, None))
        row = [now, ww.get("mv"), low, qty, ww.get("bzLow"), ww.get("bzCount")]
        if all(v is None for v in row[1:5]):
            continue
        rows = [r for r in hourly["items"].get(iid, []) if r[0] >= cutoff]
        rows.append(row)
        hourly["items"][iid] = rows
    hourly["items"] = {k: v for k, v in hourly["items"].items() if k in watch}
    hourly["updated"] = now
    save(os.path.join(a.out, "hourly.json"), hourly)

    # daily (watchlist)
    daily = load(os.path.join(a.out, "daily.json"), {"fields": DAILY_FIELDS, "items": {}})
    for iid in watch:
        ww = w.get(iid, {})
        low, _ = im.get(iid, (None, None))
        rows = daily["items"].setdefault(iid, [])
        if rows and rows[-1][0] == today:
            r = rows[-1]
            rows[-1] = [today, ww.get("mv") or r[1], low or r[2], nmin(r[3], low), nmin(r[4], ww.get("bzLow"))]
        elif ww.get("mv") or low:
            rows.append([today, ww.get("mv"), low, low, ww.get("bzLow")])
        daily["items"][iid] = rows[-DAILY_DAYS:]
    daily["updated"] = now
    save(os.path.join(a.out, "daily.json"), daily)

    # daily archive (all items, columnar)
    arch = load(os.path.join(a.out, "daily-all.json"), {"dates": [], "mv": {}, "bzMin": {}})
    if w:
        if not arch["dates"] or arch["dates"][-1] != today:
            arch["dates"].append(today)
            for col in ("mv", "bzMin"):
                for k in arch[col]:
                    arch[col][k].append(None)
        n = len(arch["dates"])
        for iid, ww in w.items():
            for col, val in (("mv", ww["mv"]), ("bzMin", ww["bzLow"])):
                series = arch[col].setdefault(iid, [None] * n)
                series.extend([None] * (n - len(series)))
                series[-1] = val if col == "mv" else nmin(series[-1], val)
        if n > DAILY_DAYS:
            drop = n - DAILY_DAYS
            arch["dates"] = arch["dates"][drop:]
            for col in ("mv", "bzMin"):
                for k in arch[col]:
                    arch[col][k] = arch[col][k][drop:]
        save(os.path.join(a.out, "daily-all.json"), arch)

    status["items_weav3r"] = len(w)
    status["items_torn"] = sum(1 for v in im.values() if v[0])
    status["errors"] = status["errors"][:10]
    save(os.path.join(a.out, "meta.json"), status)
    print(json.dumps(status))
    if not w and not any(v[0] for v in im.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
