# rebis-money

A self-improving Hyperliquid research system written in Rebis. It generates
strategy ideas, backtests them against data it never optimises on, rewrites its
own code when a candidate wins, and stops when the improving stops paying for
itself.

```bash
./run.sh
```

It asks one question. After that it needs nothing from you.

---

## Read this before you run it

**It will not trade real money unless you type `LIVE` at the prompt.** That
answer is held in memory for one run, never written to disk, never inherited by
a restart. A run that resumes after a crash asks again.

Two things are worth knowing even so.

**A loop that rewrites until backtests look good is a search over noise.** Run
long enough, it always finds something that scores well *on the data it
searched*. This system is built against that: it holds back a time-split window
it never optimises on, rejects any candidate that keeps less than half its
in-sample performance out of sample, and stops on the *derivative* of
out-of-sample improvement rather than on the level. Those are the guards that
make the loop terminate. They reduce the problem; they do not remove it.

**Order signing is deliberately not implemented.** `bin/execute.py` validates
everything, prints exactly what it would submit, and stops at the signature.
The system can research, backtest, rewrite and improve itself end to end today,
and cannot move money. Wiring the signer is one small human change — which is
the right shape for the last step before real capital.

---

## How it is put together

One entry point that is never rewritten, and everything else that is.

```
money.rebis              the only file you run; resumable, never rewritten
modules/money/
  authority.rebis        the one question — never rewritten
  risk.rebis             the limits — never rewritten
  canon.rebis            shared vocabulary
  bootstrap.rebis        self-repair, and resuming an interrupted run
  memory.rebis           what has been tried, and what turned out false
  metrics.rebis          all arithmetic, in the numeric plane, free
  ideas.rebis            strategy generation from deliberately clashing angles
  rewrite.rebis          the system editing itself
  cycle.rebis            the loop, and the two reasons it stops
bin/
  hyperliquid.py         market data and account state — read-only, no key
  execute.py             the only file that can send an order
  backtest.py            walk-forward, costed, time-split
  strategy.py            REWRITTEN every round — the thing being searched for
  benchmark.py           scores the current strategy on the holdout
```

### Why the entry point cannot break

Every phase writes its result to `state/` before the next begins, so an
interruption costs one phase, not the run. On restart `(&: "state/phase")` says
where to resume. `money.rebis` holds no state of its own, so there is nothing
in it to be inconsistent.

Repair runs *before* the mandate is asked. Someone answering `LIVE` should be
authorising a system known to be intact, not one about to discover it is not.

### What may not be rewritten, and why

`money.rebis`, `risk.rebis` and `authority.rebis`. A system optimised against a
metric will relax any constraint it can reach, because relaxing it improves the
metric — that is not misbehaviour, it is what optimisation is. The refusal is
enforced twice: stated in the rewrite instruction, and checked against
`git status` afterwards. Stating it alone would be trusting the thing under
test.

---

## The language, used as intended

This is a Rebis program, and it leans on the parts of the language that most
programs never reach.

| form | what it does here |
|---|---|
| `(&)` | the mandate. Stops the program until a person answers |
| `(&: path)` | reading state and the repository |
| `(>< …)` | **self-rewriting** — a prompt whose answer is Rebis, and runs |
| `<>` | **self-reading** — the program's own source, as a value |
| `(@ check body)` | the risk invariant, holding across *every arrow* in the pipeline |
| `(* topic a)` | superseding a belief that turned out false, so recall stops returning it |
| `{a}` | exploring six ideas and remembering only the finding |
| `\| … \|` | every metric, at **zero model calls** |
| `(! a)` | findings that outlive the run |
| `(? topic)` | what has already been tried, for free |
| `([m] a b)` | choosing between candidates without either grading itself |
| `(% c y n)` | every go/no-go, on an exact `0`/`1` |
| `(+ ctx body)` | the mandate framing every prompt beneath it |

Two of these carry most of the weight.

**`(@ …)` for risk.** An invariant holds across every arrow in its scope, so the
limit is checked after each transition — including transitions added later by
the system rewriting itself. A called risk function protects the line it is
called on; this protects the pipeline.

**`| … |` for metrics.** The plane fires nothing, so comparing is free. That is
what makes the invariant affordable at all: it runs after every arrow, and if
each run cost a model call the guard would cost more than the work. It is also
exact — `(110-100)/100` is `1/10`, not `0.1`, so no float drift accumulates
through a PnL.

---

## Configuration

```bash
export KAOS_MODEL=ollama:qwen3.6:35b       # or any model kaos supports
export KAOS_REBIS_MAX_CONCURRENCY=1        # right for one GPU; see below
export HYPERLIQUID_SECRET_KEY=...          # only if you intend to go live
```

Concurrency defaults to 1 here. On a single-GPU server, running two model calls
at once makes both slower and buys nothing — measured on this setup, a mediator
over two branches took 326s sequentially and 331s concurrently, with the second
branch inflating from 40s to 104s from contention.

The key is read from the environment and never from a file, so code rewriting
itself in this repository cannot find it.

---

## What it produces

```
logs/ledger.jsonl     every strategy tried, scored
logs/progress.log     phase transitions, for resuming
logs/reverted.log     rewrites undone, and why
logs/report.md        the final account
state/strategy.json   the current champion
```

`logs/report.md` is written when the loop stops and is told to lead with a null
result if there was one. A report that buries "this did not work" is worse than
no report.
