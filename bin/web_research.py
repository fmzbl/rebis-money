#!/usr/bin/env python3
"""Fetch and persist current public-web research for one market hypothesis."""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import knowledge


def fetch(url):
    previous, delay, attempt = 1, 1, 0
    request = urllib.request.Request(url, headers={"User-Agent": "rebis-money-research/1.0"})
    while True:
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in (408, 425, 429) and not 500 <= error.code < 600:
                raise
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError) as error:
            reason = str(error)
        attempt += 1
        print(f"web unavailable ({reason}); recovery attempt {attempt} in {delay}s",
              file=sys.stderr, flush=True)
        time.sleep(delay)
        previous, delay = delay, min(60, previous + delay)


def search(symbol):
    query = f"{symbol} crypto perpetual funding open interest market news"
    url = "https://www.google.com/search?output=rss&q=" + urllib.parse.quote(query)
    root = ET.fromstring(fetch(url))
    rows = []
    for item in root.findall(".//item")[:10]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        summary = (item.findtext("description") or "").strip()
        if link and title:
            rows.append({"title": title, "url": link, "summary": summary})
    return query, rows


def main(argv):
    symbol = argv[0] if argv else "BTC"
    query, rows = search(symbol)
    fetched_at = time.time()
    with knowledge.connect() as db:
        for row in rows:
            db.execute("""
              INSERT INTO web_research(fetched_at,symbol,query,url,title,summary)
              VALUES(?,?,?,?,?,?) ON CONFLICT(symbol,url) DO UPDATE SET
                fetched_at=excluded.fetched_at, query=excluded.query,
                title=excluded.title, summary=excluded.summary
            """, (fetched_at, symbol, query, row["url"], row["title"], row["summary"]))
    payload = {"symbol": symbol, "query": query, "fetched_at": fetched_at,
               "sources": rows}
    target = Path("state/research") / f"{symbol}-{int(fetched_at)}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n")
    print(target)
    print(json.dumps(payload))


if __name__ == "__main__":
    main(sys.argv[1:])
