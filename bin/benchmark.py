#!/usr/bin/env python3
"""Measure the incumbent champion on one fold, the same way a candidate is measured.

The baseline has to be produced by the same instrument as the thing it is
compared against, or the comparison means nothing. So this is a thin wrapper
around `bin/backtest.py`: same simulation, same costs, same emitted ratios, same
window arithmetic — only the specification comes from `state/strategy.json`
instead of from a candidate.

It used to print `record["test"]` from the champion file and nothing else, which
crashed with `KeyError: 'test'` against the specification-shaped file the
repository ships. That mattered more than a traceback: the cycle's baseline step
reports 0 when the benchmark cannot run, so a crash here silently set the
incumbent to zero and every candidate beat it.

    python3 bin/benchmark.py --fold 2 --folds 5 --emit state/score/baseline
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAMPION = ROOT / "state/strategy.json"
CHAMPION_ENGINE = ROOT / "state/strategy_engine.py"


def champion_spec():
    """The incumbent's parameters, whatever shape the champion file takes.

    Two shapes are accepted because two writers exist: a bare specification, and
    a champion record with the specification under `candidate`. Anything else is
    named rather than guessed at — a benchmark that invents a strategy would be
    measuring nothing and reporting a number for it.
    """
    if not CHAMPION.exists():
        raise SystemExit("no champion yet: state/strategy.json does not exist")
    try:
        record = json.loads(CHAMPION.read_text())
    except json.JSONDecodeError as error:
        raise SystemExit(f"state/strategy.json is not valid JSON: {error}")
    if not isinstance(record, dict):
        raise SystemExit("state/strategy.json must be a JSON object")
    spec = record.get("candidate", record)
    if not isinstance(spec, dict):
        raise SystemExit("state/strategy.json must hold a strategy object")
    # Two evaluators, told apart by the shape of the champion itself.
    #
    # `legs` means a naunet combo — the autopilot config, measured by
    # bin/naunet_combo.mjs against naunet's own signal and sizing code. That is
    # what this system now improves.
    #
    # `fast`/`slow` is the original momentum toy, kept working so an old
    # champion file still measures rather than crashing. A benchmark that
    # cannot read its champion reports 0, and a 0 baseline is beaten by
    # everything — which is the worst failure this file can have.
    if "legs" in spec:
        return spec, "combo"
    if {"fast", "slow"} <= set(spec):
        return spec, "signal"
    raise SystemExit("state/strategy.json holds no strategy parameters "
                     "(expected `legs` for a naunet combo, or `fast`/`slow`)")


def dataset():
    files = sorted((ROOT / "state/datasets").glob("*.json"))
    if not files:
        raise SystemExit("no frozen dataset; run: python3 bin/fetch_data.py BTC 1h 1000")
    return files[-1]


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--window", choices=("train", "test"), default="test")
    parser.add_argument("--split", type=int, default=70)
    parser.add_argument("--fold", type=int, default=0)
    parser.add_argument("--folds", type=int, default=0)
    parser.add_argument("--emit")
    args = parser.parse_args(argv)
    if args.emit:
        placeholder = ROOT / args.emit
        placeholder.mkdir(parents=True, exist_ok=True)
        (placeholder / "annualized_return").write_text("0/10000")
    spec, kind = champion_spec()
    holding = ROOT / "state/baseline-spec.json"
    holding.parent.mkdir(parents=True, exist_ok=True)
    holding.write_text(json.dumps(spec, sort_keys=True))
    if kind == "combo":
        # bin/measure.py, and NOT bin/naunet_combo.mjs, for the reason in this
        # file's own docstring: the baseline has to be produced by the same
        # instrument as the thing it is compared against.
        #
        # The two instruments disagree by up to 8.7% on the same config, so
        # measuring the incumbent with the reference and its challengers with
        # our engine would hand every candidate a bias worth more than most
        # real improvements — and the ratchet would record that bias as
        # progress, permanently, the first time a candidate cleared it.
        #
        # A candidate may also carry its OWN plan(); the reference cannot run
        # one at all. There is only one instrument that can measure both sides.
        command = [sys.executable, "bin/measure.py",
                   "--config", str(holding), "--group", "unselected",
                   "--fold", str(max(1, args.fold)), "--folds", str(max(1, args.folds))]
        if CHAMPION_ENGINE.exists():
            command += ["--engine", str(CHAMPION_ENGINE)]
        if args.emit:
            command += ["--emit", args.emit]
    else:
        command = [sys.executable, "bin/backtest.py", str(holding),
                   "--data", str(dataset()), "--window", args.window,
                   "--split", str(args.split), "--fold", str(args.fold),
                   "--folds", str(args.folds)]
        if args.emit:
            command += ["--emit", args.emit]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"benchmark could not measure the champion: {result.stderr.strip()}")
    print(result.stdout.strip())


if __name__ == "__main__":
    main(sys.argv[1:])
