#!/usr/bin/env python3
"""Hyperliquid, read-only.

Market data and account state. This file does not place orders — that is
bin/execute.py, deliberately separate, so that everything which merely *looks*
at the market can be run, rewritten and tested without any path to the money.

Standard library only: the system rewrites its own code, and a rewrite that can
add a dependency is a rewrite that can change what the program is allowed to
reach.

    python3 bin/hyperliquid.py candles BTC 1h 500
    python3 bin/hyperliquid.py account
    python3 bin/hyperliquid.py meta
"""

import json
import sys
import time
import urllib.error
import urllib.request

MAINNET = "https://api.hyperliquid.xyz/info"
TESTNET = "https://api.hyperliquid-testnet.xyz/info"

# Read-only endpoints are public and unauthenticated. Nothing here signs
# anything, which is why this file needs no key and must never be given one.
TIMEOUT = 20


def post(body, testnet=False):
    """A self-healing request to the public info endpoint."""
    url = TESTNET if testnet else MAINNET
    data = json.dumps(body).encode()
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    previous, delay = 1, 1
    attempt = 0
    while True:
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in (408, 425, 429) and not 500 <= error.code < 600:
                raise SystemExit(f"hyperliquid {error.code}: {error.read()[:200]!r}")
            reason = f"HTTP {error.code}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            reason = str(error)
        attempt += 1
        print(f"hyperliquid unavailable ({reason}); recovery attempt {attempt} in {delay}s",
              file=sys.stderr, flush=True)
        time.sleep(delay)
        previous, delay = delay, min(60, previous + delay)


def candles(coin, interval, count, testnet=False):
    """OHLCV bars, oldest first.

    The window is computed backwards from now, which means a backtest run twice
    on different days sees different data. That is correct for live operation
    and wrong for comparing two strategies, so the backtester pins its own
    window rather than calling this twice.
    """
    minutes = {
        "1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440,
    }.get(interval)
    if minutes is None:
        raise SystemExit(f"unknown interval {interval!r}")
    end = int(time.time() * 1000)
    start = end - count * minutes * 60_000
    return post(
        {
            "type": "candleSnapshot",
            "req": {"coin": coin, "interval": interval,
                    "startTime": start, "endTime": end},
        },
        testnet,
    )


def account(address, testnet=False):
    """Positions, margin and equity for one address."""
    return post({"type": "clearinghouseState", "user": address}, testnet)


def meta(testnet=False):
    """The tradable universe, with each instrument's leverage and decimals."""
    return post({"type": "meta"}, testnet)


def meta_and_asset_contexts(testnet=False):
    """Tradable universe plus live public market statistics."""
    return post({"type": "metaAndAssetCtxs"}, testnet)


def write_account_state(address, testnet=False, path="state/account.json"):
    """Write what the risk invariant reads.

    The invariant needs four numbers and answers 0 when it cannot get them, so
    a failure here must produce a file that says so rather than no file at all
    — an absent file and a zeroed one both stop the system, but only one of
    them says why.
    """
    try:
        state = account(address, testnet)
        equity = float(state["marginSummary"]["accountValue"])
        positions = state.get("assetPositions", [])
        largest = max(
            (abs(float(p["position"]["positionValue"])) for p in positions),
            default=0.0,
        )
        leverage = float(state["marginSummary"].get("totalMarginUsed", 0)) / equity if equity else 0.0
        out = {
            "equity": equity,
            "largest_position_notional": largest,
            "current_leverage": leverage,
            "positions": len(positions),
            "read_at": time.time(),
        }
    except Exception as error:  # noqa: BLE001 — any failure must still write
        out = {
            "equity": 0.0,
            "largest_position_notional": 0.0,
            "current_leverage": 0.0,
            "error": str(error),
            "read_at": time.time(),
        }

    # The high-water mark is ours to keep: the exchange does not track it, and
    # the drawdown limit is meaningless without it.
    try:
        with open(path) as handle:
            previous = json.load(handle)
        out["peak_equity"] = max(out["equity"], previous.get("peak_equity", 0.0))
    except (OSError, ValueError):
        out["peak_equity"] = out["equity"]

    with open(path, "w") as handle:
        json.dump(out, handle, indent=2)
    return out


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    testnet = "--testnet" in argv
    argv = [a for a in argv if a != "--testnet"]
    verb = argv[0]

    if verb == "candles":
        coin = argv[1] if len(argv) > 1 else "BTC"
        interval = argv[2] if len(argv) > 2 else "1h"
        count = int(argv[3]) if len(argv) > 3 else 500
        print(json.dumps(candles(coin, interval, count, testnet)))
    elif verb == "account":
        address = argv[1] if len(argv) > 1 else None
        if not address:
            raise SystemExit("usage: hyperliquid.py account <address>")
        print(json.dumps(write_account_state(address, testnet), indent=2))
    elif verb == "meta":
        print(json.dumps(meta(testnet)))
    elif verb == "markets":
        print(json.dumps(meta_and_asset_contexts(testnet)))
    else:
        raise SystemExit(f"unknown verb {verb!r}\n{__doc__}")


if __name__ == "__main__":
    main(sys.argv[1:])
