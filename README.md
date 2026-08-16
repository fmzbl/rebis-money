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
measured on, gate it, adopt or reject it, and renew the sample when improving
stops paying for itself.

**Python does only what a language should not.** It iterates bars, applies costs,
reduces a run to numbers, and talks to the network. It makes no research
judgement: it does not choose a champion, does not decide when the search is
finished, and has no opinion about whether a number is good.

That division is load-bearing. The two used to be mixed, and the result was two
loops that disagreed — `bin/evolve.py` ranked candidates by their *held-out*
score while `cycle.rebis` sat unimported, describing a discipline that said the
holdout must never be optimised against. Selecting on the holdout is how a search
produces a +91% "validated" return from three trades of noise.

**Measurements cross into Rebis as files, not as sentences.** `--emit DIR`
writes one exact ratio per metric and the cycle obtains it with `(&: …)`. No
model is ever asked to restate a number that decides something. The ratio form
is required rather than stylistic: the numeric plane reads integers and ratios
and refuses decimals, so `-3714/10000` is comparable for free and `-0.3714` is
a diagnostic.

**A port that might not be there is read with `m-port`, never with a bare
obtain.** A missing file declines, a declined value is contagious, and every
form that touches one declines with it — so one absent file used to end the
process with a page of diagnostics about names that stood for nothing. `m-port`
binds the read first (a binding survives a decline; the body runs with the name
standing for the empty answer), asks a one-character question about whether
anything arrived, and answers a caller-chosen default when nothing did. It costs
one firing, and it is the difference between a loop that runs overnight and one
that dies at the first missing file. Every port read in the system goes through
it; `m-read` has no callers left.

The default is the caller's, because only the caller knows what an absent number
means. A score that was never written describes a measurement that did not
happen, so `degenerate` falls back to `1` and the round is rejected through the
branch already written for a meaningless measurement — self-healing with no new
branch. An account file is the opposite: a missing equity is not an equity of
zero, so those fall back to values that *trip* the risk invariant.

## Start

```bash
kaos rebis run --allow-tools --think=max main.rebis
```

That is the whole thing. There is no file to source first and no supervisor to
install: `settings.env` sits beside `main.rebis` and Kaos loads it when the
program runs, so the expansion budget, the fallback model and the turn timeout
ride with the repository rather than with whoever last read this file. An
already-set environment variable still wins, so exporting one for a single run
works as it always did.

`settings.env` holds only what is true of *this* program — which model it talks
to, which market it studies, that its loop never ends. It used to also carry an
expansion budget, a nesting depth, a turn timeout and a context window, all of
them there because a Kaos default was wrong for a long-running program. Each is
now fixed in Kaos, where it fixes every such program rather than this one.

`main.rebis` is the entry point and there is no wrapper script. **It asks nothing
and it does not end.** Its first step is its own preflight, and every step of it
that *can* fix what it finds does: a tree with uncommitted changes is committed
rather than refused (`money/rewrite` undoes a bad rewrite with `git checkout --
.`, and committing is what makes that safe — nothing is lost, it is in the
history); a failing healthcheck is handed to the repair step that runs
immediately after; a missing dataset is frozen. It then checks that `rebis` and
`node` are on PATH, and that naunet sits beside this repository.

Those are preconditions rather than tidiness, and they are the only things that
still refuse: the program cannot put a missing binary on the machine, so
stopping and saying so is the honest response. The binary list tracks the model
ladder — it has been wrong in both directions across this repository's history,
because a check that outlives the route it guarded refuses a working machine,
and a missing one lets a dead route surface hours in, at the rewrite.

Refusing on a dirty tree was the single most reliable way to stop this system:
edit one line, and the supervisor restarts into the same refusal five times and
concludes the machine needs a person. A guard against losing work is not worth
having if it is also the thing that ends the run.

After that it runs until you stop it, and it keeps running across the end of its
own process. The expansion budget is finite by design, so a loop written never
to end still ends — `KAOS_REBIS_RESTART=1` in `settings.env` has Kaos start the
next process in place when it does. A Rebis program has no I/O and cannot
relaunch itself, which is the property that makes the language safe to hand a
model; the host does it instead.

Ctrl-C, a kill, a crash: all of them are fine, and none of them lose ground.
`state/strategy.json` holds the incumbent, which is the bar the next round has to
beat, and the prompt journal replays every model call that already completed — so
a restart continues from the cut rather than from the beginning. Transient
provider and server failures are retried by Kaos with Fibonacci backoff; they do
not discard the research result or become a terminal pause.

`bin/immortal.sh` and `bin/immortal.plist` remain for the one thing no process
can do for itself: surviving a **reboot**. They are optional now rather than the
way to run this.

Market discovery is dynamic. At startup and sample renewal the system reads
Hyperliquid's complete active perpetual universe and public asset contexts, so
new listings become eligible without editing configuration. The least-tested
active ticket is scheduled next; liquidity breaks ties but never permanently
excludes a market.

`state/knowledge.sqlite3` is durable evidence memory across process restarts. It
stores observed markets, immutable dataset identities, experiment results,
promotion status, and cited web research;
`state/market-universe.json` is the readable latest market snapshot. Neither is
an execution path: the whole system remains paper-only.

Before candidate generation, a tool agent uses Kaos's native `web_search` and
`fetch` capabilities to gather current public information and persist source
URLs and summaries. Web material may motivate a hypothesis, but it cannot enter
the deterministic strategy function or replace frozen numerical backtest data.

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

| role | model | calls/round | purpose |
|---|---|---|---|
| dumb | `qwen3.8:27b` | — | bounded mechanical triage |
| cheap | `qwen3.8:27b` | 6 | the idea lenses |
| expert | `deepseek-r1:32b` | — | risk and research review |
| expensive | `deepseek-r1:32b` | 3 | the judgements a backtest cannot check |
| *ambient* (`settings.env`) | `qwen3.8:27b` | ~21 | tool agents, gates, arrows |

**Three of a round's thirty calls reason; twenty-seven work.** A tenth by call —
and roughly 40% by wall clock, because the reasoner is 3.6× slower per token and
writes more of them. Which of those is "the split" depends on what is scarce,
and here that is time.

Measured on this hardware, at a window of 8192:

| model | loaded | on GPU | speed |
|---|---|---|---|
| `qwen3.8:27b` | 18.2 GB | 76% | **10.1 tok/s** |
| `deepseek-r1:32b` | 22.3 GB | 70% | **2.8 tok/s** (load 55.6 s) |

**Where the reasoning sits matters more than the ratio.** Neither model fits the
16 GB card whole and they do not fit together, so every crossing is an eviction
and a load from disk. A 70/30 mix drawn per call would cross about twelve times
a round — eleven minutes spent moving weights and nothing else. Placed instead
where it is few and contiguous, it crosses three times.

`money/ideas` is the clearest case: its mediation runs on deepseek while the six
lenses beneath it stay on qwen, because routing is lexical and the inner
`money-cheap` wins for each branch. One reasoning call, six cheap ones, one
crossing.

**The lever, in the other direction.** If a round finishes fast enough that the
lenses are worth reasoning over, move `money-cheap` to deepseek: six more
reasoning calls, a tenth becomes three tenths by call, and the round grows by
roughly half an hour at the rates above. One line in `metabolism.rebis`. Measure
a round first — `ollama ps`, and the `note` Kaos prints when a model has been
displaced from the GPU, are what say where the time went.

### When the top rung fires

`money-expensive` is the only rung billed at a rate worth defending, so what
governs it is a property of the call rather than an argument about importance.
Both halves have to hold: **a backtest cannot catch a wrong answer here**, and
**a wrong answer costs more than the call**.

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

Everything else stays local — the tool agents, the 0/1 readings, and the risk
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

Anchored walk-forward, five folds by default. The sample is split into six
blocks: fold *k* trains on every preceding block and tests on the next unseen
block, so **each test block is a holdout exactly once** — the fold advances with
the round, and running out of folds is itself a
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
