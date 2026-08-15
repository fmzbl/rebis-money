# rebis-money

`rebis-money` is a paper-only research harness that searches for a Hyperliquid
perpetual-futures strategy and tries hard not to fool itself about whether it
found one.

It does not contain a private-key reader, signer, exchange endpoint, or order
submission code. It cannot trade.

## The shape of it

**The system is one Rebis program.** `main.rebis` repairs the repository, then
runs the improvement cycle in `modules/money/cycle.rebis`: generate a candidate
from six deliberately disagreeing angles, measure it on a fold it has never been
measured on, gate it, adopt or reject it, and stop when improving stops paying
for itself.

**Python does only what a language should not.** It iterates bars, applies costs,
reduces a run to numbers, and talks to the network. It makes no research
judgement: it does not choose a champion, does not decide when the search is
finished, and has no opinion about whether a number is good.

That division is load-bearing. The two used to be mixed, and the result was two
loops that disagreed — `bin/evolve.py` ranked candidates by their *held-out*
score while `cycle.rebis` sat unimported, describing a discipline that said the
holdout must never be optimised against. Selecting on the holdout is how a search
produces a +91% "validated" return from three trades of noise.

**Measurements cross into Rebis as files, not as sentences.** `bin/backtest.py
--emit DIR` writes one exact ratio per metric and the cycle obtains it with
`(&: …)`, which fires nothing. No model is ever asked to restate a number that
decides something. The ratio form is also required rather than stylistic: the
numeric plane reads integers and ratios and refuses decimals, so `-3714/10000`
is comparable for free and `-0.3714` is a diagnostic.

## Start

```bash
set -a; . ./settings.env.example; set +a   # the expansion budget, above all
kaos rebis run --allow-tools main.rebis
```

The middle line is not optional decoration. Without it the run takes the
language's default budget of **256 macro expansions**, which this loop spends in
about one round — it will start, work, and stop early for a reason that looks
nothing like "ran out of budget".

`main.rebis` is the entry point and there is no wrapper script. **It asks nothing
and it does not end.** Its first step is its own preflight, and every step of it
that *can* fix what it finds now does: a tree with uncommitted changes is
committed rather than refused (`money/rewrite` undoes a bad rewrite with `git
checkout -- .`, and committing is what makes that safe — nothing is lost, it is
in the history); a failing healthcheck is handed to the repair step that runs
immediately after; a missing dataset is frozen.

It stops for exactly two things, both of which the program cannot fix from
inside itself: a `claude`, `rebis` or `node` binary that is not on PATH, and a
naunet checkout that is not beside this repository. Those want a person, and the
supervisor's give-up rule is how a person gets told.

That asymmetry is the point. Refusing on a dirty tree was the single most
reliable way to stop this system: edit one line of the repository, and the
supervisor would restart into the same refusal five times and conclude the
machine needed attention. A guard against losing work is not worth having if it
is also the thing that ends the run.

After that it runs until you stop it. Ctrl-C, a kill, a crash: all of them are
fine, and none of them lose ground. `state/strategy.json` holds the incumbent,
which is the bar the next round has to beat, and the prompt journal replays every
model call that already completed — so a restart continues from the cut rather
than from the beginning.

## What it is trying to do

**Beat its own held-out annualised return, repeatedly.** Not a fixed target: the
bar is whatever the incumbent currently scores, so every time it is beaten it
moves. There is nothing to reach and therefore no finishing condition, which is
why the loop has none.

That only stays honest because of where the bar is measured. Each round is scored
on a walk-forward fold nothing has been selected against, and when the folds of a
sample are spent — or when improvement on it falls below two percent — the system
**freezes newer bars** rather than searching the old ones harder. A sample that
has been selected against cannot be un-selected against, however it is re-cut, and
a search that keeps grinding a spent sample finds noise reliably. Time is the only
honest supply of holdout there is.

Every round runs inside `{ }`. A loop with no end cannot accumulate: left in the
record, a day of rounds would bury the recall the idea generator depends on and
every framed prompt would pay for the whole of it. Inside a space the working is
forgotten and only the conclusion crosses out — while what a round *learned* still
reaches the next one, because a dream inside a space joins the imaginary plane that
every later space reads. `std-compacted` reduces the accumulated subject once per
round on top of that.

The public Hyperliquid `info` API supports the `candleSnapshot` request used by
the fetch step. Its response is saved with a SHA-256 hash, which is *required* on
read; every candidate is scored against that exact local file, never a fresh
download. [Hyperliquid Info
endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)

## Model roles

All model choices are centralized in
`modules/money/metabolism.rebis`:

| role | model | purpose |
|---|---|---|
| expensive | `claude:opus` | the three decisions a backtest cannot check |
| expert | `claude:sonnet` | risk and research review |
| cheap | `claude:sonnet` | strategy hypothesis generation |
| dumb | `claude:haiku` | bounded mechanical triage |

Four names, three models: `cheap` and `expert` land on the same one. The names
say what a call site is *for*, so they stay right when the ladder underneath
them changes, and splitting them again later is a line in `metabolism.rebis`
rather than an edit to every caller.

`claude:opus` resolves to an exact model id inside Kaos. `claude:sonnet` and
`claude:haiku` are passed through as written and follow the CLI's current
generation, so a new release moves them without this repository changing — write
the exact id (`claude:claude-sonnet-5`) in the role macro if a run has to be
comparable against one from last week. No other Rebis file names a provider or a
model.

The fallback in `settings.env.example` is not a minor setting either: every call
no role macro wraps runs there, and that is most of a round — the tool agents
that read and write the repository, the 0/1 gates in `money/canon`, and the
arrows in `money/cycle`.

### When the expensive one fires

This ladder used to be three local ollama models with one hosted call at the
top, and the rule below was the gate on spending money at all. It is now a gate
on spending *Opus* money: every role is hosted, so a round that once cost one
metered call and thirty free ones costs thirty-one metered calls, most of them
at the bottom of the ladder.

What governs the top rung is a property of the call rather than an argument
about importance. Both halves have to hold: **a backtest cannot catch a wrong
answer here**, and **a wrong answer costs more than the call**.

The first half is the one that keeps it rare. Almost every judgement in this
system is checked by measurement — a bad candidate is rejected by a holdout it
was never measured on, and being wrong costs one round. Those stay on the lower
rungs, and the gates are precisely why they can.

Three places pass both, and they are named in `metabolism.rebis` rather than
left to whoever edits a module next:

| site | why measurement cannot catch it |
|---|---|
| `w-propose` (`money/rewrite`) | the system editing its own source. The guard after it reverts a rewrite that touched a protected file or made the metric worse — but a rewrite that improves the metric *by weakening the search* passes both checks and is kept, because the check it defeated is the one grading it |
| `c-what-to-change` (`money/cycle`) | nothing measures whether the round rewrote the right file, so a system that always answers `bin/strategy.py` is never told it is only ever adjusting the trading rule while the search that produced it stands still |
| the mediation in `money/ideas` | one answer decides what the round's ~30 calls are spent measuring, and only the winner is ever backtested — the five discarded proposals are not revisited |

The first two are rare by construction: a round only reaches them after a
candidate has already beaten the incumbent out of sample.

Everything else stays below it — the tool agents, the 0/1 readings, and the risk
invariant that runs after every arrow. Those are the calls a round makes dozens
of, and they are mechanical.

**Routing is lexical, and that is a trap worth knowing.** `(/ model E)` reaches
every model call inside `E`, not only the outermost one, so wrapping a fan-out
buys the expensive model per branch. The mediation in `money/ideas` is one call
and the six proposals beneath it are six; a nested role wins for its own subtree,
so those branches are demoted back to `money-cheap` explicitly. Six cheap
proposals and one expensive choice — without the nesting it is seven expensive
calls.

## How a candidate is judged

Anchored walk-forward, five folds by default. Fold *k* trains on every bar before
block *k* and is tested on block *k*, so **each block is a holdout exactly
once** — the fold advances with the round, and running out of folds is itself a
reason to stop. A fixed 70/30 split stops being a holdout the moment a second
candidate is scored against it, which matters here because the system appends
candidates indefinitely.

Three free gates decide, all of them arithmetic in the numeric plane:

| gate | rejects when |
|---|---|
| `c-meaningful` | the measurement was degenerate — a near-noiseless window gives a huge, arithmetically correct Sharpe that says nothing |
| `n-enough-evidence` | fewer than 12 held-out trades. An anecdote with a good number in it is the most dangerous thing this can produce |
| `n-overfit` | held out kept less than half of in-sample |

And the loop stops on the derivative, never on a level: when a round improves
held-out performance by less than 2%, when the holdout collapses, or when the
sample is spent.

**There is deliberately no return target.** "Search until the held-out return
passes 20%" is an instruction to keep looking until something looks good enough,
and with enough candidates something always will. None of the stopping conditions
above can be reached by looking harder.

## What is safe to change

`state/candidates.json` is a list of bounded specifications; `bin/strategy.py`
reads `fast` and `slow` from one. Note that `coin` and `interval` on a candidate
are **not** yet honoured — every candidate is measured on the newest frozen
dataset, so a multi-asset candidate is measured on whatever that is. Fixing that
means one frozen snapshot per ticket and per-candidate dataset resolution.

`modules/money/risk.rebis` and `modules/money/authority.rebis` are refused by
`money/rewrite`: a system that can edit its own limits will, because every limit
is a constraint on the metric it is being improved against.

## Settings

Copy or source `settings.env.example` to adjust the fallback model and the
dataset to freeze. Model role mapping is intentionally not duplicated in
settings; it is the single macro boundary in
`modules/money/metabolism.rebis`.

## Verification

```bash
python3 -m pytest tests/ -q          # 35 tests; each one is something that broke
python3 bin/healthcheck.py
REBIS_COLLECTION_PATH="$PWD/modules" "$HOME/kaos/target/release/kaos" rebis run --dry main.rebis
```
