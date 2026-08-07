#!/usr/bin/env python3
"""The only file that can send an order. Nothing else may.

Kept separate from hyperliquid.py so that everything which merely reads the
market — data, backtests, benchmarks, the whole improvement loop — has no code
path to the money at all. That separation is the point: the system rewrites its
own strategy and benchmark code, and a rewrite cannot add order-placing to a
file that has no signing key and no order endpoint.

    python3 bin/execute.py --plan orders.json     # always safe: prints, sends nothing
    python3 bin/execute.py --send orders.json     # requires the live mandate
    python3 bin/execute.py --flatten              # close everything

── the gate ────────────────────────────────────────────────────────────────

--send refuses unless ALL of these hold:

  1. state/mandate contains exactly LIVE, written this run by the entry point
     after a person typed it. Not a config value, not an environment variable
     that survives a restart.
  2. HYPERLIQUID_SECRET_KEY is in the environment. Never read from a file, so a
     rewrite that reads the repository cannot find it.
  3. state/account.json shows the risk invariant passing.
  4. Every order in the file is inside the per-order notional cap.

Any one failing means nothing is sent and the reason is printed. There is no
--force, and adding one would be the change this file exists to make hard.

── what is not implemented ─────────────────────────────────────────────────

Signing. Hyperliquid orders are EIP-712 signed, which needs a secp256k1
implementation this file deliberately does not carry. `--send` therefore
validates everything, prints exactly what it would submit, and stops at the
signature with a clear message.

That is a real limitation and it is stated rather than hidden: this system can
research, backtest, rewrite and improve itself end to end today, and cannot yet
move money. Wiring the signer is one small, deliberate, human change — which is
the right shape for the last step before real capital.
"""

import json
import os
import sys

MAX_ORDER_NOTIONAL = 500.0  # dollars, per order, whatever the strategy asks
MANDATE_PATH = "state/mandate"
ACCOUNT_PATH = "state/account.json"


def mandate_is_live():
    """Did a person authorise real money, this run?"""
    try:
        with open(MANDATE_PATH) as handle:
            return handle.read().strip() == "LIVE"
    except OSError:
        return False


def account_healthy():
    """Is the account readable and inside its limits?"""
    try:
        with open(ACCOUNT_PATH) as handle:
            state = json.load(handle)
    except (OSError, ValueError) as error:
        return False, f"cannot read {ACCOUNT_PATH}: {error}"

    equity = float(state.get("equity", 0))
    if equity <= 0:
        return False, "equity is zero or unreadable"
    peak = float(state.get("peak_equity", equity)) or equity
    drawdown = (peak - equity) / peak
    if drawdown > 0.15:
        return False, f"drawdown {drawdown:.1%} exceeds the 15% limit"
    if float(state.get("current_leverage", 0)) > 3:
        return False, "leverage exceeds 3x"
    return True, f"equity {equity:.2f}, drawdown {drawdown:.1%}"


def check_orders(orders):
    """Every order inside the per-order cap, and structurally complete."""
    problems = []
    for index, order in enumerate(orders):
        for field in ("coin", "side", "size", "price"):
            if field not in order:
                problems.append(f"order {index}: missing {field}")
        notional = abs(float(order.get("size", 0)) * float(order.get("price", 0)))
        if notional > MAX_ORDER_NOTIONAL:
            problems.append(
                f"order {index}: notional {notional:.2f} exceeds "
                f"the {MAX_ORDER_NOTIONAL:.2f} cap"
            )
    return problems


def plan(orders):
    """Say exactly what would be sent. Sends nothing, ever."""
    print(f"PLAN — {len(orders)} order(s), nothing will be sent")
    for order in orders:
        notional = abs(float(order["size"]) * float(order["price"]))
        print(
            f"  {order['side']:>5} {order['size']:>12} {order['coin']:<6} "
            f"@ {order['price']:<12} = {notional:.2f}"
        )
    problems = check_orders(orders)
    for problem in problems:
        print(f"  REJECTED: {problem}")
    return not problems


def send(orders):
    """Send, if every gate opens. See the module docstring."""
    if not mandate_is_live():
        raise SystemExit(
            "REFUSED: no live mandate.\n"
            "  state/mandate does not contain LIVE. The entry point writes it "
            "only after a person types LIVE at startup.\n"
            "  Nothing was sent."
        )

    key = os.environ.get("HYPERLIQUID_SECRET_KEY")
    if not key:
        raise SystemExit(
            "REFUSED: HYPERLIQUID_SECRET_KEY is not in the environment.\n"
            "  It is read from the environment and never from a file, so that "
            "code rewriting itself in this repository cannot find it.\n"
            "  Nothing was sent."
        )

    healthy, why = account_healthy()
    if not healthy:
        raise SystemExit(f"REFUSED: {why}.\n  Nothing was sent.")

    problems = check_orders(orders)
    if problems:
        raise SystemExit(
            "REFUSED:\n  " + "\n  ".join(problems) + "\n  Nothing was sent."
        )

    print(f"all gates open — {why}")
    plan(orders)
    raise SystemExit(
        "STOPPED at signing.\n"
        "  Hyperliquid orders are EIP-712 signed and this file carries no "
        "secp256k1 implementation, deliberately.\n"
        "  Everything above was validated and would have been submitted.\n"
        "  Wiring the signer is a deliberate human change — see the docstring."
    )


def flatten():
    """Close every position. The one action a failing invariant may take."""
    if not mandate_is_live():
        print("no live mandate — nothing to flatten (paper positions are not real)")
        return
    print("FLATTEN requested — would close all open positions")
    raise SystemExit("STOPPED at signing, as above.")


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    verb = argv[0]
    if verb == "--flatten":
        flatten()
        return
    if verb not in ("--plan", "--send"):
        raise SystemExit(f"unknown option {verb!r}\n{__doc__}")
    if len(argv) < 2:
        raise SystemExit(f"usage: execute.py {verb} <orders.json>")
    with open(argv[1]) as handle:
        orders = json.load(handle)
    if not isinstance(orders, list):
        raise SystemExit("orders file must be a JSON list")
    if verb == "--plan":
        raise SystemExit(0 if plan(orders) else 1)
    send(orders)


if __name__ == "__main__":
    main(sys.argv[1:])
