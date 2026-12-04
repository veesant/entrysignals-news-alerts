"""News collector: read GlobeNewswire's releases from TradingView's headline feed and store every
release that names a US-listed stock (NASDAQ / NYSE / AMEX) in the Supabase table `news_wire`.

One request per wire in WIRES (the latest 200 releases, ~13 hours of GlobeNewswire). A release
already stored is skipped, so `first_seen_at` keeps the time we first saw it."""
import json
import os
import urllib.request
from datetime import datetime, timezone

from supabase import create_client

FEED = "https://news-headlines.tradingview.com/v2/headlines?client=web&lang=en&streaming=true"
WIRES = ["globenewswire"]
US = ("NASDAQ", "NYSE", "AMEX")
TABLE = "news_wire"


def fetch(provider=None):
    url = FEED + (f"&provider={provider}" if provider else "")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 stock-news-monitor/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get("items") or []


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc)


def main():
    rows = {}
    for provider in WIRES:
        items = fetch(provider)
        times = [i["published"] for i in items if i.get("published")]
        # oldest item shows how far back this window reaches -- a gap if it is newer than the last run
        print(f"{provider or 'all':14} items {len(items):3} | "
              f"{utc(min(times)):%m-%d %H:%M} -> {utc(max(times)):%m-%d %H:%M} UTC" if times else
              f"{provider or 'all':14} items 0")
        for i in items:
            tickers = sorted({s["symbol"].split(":", 1)[1] for s in i.get("relatedSymbols") or []
                              if s.get("symbol", "").split(":", 1)[0] in US and ":" in s["symbol"]})
            if not tickers or not i.get("id") or not i.get("published"):
                continue
            rows[i["id"]] = {
                "id": i["id"],
                "source": i.get("provider"),
                "published_at": utc(i["published"]).isoformat(),
                "company": None,
                "title": i.get("title") or "",
                "tickers": tickers,
                "url": "https://www.tradingview.com" + (i.get("storyPath") or ""),
            }
    print(f"headlines with a US ticker: {len(rows)}")
    if not rows:
        return
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    sb.table(TABLE).upsert(list(rows.values()), on_conflict="id", ignore_duplicates=True).execute()
    for r in sorted(rows.values(), key=lambda r: r["published_at"], reverse=True)[:10]:
        print(f"  {r['published_at'][:16]} | {r['source']:14} | {','.join(r['tickers'])[:14]:14} | {r['title'][:70]}")
    print("done")


if __name__ == "__main__":
    main()
