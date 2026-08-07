#!/usr/bin/env python3
"""Score the CURRENT strategy on the held-out window.

    python3 bin/benchmark.py

This is what the improvement loop reads to decide whether a round helped. It
always scores the holdout, never the training window: a benchmark that could be
pointed at training data would report the number the search is optimising, and
the loop would never terminate.
"""
import json
import subprocess
import sys


def main():
    out = subprocess.run(
        [sys.executable, "bin/backtest.py", "state/strategy.json",
         "--window", "held-out"],
        capture_output=True, text=True, timeout=300,
    )
    if out.returncode != 0:
        print("0.0")
        print(f"benchmark failed: {out.stderr[:300]}", file=sys.stderr)
        return
    for line in out.stdout.splitlines():
        if line.startswith("SHARPE"):
            print(line.split()[1])
            return
    print("0.0")


if __name__ == "__main__":
    main()
