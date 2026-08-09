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
git commit -am "before a run"          # the preflight refuses a dirty tree
kaos rebis run --allow-tools main.rebis
```

`main.rebis` is the entry point and there is no wrapper script. **It asks nothing
and it does not end.** Its first step is its own preflight: it refuses to start on
a tree with uncommitted changes — because `money/rewrite` undoes a bad rewrite
with `git checkout -- .`, which would discard them — then checks the code is
intact and freezes a dataset if none exists.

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
| expert | `ollama:deepseek-r1:32b` | risk and research review |
| cheap | `ollama:qwen3.6:35b` | strategy hypothesis generation |
| dumb | `ollama:qwen3:4b` | bounded mechanical triage |

The small model’s server address appears once, only in that role macro. No
other Rebis file names a provider, model, or IP address.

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
python3 -m pytest tests/ -q          # 21 tests; each one is something that broke
python3 bin/healthcheck.py
REBIS_COLLECTION_PATH="$PWD/modules" "$HOME/kaos/target/release/kaos" rebis run --dry main.rebis
```
