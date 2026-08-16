#!/usr/bin/env python3
"""Durable market and experiment knowledge for the paper-research loop.

SQLite is used because the loop is meant to outlive processes and accumulate
evidence for years.  This module never places orders and stores no credentials.
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hyperliquid

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "state" / "knowledge.sqlite3"
UNIVERSE = ROOT / "state" / "market-universe.json"


def connect(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS markets (
          symbol TEXT PRIMARY KEY, active INTEGER NOT NULL, sz_decimals INTEGER,
          max_leverage INTEGER, mark_price REAL, funding REAL,
          open_interest REAL, day_volume REAL, first_seen REAL NOT NULL,
          last_seen REAL NOT NULL, raw_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS datasets (
          sha256 TEXT PRIMARY KEY, symbol TEXT NOT NULL, interval TEXT NOT NULL,
          bars INTEGER NOT NULL, last_bar_ms INTEGER, path TEXT NOT NULL,
          created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS experiments (
          id INTEGER PRIMARY KEY, created_at REAL NOT NULL, symbol TEXT NOT NULL,
          strategy TEXT NOT NULL, dataset_sha256 TEXT, fold INTEGER,
          annualized_return REAL, sharpe REAL, max_drawdown REAL,
          accepted INTEGER NOT NULL DEFAULT 0, details_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS experiment_symbol ON experiments(symbol);
        CREATE INDEX IF NOT EXISTS experiment_strategy ON experiments(strategy);
        CREATE TABLE IF NOT EXISTS web_research (
          id INTEGER PRIMARY KEY, fetched_at REAL NOT NULL, symbol TEXT NOT NULL,
          query TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
          summary TEXT NOT NULL, UNIQUE(symbol, url)
        );
    """)
    return db


def sync_payload(payload, db_path=DEFAULT_DB, now=None):
    """Persist one metaAndAssetCtxs response and return every active symbol."""
    if not isinstance(payload, list) or len(payload) != 2:
        raise ValueError("metaAndAssetCtxs must return [meta, contexts]")
    meta, contexts = payload
    universe = meta.get("universe", [])
    if len(contexts) != len(universe):
        raise ValueError("Hyperliquid metadata/context lengths differ")
    now = time.time() if now is None else now
    rows = []
    db = connect(db_path)
    with db:
        db.execute("UPDATE markets SET active=0")
        for asset, context in zip(universe, contexts):
            symbol = asset.get("name")
            if not symbol or asset.get("isDelisted", False):
                continue
            leverage = asset.get("maxLeverage")
            row = {
                "symbol": symbol, "sz_decimals": asset.get("szDecimals"),
                "max_leverage": leverage, "mark_price": context.get("markPx"),
                "funding": context.get("funding"),
                "open_interest": context.get("openInterest"),
                "day_volume": context.get("dayNtlVlm"),
            }
            db.execute("""
                INSERT INTO markets VALUES (?,1,?,?,?,?,?,?,?, ?,?)
                ON CONFLICT(symbol) DO UPDATE SET active=1,
                  sz_decimals=excluded.sz_decimals,
                  max_leverage=excluded.max_leverage,
                  mark_price=excluded.mark_price, funding=excluded.funding,
                  open_interest=excluded.open_interest,
                  day_volume=excluded.day_volume, last_seen=excluded.last_seen,
                  raw_json=excluded.raw_json
            """, (symbol, row["sz_decimals"], leverage, row["mark_price"],
                  row["funding"], row["open_interest"], row["day_volume"],
                  now, now, json.dumps({"asset": asset, "context": context}, sort_keys=True)))
            rows.append(row)
    db.close()
    def volume(item):
        return float(item["day_volume"] or 0)
    rows.sort(key=volume, reverse=True)
    return rows


def sync(db_path=DEFAULT_DB):
    rows = sync_payload(hyperliquid.meta_and_asset_contexts(), db_path)
    UNIVERSE.parent.mkdir(parents=True, exist_ok=True)
    UNIVERSE.write_text(json.dumps({"updated_at": time.time(), "markets": rows}, indent=2) + "\n")
    return rows


def register_dataset(path, db_path=DEFAULT_DB):
    path = Path(path).resolve()
    payload = json.loads(path.read_text())
    bars = payload.get("bars", [])
    with connect(db_path) as db:
        db.execute("INSERT OR REPLACE INTO datasets VALUES (?,?,?,?,?,?,?)",
                   (payload["sha256"], payload["coin"], payload["interval"], len(bars),
                    int(bars[-1]["t"]) if bars else None, str(path), time.time()))


def next_ticket(db_path=DEFAULT_DB):
    """Choose the least-tested active market; liquidity breaks ties."""
    with connect(db_path) as db:
        row = db.execute("""
          SELECT m.symbol FROM markets m
          LEFT JOIN experiments e ON e.symbol=m.symbol
          WHERE m.active=1 GROUP BY m.symbol
          ORDER BY COUNT(e.id), COALESCE(m.day_volume,0) DESC, m.symbol LIMIT 1
        """).fetchone()
    if row is None:
        raise SystemExit("market knowledge is empty; run sync-markets")
    return row[0]


def record_experiment(path, db_path=DEFAULT_DB):
    """Store a completed experiment receipt supplied as JSON."""
    receipt = json.loads(Path(path).read_text())
    return record_experiment_data(receipt, db_path)


def record_experiment_data(receipt, db_path=DEFAULT_DB):
    for required in ("symbol", "strategy"):
        if not receipt.get(required):
            raise ValueError(f"experiment receipt needs {required}")
    with connect(db_path) as db:
        cursor = db.execute("""
          INSERT INTO experiments
          (created_at,symbol,strategy,dataset_sha256,fold,annualized_return,
           sharpe,max_drawdown,accepted,details_json)
          VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (time.time(), receipt["symbol"], receipt["strategy"],
              receipt.get("dataset_sha256"), receipt.get("fold"),
              receipt.get("annualized_return"), receipt.get("sharpe"),
              receipt.get("max_drawdown"), int(bool(receipt.get("accepted"))),
              json.dumps(receipt, sort_keys=True)))
        return cursor.lastrowid


def register_research(path, db_path=DEFAULT_DB):
    """Persist a Kaos-native web research receipt and its citations."""
    receipt = json.loads(Path(path).read_text())
    symbol = receipt.get("symbol")
    query = receipt.get("query")
    sources = receipt.get("sources")
    if not symbol or not query or not isinstance(sources, list):
        raise ValueError("research needs symbol, query, and a sources list")
    fetched_at = float(receipt.get("fetched_at", time.time()))
    with connect(db_path) as db:
        for source in sources:
            if not all(source.get(key) for key in ("title", "url", "summary")):
                raise ValueError("each research source needs title, url, and summary")
            db.execute("""
              INSERT INTO web_research(fetched_at,symbol,query,url,title,summary)
              VALUES(?,?,?,?,?,?) ON CONFLICT(symbol,url) DO UPDATE SET
                fetched_at=excluded.fetched_at, query=excluded.query,
                title=excluded.title, summary=excluded.summary
            """, (fetched_at, symbol, query, source["url"], source["title"],
                  source["summary"]))


def accept_latest(symbol, db_path=DEFAULT_DB):
    """Mark the newest completed experiment for a symbol as promoted."""
    with connect(db_path) as db:
        row = db.execute("SELECT id FROM experiments WHERE symbol=? "
                         "ORDER BY created_at DESC, id DESC LIMIT 1", (symbol,)).fetchone()
        if row is None:
            raise ValueError(f"no completed experiment for {symbol}")
        db.execute("UPDATE experiments SET accepted=1 WHERE id=?", (row[0],))
        return row[0]


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("init", "sync-markets", "universe", "next-ticket", "register-dataset", "record-experiment", "register-research", "accept-latest"))
    parser.add_argument("value", nargs="?")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    args = parser.parse_args(argv)
    if args.command == "init":
        connect(args.db).close()
        print(args.db)
    elif args.command == "sync-markets":
        print(json.dumps(sync(args.db)))
    elif args.command == "universe":
        with connect(args.db) as db:
            print(json.dumps([row[0] for row in db.execute(
                "SELECT symbol FROM markets WHERE active=1 ORDER BY COALESCE(day_volume,0) DESC")]))
    elif args.command == "next-ticket":
        print(next_ticket(args.db))
    elif args.command == "register-dataset":
        if not args.value:
            parser.error("register-dataset requires a path")
        register_dataset(args.value, args.db)
        print(args.value)
    elif args.command == "record-experiment":
        if not args.value:
            parser.error("record-experiment requires a JSON receipt path")
        print(record_experiment(args.value, args.db))
    elif args.command == "register-research":
        if not args.value:
            parser.error("register-research requires a JSON receipt path")
        register_research(args.value, args.db)
        print(args.value)
    elif args.command == "accept-latest":
        if not args.value:
            parser.error("accept-latest requires a symbol")
        print(accept_latest(args.value, args.db))


if __name__ == "__main__":
    main(sys.argv[1:])
