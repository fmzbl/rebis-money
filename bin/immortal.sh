#!/bin/bash
# Restart. That is the entire job.
#
# THE ENTRY POINT IS `main.rebis`:
#
#     kaos rebis run --allow-tools --think=max main.rebis
#
# and that is a complete way to run this system. Everything about what to check
# before working, what to repair, where to resume and when to stop lives in the
# program, because those are the run's own preconditions — `money/bootstrap`
# checks the tree, the code, the data and the tools; `money/cycle` decides what
# a round is and when the sample is spent.
#
# This file adds ONE thing the program cannot do for itself: start the next
# process after this one ends. A Rebis program has no I/O — that is the point of
# the language — so it cannot relaunch itself, and it does not need to for any
# other reason. `KAOS_REBIS_MAX_EXPANSIONS` is finite by design, so a process
# that is working perfectly still ends; `state/strategy.json` holds the
# incumbent and the prompt journal replays completed calls, so the next process
# continues from the cut.
#
# `run.sh` was deleted for three things, all in the README: it checked
# preconditions the program checks itself, it retried failures the host already
# retries, and it drove the search. This does none of them. It has no idea what
# a phase is, what a fold is, or what the program measures — it starts it, waits
# and starts it again. The one judgement it makes is arithmetic: a process that
# ended in under two minutes did no work, and enough of those in a row means the
# machine needs a person rather than another attempt.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

LOG="logs/supervisor.log"
mkdir -p logs

MIN_RUN_S="${MONEY_MIN_RUN_S:-120}"
CRASH_LIMIT="${MONEY_CRASH_LIMIT:-5}"
BACKOFF_CAP_S="${MONEY_BACKOFF_CAP_S:-900}"

say() { printf '%s  supervisor  %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" | tee -a "$LOG"; }

say "starting · entry point main.rebis · pid $$"

crashes=0
attempt=0
while true; do
  attempt=$((attempt + 1))
  started=$(date +%s)
  say "attempt $attempt"

  kaos rebis run --allow-tools --think=max main.rebis >>"$LOG" 2>&1
  status=$?
  ran=$(( $(date +%s) - started ))

  if [ "$ran" -ge "$MIN_RUN_S" ] || [ "$status" -eq 0 ]; then
    # The ordinary case, and it is not a failure: a spent expansion budget, a
    # kill, a host that went away mid-round. The checkpoint exists for this.
    say "attempt $attempt · exit $status after ${ran}s · resuming"
    crashes=0
  else
    crashes=$((crashes + 1))
    say "attempt $attempt · exit $status after only ${ran}s · no work done · $crashes/$CRASH_LIMIT"
    if [ "$crashes" -ge "$CRASH_LIMIT" ]; then
      say "STOPPED · $CRASH_LIMIT starts in a row did no work · read the refusal above"
      exit 1
    fi
    delay=$(( 60 * crashes ))
    [ "$delay" -gt "$BACKOFF_CAP_S" ] && delay="$BACKOFF_CAP_S"
    say "waiting ${delay}s"
    sleep "$delay"
  fi
done
