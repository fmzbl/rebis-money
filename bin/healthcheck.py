#!/usr/bin/env python3
"""Fast local integrity check; no model, market, account, or order access.

Mechanical only. It verifies that files parse and that state is not torn, and it
makes no research judgement — deciding what to do about a broken system is
`modules/money/bootstrap.rebis`'s job, and deciding anything about a measurement
is `modules/money/cycle.rebis`'s.

The checkpoint quarantine used to live in `bin/evolve.py`, which also selected
champions and decided when the search was finished. That selection was the
system's central flaw — it ranked candidates by the held-out score it was
supposed to be validating against — and the orchestration around it duplicated
the Rebis cycle. The file is gone; this is the part of it that was doing real,
mechanical work.
"""
import ast
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("REBIS_MONEY_STATE", ROOT / "state"))
PHASES = {"ideas", "backtest", "evaluate", "rewrite", "benchmark", "done"}


def quarantine_torn_json(path):
    """Move aside a state file that does not parse, and say so.

    A system that rewrites its own code will be killed mid-write eventually.
    What it leaves is a half-written file, and the only safe reading of one is
    that the phase it described did not happen — so it is set aside under a name
    that says why, rather than deleted or repaired by guessing.
    """
    if not path.exists():
        return None
    try:
        json.loads(path.read_text())
    except json.JSONDecodeError:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        aside = path.with_name(f"{path.stem}.corrupt-{stamp}.json")
        path.replace(aside)
        return aside.name
    return None


def main():
    problems, notes = [], []
    for source in sorted((ROOT / "bin").glob("*.py")):
        try:
            ast.parse(source.read_text(), filename=str(source))
        except SyntaxError as error:
            problems.append(f"{source.name} does not parse: {error}")

    candidates = STATE / "candidates.json"
    if candidates.exists():
        try:
            if not isinstance(json.loads(candidates.read_text()), list):
                problems.append("state/candidates.json must be a JSON list")
        except json.JSONDecodeError as error:
            problems.append(f"invalid state/candidates.json: {error}")

    for name in ("evolution.json", "strategy.json"):
        moved = quarantine_torn_json(STATE / name)
        if moved:
            notes.append(f"quarantined torn {name} as {moved}")

    knowledge = STATE / "knowledge.sqlite3"
    if knowledge.exists():
        try:
            with sqlite3.connect(knowledge) as database:
                status = database.execute("PRAGMA quick_check").fetchone()[0]
            if status != "ok":
                raise sqlite3.DatabaseError(status)
        except sqlite3.DatabaseError as error:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            aside = STATE / f"knowledge.corrupt-{stamp}.sqlite3"
            knowledge.replace(aside)
            notes.append(f"quarantined corrupt knowledge database as {aside.name}: {error}")

    # A phase file naming something that is not a phase is a torn write, and the
    # honest reading is to start from the beginning rather than resume a phase
    # that does not exist.
    phase = STATE / "phase"
    if phase.exists():
        written = phase.read_text().strip()
        if written and written not in PHASES:
            phase.unlink()
            notes.append(f"discarded unrecognised phase {written!r}")

    for required in ("hyperliquid.py", "knowledge.py", "backtest.py", "benchmark.py", "strategy.py"):
        if not (ROOT / "bin" / required).exists():
            problems.append(f"bin/{required} is missing and cannot be guessed at")

    if problems:
        print("BROKEN\n" + "\n".join(problems), file=sys.stderr)
        raise SystemExit(1)
    for note in notes:
        print(note)
    print("healthy")


if __name__ == "__main__":
    main()
