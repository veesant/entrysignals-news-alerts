"""GlobeNewswire collector: read the newest releases from the search page below and store
each one (time, company, title, tickers) in the Supabase table `news_wire`.
A release already stored is skipped, so `first_seen_at` keeps the time we first saw it."""
import hashlib
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from supabase import create_client

URL = "https://www.globenewswire.com/en/search/industry/Biotechnology,Chemicals,Computer%2520Hardware,Computer%2520Services,Pharmaceuticals%2520&%2520Biotechnology,Software%2520&%2520Computer%2520Services/lang/en/exchange/Nasdaq,NYSE?pageSize=100"
TABLE = "news_wire"
SOURCE = "globenewswire"
ET = ZoneInfo("America/New_York")

TIME_RE = re.compile(r"([A-Z][a-z]{2,8} \d{1,2}, \d{4} \d{2}:\d{2}) ET")
COMPANY_RE = re.compile(r"\|\s*Source:\s*(.+?)\s*$")
# US listings only: "(Nasdaq: DNTH)", "(NASDAQ: FATE)", "(NYSE: AERO & BMV: AERO)",
# "(Euronext: NANO - NASDAQ: NBTX - ...)", "(TSX:DSG) (Nasdaq:DSGX)"
TICKER_RE = re.compile(r"\b(?:NASDAQ|Nasdaq|NYSE American|NYSE|NYSEAMERICAN|AMEX)\s*:\s*([A-Z][A-Z.]{0,5})\b")


def clean(text):
    return " ".join(text.split())


def release_id(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def container_of(link):
    """The smallest parent that holds this release's time line and title."""
    node = link
    for _ in range(6):
        if not node.parent:
            break
        node = node.parent
        if TIME_RE.search(node.get_text(" ", strip=True)):
            return node
    return link.parent or link


def scrape():
    r = requests.get(URL, headers={"User-Agent": "Mozilla/5.0 stock-news-monitor/1.0"}, timeout=30)
    print(f"GET {r.status_code}, {len(r.content)} bytes")
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    rows, seen = [], set()
    for link in soup.find_all("a", href=True):
        href = link["href"]
        title = clean(link.get_text(" ", strip=True))
        if "/news-release/" not in href or not title:
            continue
        url = href if href.startswith("http") else "https://www.globenewswire.com" + href
        if url in seen:
            continue
        seen.add(url)

        text = clean(container_of(link).get_text(" ", strip=True))
        t = TIME_RE.search(text)
        published = (datetime.strptime(t.group(1), "%B %d, %Y %H:%M").replace(tzinfo=ET)
                     if t else None)
        head = text.split(title)[0] if title in text else ""
        company = COMPANY_RE.search(head)
        tickers = sorted({m.rstrip(".") for m in TICKER_RE.findall(text)})

        rows.append({
            "id": release_id(url),
            "source": SOURCE,
            "published_at": published.isoformat() if published else None,
            "company": company.group(1) if company else None,
            "title": title,
            "tickers": tickers,
            "url": url,
        })
    return rows


def main():
    rows = scrape()
    print(f"releases on page: {len(rows)} | with a US ticker: {sum(1 for r in rows if r['tickers'])}")
    if not rows:
        return
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    # ignore_duplicates: a release already stored keeps its first_seen_at
    sb.table(TABLE).upsert(rows, on_conflict="id", ignore_duplicates=True).execute()
    for r in rows[:10]:
        print(f"  {r['published_at']} | {','.join(r['tickers']) or '-':10} | {r['title'][:80]}")
    print("done")


if __name__ == "__main__":
    main()
