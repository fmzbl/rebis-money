#!/usr/bin/env bash
# The only command you run. Safe to re-run at any time, including after a crash.
#
#   ./run.sh
#
# It will ask, once, whether to trade real money. Everything after that is
# autonomous.
set -euo pipefail
cd "$(dirname "$0")"

KAOS="${KAOS:-$HOME/kaos/target/debug/kaos}"
[ -x "$KAOS" ] || KAOS="$(command -v kaos || true)"
if [ -z "${KAOS:-}" ] || [ ! -x "$KAOS" ]; then
  echo "kaos not found. Set KAOS=/path/to/kaos" >&2; exit 1
fi

# Where `(# money/…)` imports resolve from.
export REBIS_COLLECTION_PATH="$PWD/modules"

# One GPU serves one request well and two badly, so the branches of a mediator
# are run in sequence. See docs in the kaos repo for the measurement.
export KAOS_REBIS_MAX_CONCURRENCY="${KAOS_REBIS_MAX_CONCURRENCY:-1}"
export KAOS_REBIS_TIMEOUT_S="${KAOS_REBIS_TIMEOUT_S:-1800}"

# The mandate is written by the entry point after a person answers, and cleared
# now — so a crash mid-run can never leave live authority lying on disk for the
# next start to inherit.
rm -f state/mandate

mkdir -p state logs
echo "rebis-money — self-improving Hyperliquid research system"
echo "  strategy : $(cat state/strategy.json 2>/dev/null || echo none)"
echo "  resuming : $(cat state/phase 2>/dev/null || echo 'from the beginning')"
echo

# --allow-tools is what makes a quoted prompt a tool-using agent, which is how
# this system reads files, runs backtests, and rewrites its own code.
exec "$KAOS" rebis run --allow-tools "$(cat money.rebis)"
