#!/bin/bash
# The supervisor. It restarts the run, and it does nothing else.
#
# `run.sh` was deleted for three good reasons, all in the README: it checked
# preconditions the program checks itself, it retried failures the host already
# retries, and — worst — it drove the search, so the stopping condition lived in
# shell while `money/cycle` described a different one. None of that is here.
# This script starts a process, waits for it, and starts another one.
#
# A restart is not a failure path. `KAOS_REBIS_MAX_EXPANSIONS` is finite by
# design, so a process that is working perfectly still ends; `state/strategy.json`
# holds the incumbent and the prompt journal replays completed calls, so the next
# process continues from the cut. The loop below is what makes "it does not end"
# true of the SYSTEM rather than only of the program text.
#
# What it will not do is loop on a broken machine. A run that fails in under
# MIN_RUN_S did not do any work, and a machine that cannot start the program is
# not made ready by being asked again — it burns a 32B model at --think=max
# against a wall. After CRASH_LIMIT such failures in a row it stops and says so.

set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
ROOT="$PWD"
LOG="$ROOT/logs/supervisor.log"
mkdir -p "$ROOT/logs"

MIN_RUN_S="${MONEY_MIN_RUN_S:-120}"   # shorter than this counts as "did no work"
CRASH_LIMIT="${MONEY_CRASH_LIMIT:-5}" # consecutive no-work failures before stopping
BACKOFF_CAP_S="${MONEY_BACKOFF_CAP_S:-900}"

say() { printf '%s  supervisor  %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" | tee -a "$LOG"; }

# The tools the program declares as preconditions. Preflight refuses without
# them and is RIGHT to refuse — but refusing forever is not immortality, so the
# fact is established out here, once, before the process starts. This is the
# division the incident turned on: a model must never be asked whether a binary
# exists, because it can answer by trying to install one.
for tool in kaos rebis claude python3; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    say "STOPPED · \`$tool\` is not on PATH · install it, then start the agent again"
    exit 1
  fi
done

# A dirty tree is preflight's hard refusal (money/rewrite reverts with
# `git checkout -- .`), and no number of restarts clears it. Say so once here
# rather than paying a model call per attempt to be told the same thing.
if [ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
  say "STOPPED · uncommitted changes in the tree · commit or stash them first"
  git -C "$ROOT" status --short >> "$LOG"
  exit 1
fi

# Every file parses. `rebis check` is cheap and catches a truncated rewrite.
for f in "$ROOT"/main.rebis "$ROOT"/modules/money/*.rebis; do
  if ! rebis check "$f" >/dev/null 2>&1; then
    say "STOPPED · $(basename "$f") does not parse"
    rebis check "$f" >> "$LOG" 2>&1
    exit 1
  fi
done

# ...and every macro it calls exists.
#
# This is the check `rebis check` CANNOT do, and the distinction cost a run.
# An undefined macro is a RUNTIME diagnostic, not a syntax error, so a file
# that calls a macro nobody ever defined parses perfectly and then declines at
# the call — and a declined value in this language is contagious and
# uncatchable, so the run continues on nothing. That is precisely what a
# self-rewrite produces: `main.rebis` was rewritten to call `m-log`, which is
# defined nowhere, and the run went on to ask a model whether an empty string
# said READY.
#
# `--dry` orchestrates against a DryOracle: every macro expands and every module
# resolves, and not one model call is made. The dry oracle declines everything,
# so "declined" diagnostics are expected and meaningless here — `undefined
# macro` and `module not found` are the ones that mean the program is broken
# before it starts.
dry=$(cd "$ROOT" && KAOS_REBIS_MAX_EXPANSIONS=300 kaos rebis run --dry main.rebis 2>&1)
if printf '%s' "$dry" | grep -qaE "undefined macro|module .* was not found"; then
  say "STOPPED · the program calls something that does not exist"
  printf '%s' "$dry" | grep -aE "undefined macro|module .* was not found" | sort -u | tee -a "$LOG"
  exit 1
fi

say "starting · $(rebis --help >/dev/null 2>&1 && echo rebis ok) · pid $$"

crashes=0
attempt=0
while true; do
  attempt=$((attempt + 1))
  started=$(date +%s)
  say "attempt $attempt · launching"

  kaos rebis run --allow-tools --think=max main.rebis >>"$LOG" 2>&1
  status=$?

  ran=$(( $(date +%s) - started ))

  if [ "$status" -eq 0 ]; then
    say "attempt $attempt · exited cleanly after ${ran}s · restarting to continue the search"
    crashes=0
  elif [ "$ran" -ge "$MIN_RUN_S" ]; then
    # It worked for a while and then died. That is the ordinary case — a spent
    # expansion budget, a killed process, a host that went away mid-round — and
    # it is exactly what the checkpoint exists for.
    say "attempt $attempt · exit $status after ${ran}s · work was done · resuming"
    crashes=0
  else
    crashes=$((crashes + 1))
    say "attempt $attempt · exit $status after only ${ran}s · no work done · $crashes/$CRASH_LIMIT"
    if [ "$crashes" -ge "$CRASH_LIMIT" ]; then
      say "STOPPED · $CRASH_LIMIT starts in a row did no work · the machine needs a person"
      tail -40 "$LOG" >&2
      exit 1
    fi
  fi

  # Backoff only after a no-work failure. A healthy restart should be immediate:
  # the incumbent is already on disk and the next round has a bar to beat.
  if [ "$crashes" -gt 0 ]; then
    delay=$(( 60 * crashes ))
    [ "$delay" -gt "$BACKOFF_CAP_S" ] && delay="$BACKOFF_CAP_S"
    say "waiting ${delay}s"
    sleep "$delay"
  fi
done
