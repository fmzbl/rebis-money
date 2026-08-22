"""What this system must not get wrong.

Every test here corresponds to something that was actually broken. The audit
that produced them found a measurement protocol that selected on its own holdout,
a Sharpe inflated by up to 6x, risk limits that could not evaluate, and a
supervisor that looped forever without measuring anything.
"""
import ast
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REBIS_FILES = sorted(p for p in ROOT.glob("**/*.rebis") if "/.git/" not in str(p))


def code_only(path):
    """A Python file's executable source, with comments and docstrings removed.

    Grepping raw source for a pattern that is also DESCRIBED in a docstring
    matches the description. Every comment in this project explains what used to
    be wrong, so a test that greps text tests the prose.
    """
    tree = ast.parse(Path(path).read_text())
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def rebis_code_only(path):
    """Rebis source with `;` comment lines removed, for the same reason."""
    return "\n".join(line for line in Path(path).read_text().splitlines()
                      if not line.lstrip().startswith(";"))


def dataset(path, count=300, noisy=True):
    """A frozen fixture. `noisy` gives it enough variance to be measurable."""
    bars, price = [], 100.0
    for index in range(count):
        # A deterministic pseudo-random walk: no RNG, so the fixture is stable,
        # but enough movement that a crossover strategy actually trades.
        step = ((index * 7919) % 101 - 50) / 500.0 if noisy else 0.4
        price = max(1.0, price + step)
        bars.append({"t": index * 3_600_000, "o": f"{price:.4f}", "h": f"{price + 1:.4f}",
                     "l": f"{price - 1:.4f}", "c": f"{price + 0.05:.4f}", "v": "10"})
    digest = hashlib.sha256(json.dumps(bars, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    path.write_text(json.dumps({"bars": bars, "interval": "1h", "sha256": digest}))
    return digest


def backtest(spec, data, *extra):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(spec, handle)
        path = Path(handle.name)
    try:
        return subprocess.run([sys.executable, "bin/backtest.py", str(path), "--data", str(data), *extra],
                              cwd=ROOT, capture_output=True, text=True)
    finally:
        path.unlink(missing_ok=True)


class MeasurementTest(unittest.TestCase):
    def test_backtest_is_deterministic_and_frozen(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            first = backtest({"fast": 3, "slow": 8}, data, "--window", "train")
            second = backtest({"fast": 3, "slow": 8}, data, "--window", "train")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, second.stdout)
            self.assertIn("dataset_sha256", json.loads(first.stdout))

    def test_corrupt_dataset_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            payload = json.loads(data.read_text())
            payload["bars"][0]["c"] = "999"
            data.write_text(json.dumps(payload))
            result = backtest({}, data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("hash mismatch", result.stderr)

    def test_an_unfrozen_dataset_is_refused_rather_than_accepted(self):
        """A missing hash used to skip verification entirely, and the result was
        then stamped with a recomputed digest that authenticated the tampering."""
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            payload = json.loads(data.read_text())
            payload["bars"][5]["c"] = "999"
            del payload["sha256"]
            data.write_text(json.dumps(payload))
            result = backtest({"fast": 3, "slow": 8}, data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no sha256", result.stderr)

    def test_reordered_bars_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            payload = json.loads(data.read_text())
            payload["bars"][3], payload["bars"][9] = payload["bars"][9], payload["bars"][3]
            payload["sha256"] = hashlib.sha256(
                json.dumps(payload["bars"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            data.write_text(json.dumps(payload))
            result = backtest({"fast": 3, "slow": 8}, data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("strictly increasing", result.stderr)

    def test_sharpe_is_annualised_from_the_datasets_own_interval(self):
        """The old version multiplied per-TRADE returns by a hardcoded
        sqrt(24*365), inflating |Sharpe| by 4.6x-6.2x and worse the less a
        strategy traded. One real run reported -53.99."""
        with tempfile.TemporaryDirectory() as directory:
            hourly, daily = Path(directory) / "h.json", Path(directory) / "d.json"
            dataset(hourly)
            dataset(daily)
            payload = json.loads(daily.read_text())
            payload["interval"] = "1d"
            daily.write_text(json.dumps(payload))
            spec = {"fast": 3, "slow": 8}
            fast = json.loads(backtest(spec, hourly, "--window", "train").stdout)
            slow = json.loads(backtest(spec, daily, "--window", "train").stdout)
            self.assertNotEqual(fast["sharpe"], slow["sharpe"],
                                "the interval must change the annualisation")
            # sqrt(8760/365) = sqrt(24). Same bars, same returns, only the
            # declared frequency differs.
            self.assertAlmostEqual(fast["sharpe"] / slow["sharpe"], 24 ** 0.5, places=4)
            self.assertLess(abs(fast["sharpe"]), 20, "a plausible Sharpe, not -53.99")

    def test_every_metric_is_emitted_as_a_ratio_the_numeric_plane_can_read(self):
        """The Rebis numeric plane refuses decimals, so a measurement that has to
        reach a free comparison must arrive as `n/10000`."""
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            emit = Path(directory) / "score"
            result = backtest({"fast": 3, "slow": 8}, data, "--window", "train", "--emit", str(emit))
            self.assertEqual(result.returncode, 0, result.stderr)
            for metric in ("sharpe", "net_return", "annualized_return", "max_drawdown"):
                written = (emit / metric).read_text()
                self.assertRegex(written, r"^-?\d+/10000$", f"{metric} is not a ratio")
            for whole in ("bars", "trades", "degenerate"):
                self.assertRegex((emit / whole).read_text(), r"^-?\d+$")

    def test_funding_is_charged_for_every_bar_a_position_is_held(self):
        """It used to be charged once per closed trade, understating a long hold
        by the length of the hold — on a system whose idea generator is
        explicitly told to look at carry."""
        source = code_only(ROOT / "bin/backtest.py")
        self.assertIn("abs(desired) * FUNDING_PER_BAR", source)
        self.assertNotIn("2 * TAKER_FEE - FUNDING_PER_BAR", source)

    def test_a_degenerate_measurement_is_flagged_not_refused(self):
        """A noiseless window gives an enormous, arithmetically correct Sharpe.
        Reporting it as a failure would make it indistinguishable from a backtest
        that could not run; the cycle gates on the flag instead."""
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "ramp.json"
            dataset(data, noisy=False)
            result = backtest({"fast": 3, "slow": 8}, data, "--window", "train")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["degenerate"], 1)


class ProtocolTest(unittest.TestCase):
    def test_walk_forward_folds_do_not_overlap_their_training_windows(self):
        """Anchored walk-forward: fold k trains on everything before block k and
        is tested on block k, so each block is a holdout exactly once."""
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data, count=500)
            spec = {"fast": 3, "slow": 8}
            sizes = []
            for fold in (1, 2, 3, 4):
                train = json.loads(backtest(spec, data, "--window", "train",
                                            "--fold", str(fold), "--folds", "5").stdout)
                test = json.loads(backtest(spec, data, "--window", "test",
                                           "--fold", str(fold), "--folds", "5").stdout)
                sizes.append((train["bars"], test["bars"]))
                self.assertIn("walk-forward", test["protocol"])
            # Training grows with the fold; the test block stays one block wide.
            self.assertEqual(sorted(sizes), sizes, "training window must grow")
            self.assertEqual(len({size for _, size in sizes}), 1, "test blocks differ in size")

    def test_fold_zero_has_no_training_window_and_says_so(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            result = backtest({"fast": 3, "slow": 8}, data, "--window", "train",
                              "--fold", "0", "--folds", "5")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no preceding bars", result.stderr)

    def test_the_split_is_a_parameter_not_a_constant(self):
        """`SPLIT = 0.70` in this file meant the instrument decided the protocol.
        The protocol is a research judgement and belongs in the Rebis cycle."""
        module = ast.parse((ROOT / "bin/backtest.py").read_text())
        assigned = {target.id for node in module.body if isinstance(node, ast.Assign)
                    for target in node.targets if isinstance(target, ast.Name)}
        self.assertNotIn("SPLIT", assigned, "the split is a module constant again")
        # And two different splits of the same data must measure differently.
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "data.json"
            dataset(data)
            spec = {"fast": 3, "slow": 8}
            half = json.loads(backtest(spec, data, "--window", "train", "--split", "50").stdout)
            most = json.loads(backtest(spec, data, "--window", "train", "--split", "90").stdout)
            self.assertLess(half["bars"], most["bars"])
            self.assertIn("50%", half["protocol"])

    def test_nothing_in_python_selects_a_champion(self):
        """The central flaw: bin/evolve.py ranked candidates by their held-out
        score. Selection is now a Rebis judgement and no Python file may do it."""
        self.assertFalse((ROOT / "bin/evolve.py").exists(),
                         "bin/evolve.py selected on the holdout; it must stay deleted")
        for source in sorted((ROOT / "bin").glob("*.py")):
            body = code_only(source)
            self.assertNotIn("target_reached", body, f"{source.name} decides when to stop")
            self.assertNotIn("key=lambda", body, f"{source.name} ranks candidates")


class RebisTest(unittest.TestCase):
    def test_every_rebis_file_parses(self):
        checker = Path.home() / "code/rebis/target/debug/rebis"
        if not checker.exists():
            self.skipTest("no rebis binary to check with")
        for source in REBIS_FILES:
            with self.subTest(source.name):
                result = subprocess.run([str(checker), "check", str(source)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_no_source_names_a_model(self):
        """This program runs on whatever model the host is set to.

        It used to pin `ollama:qwen3.8:27b` in three places — here, an outer
        route in `main.rebis`, and once per role in `money/metabolism` — each
        naming one host by IP. Three pins meant choosing a model for a machine
        changed nothing, since the innermost route wins, and the program could
        only run on the network it was written on.
        """
        named = []
        for source in REBIS_FILES:
            for number, line in enumerate(rebis_code_only(source).splitlines(), 1):
                if "(/ " in line:
                    named.append(f"{source.relative_to(ROOT).as_posix()}:{number} {line.strip()}")
        self.assertEqual(named, [], "a route pins a model this host may not have")

    def test_the_settings_name_no_model_either(self):
        """A pin in `settings.env` would beat the host's own configuration, so
        unpinning the sources and leaving it here would change nothing."""
        settings = (ROOT / "settings.env").read_text()
        assignments = [line for line in settings.splitlines()
                       if line.strip().startswith("KAOS_MODEL")]
        self.assertEqual(assignments, [], "settings.env still pins a model")

    def test_the_roles_still_say_how_hard_to_think(self):
        """What the roles were FOR survives, because it was never the provider.

        Dropping the routes must not quietly drop the rungs with them: the four
        names are the only statement in this program of where its deliberation
        goes, and a rung is lexical — true on any host, readable from the page.
        """
        metabolism = rebis_code_only(ROOT / "modules/money/metabolism.rebis")
        for role, rung in [("money-expert", "high"), ("money-cheap", "low"),
                           ("money-dumb", "low"), ("money-expensive", "max")]:
            self.assertIn(f"(~ {role} (work) '(: {rung} ,work))", metabolism)
        self.assertIn("(: low", rebis_code_only(ROOT / "main.rebis"))

    def test_the_expensive_model_reaches_only_the_unmeasured_decisions(self):
        """`money-expensive` marks the judgements a backtest cannot
        catch: the self-rewrite, the file that rewrite targets, and the choice of
        which proposal a round is spent on. Everything a holdout can reject is
        allowed to be wrong and rejected, which is what the gates are for.

        The hot paths are named explicitly. The risk invariant runs after every
        arrow — fifteen times a round — and the measurement path runs twice per
        candidate; either one on a metered model turns a research loop into a
        bill."""
        used = {source.relative_to(ROOT).as_posix()
                for source in REBIS_FILES
                if "(money-expensive" in rebis_code_only(source)}
        self.assertEqual(used, {"modules/money/rewrite.rebis",
                                "modules/money/cycle.rebis",
                                "modules/money/ideas.rebis"})

        for name in ("risk", "bootstrap", "canon", "memory", "metrics"):
            with self.subTest(name):
                self.assertNotIn("money-expensive",
                                 rebis_code_only(ROOT / f"modules/money/{name}.rebis"),
                                 "these run many times a round and are mechanical")

        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        for macro in ("(~ c-run", "(~ c-baseline", "(~ c-adopt"):
            block = cycle[cycle.index(macro):]
            block = block[:block.index("\n  (~ ")] if "\n  (~ " in block else block
            with self.subTest(macro):
                self.assertNotIn("money-expensive", block,
                                 "pressing a button is not a judgement")

    def test_a_fan_out_under_the_expensive_role_is_demoted_branch_by_branch(self):
        """Routing is lexical: `(/ model E)` reaches every call inside E. The
        mediation in money/ideas is one call, but the six proposals beneath it
        are six — so wrapping the form alone would buy seven expensive calls
        instead of one. A nested role wins for its own subtree."""
        ideas = rebis_code_only(ROOT / "modules/money/ideas.rebis")
        block = ideas[ideas.index("(~ money-ideas"):]
        block = block[:block.index("\n  (~ ")] if "\n  (~ " in block else block
        self.assertIn("(money-expensive", block, "the choice is the funnel")
        self.assertEqual(block.count("(money-cheap (money-lens"), 6,
                         "every branch must be demoted, or it inherits the route")

    def test_a_role_is_useless_unless_the_module_defining_it_is_imported(self):
        """The roles were dead for the whole of this system's life: nothing
        imported money/metabolism, so `money-expert` resolved nowhere and every
        prompt ran on the session default."""
        for name in ("ideas", "cycle", "rewrite"):
            with self.subTest(name):
                source = rebis_code_only(ROOT / f"modules/money/{name}.rebis")
                self.assertIn("(# money/metabolism)", source,
                              "a role symbol needs the module that binds it")

    def test_preflight_checks_the_binaries_the_current_route_needs(self):
        """Preflight must track the current local route rather than retaining
        a stale requirement for a provider CLI the program no longer uses."""
        bootstrap = rebis_code_only(ROOT / "modules/money/bootstrap.rebis")
        preflight = bootstrap[bootstrap.index("(~ money-preflight"):]
        preflight = preflight[:preflight.index("\n  (~ ")]
        self.assertIn("command -v rebis", preflight)
        self.assertIn("command -v node", preflight)
        self.assertNotIn("command -v claude", preflight)
        self.assertIn("BROKEN", preflight)

    def test_the_entry_point_is_rebis_and_imports_the_cycle(self):
        """1082 of 1124 lines of Rebis were unreachable: the entry point imported
        only the role macros, so every guard the design describes was dead."""
        entry = ROOT / "main.rebis"
        self.assertTrue(entry.exists(), "main.rebis is the entry point")
        self.assertIn("(# money/cycle)", entry.read_text())
        self.assertFalse((ROOT / "money.rebis").exists(), "renamed to main.rebis")

    def test_nothing_outside_rebis_orchestrates_the_run(self):
        """A shell wrapper was checking preconditions, retrying, and driving the
        search — so the program could be started without any of it. There is no
        wrapper now, and the preconditions are the program's own first step."""
        self.assertFalse((ROOT / "run.sh").exists(), "run.sh drove the search")
        self.assertEqual(list(ROOT.glob("*.sh")), [], "no shell entry point")
        bootstrap = rebis_code_only(ROOT / "modules/money/bootstrap.rebis")
        self.assertIn("money-preflight", bootstrap)
        # The checkpoint that lets a self-rewriting system recover safely.
        self.assertIn("git status --porcelain", bootstrap)
        self.assertIn("git commit", bootstrap)
        self.assertIn("Do NOT refuse", bootstrap)

    def test_a_ratio_literal_is_written_as_a_ratio(self):
        """`(1 ([reciprocal] 10))` parses as a CALL to a macro named `1`, so
        every risk limit written that way was a diagnostic rather than a number.
        The plane reads `1/10` directly."""
        for source in REBIS_FILES:
            with self.subTest(source.name):
                self.assertNotRegex(rebis_code_only(source), r"\(\d+ \(\[reciprocal\]",
                                    "a numeral in head position is a macro call")

    def test_the_protected_list_names_the_real_entry_point(self):
        """The list is text in a prompt, so a rename that forgets it silently
        unprotects the file. Renaming money.rebis to main.rebis did exactly that,
        and a live run then appended to the entry point."""
        protected = rebis_code_only(ROOT / "modules/money/rewrite.rebis")
        block = protected[protected.index("(~ w-protected"):]
        block = block[:block.index("\n  (~ ")]
        self.assertIn("main.rebis", block, "the entry point must be protected")
        self.assertNotIn("money.rebis", block, "stale name from before the rename")
        # The preflight holds the dirty-tree guard, so it is a limit too.
        self.assertIn("bootstrap.rebis", block)
        for named in ("risk.rebis", "authority.rebis"):
            self.assertIn(named, block)

    def test_only_findings_earn_a_dream(self):
        """`!` puts a line in the record permanently, and the record is what `?`
        searches and `+` frames with — so every dream is paid for again by every
        later prompt. Checkpoints and command receipts used to be dreamed."""
        bootstrap = rebis_code_only(ROOT / "modules/money/bootstrap.rebis")
        checkpoint = bootstrap[bootstrap.index("(~ money-checkpoint"):]
        self.assertNotIn("m-keep", checkpoint[:checkpoint.index("\n  (~ ") if "\n  (~ " in checkpoint else len(checkpoint)],
                         "a checkpoint is operational, not a finding")
        # The dreams that remain are the two that a later run is worse without.
        memory = rebis_code_only(ROOT / "modules/money/memory.rebis")
        self.assertIn("m-keep", memory, "findings and corrections are dreamed")

    def test_raw_measurement_output_never_becomes_evidence(self):
        """A backtest answers with an exit status and a line of JSON. Fired
        outside a space that lands in the record, so a later flashback wades
        through it and every framed prompt pays for it by the token.

        Expressed with `std/context` rather than by hand: `std-performed` runs the
        work and crosses a free acknowledgement, `std-obtained` crosses the exact
        value from disk. Both forget the receipt."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        measure = cycle[cycle.index("(~ c-measure-both"):]
        measure = measure[:measure.index("\n  (~ ")]
        self.assertIn("std-performed", measure, "receipts must be forgotten")
        self.assertNotIn("(m-do", measure, "the measurement must go through a space")

        baseline = cycle[cycle.index("(~ c-baseline"):]
        baseline = baseline[:baseline.index("\n  (~ ")] if "\n  (~ " in baseline else baseline
        self.assertIn("std-obtained", baseline,
                      "a baseline is one obtained quantity, not a report about one")

    def test_the_library_owns_the_context_vocabulary(self):
        """These shapes were hand-rolled here before `std/context` existed. A
        local copy of a library form drifts from it, and the drift is invisible
        because both still parse."""
        canon = rebis_code_only(ROOT / "modules/money/canon.rebis")
        self.assertIn("(# std/context)", canon)
        for source in REBIS_FILES:
            with self.subTest(source.name):
                self.assertNotIn("(~ m-quiet", rebis_code_only(source),
                                 "std-imagined replaced this")

    def test_the_loop_never_ends_and_asks_nothing(self):
        """It runs until a person stops it. No completion report, no target to
        reach — the bar is the incumbent's own return, which moves every time it
        is beaten — and no `(&)` anywhere a run can reach."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        self.assertNotIn("c-report", cycle, "a loop with no end has no final report")
        # Nothing in the reachable graph may block on a person.
        reachable = ["main.rebis"] + [
            f"modules/money/{name}.rebis" for name in
            ("cycle", "canon", "metrics", "memory", "ideas", "risk", "rewrite", "bootstrap")
        ]
        for name in reachable:
            with self.subTest(name):
                self.assertNotIn("(&)", rebis_code_only(ROOT / name),
                                 "a blocking obtain makes the run non-autonomous")
        # authority.rebis holds the one `(&)` and must stay unimported.
        self.assertIn("(&)", rebis_code_only(ROOT / "modules/money/authority.rebis"))
        for name in reachable:
            self.assertNotIn("(# money/authority)", rebis_code_only(ROOT / name))

    def test_renewal_cannot_spin_without_new_data(self):
        """A first version answered `1` unconditionally and the loop reset the
        fold walk on whatever it got — so a fetch that produced nothing new sent
        it round again immediately, measuring the same spent bars and draining the
        expansion budget with no work and no wall clock.

        The wait lives in the renewal, which is the only place that can sleep, and
        it crosses the new dataset's HASH so the loop cannot advance without
        evidence that the sample actually moved."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        renew = cycle[cycle.index("(~ c-renew"):]
        renew = renew[:renew.index("\n  (~ ")] if "\n  (~ " in renew else renew
        self.assertIn("std-obtained", renew,
                      "renewal must cross a value, not an unconditional 1")
        self.assertIn("state/renewed", renew, "the hash is the evidence of progress")
        self.assertIn("sleep", renew, "the loop's speed limit is the data's arrival rate")
        self.assertNotIn("std-performed", renew,
                         "std-performed always answers 1, which is what spun")

    def test_the_incumbent_is_a_file_so_a_kill_cannot_lose_it(self):
        """The bar to beat has to survive being stopped, or a restart re-earns
        ground it already had. Nothing but a surviving candidate may set it."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        self.assertIn("(~ c-adopt", cycle)
        self.assertIn("state/strategy.json", cycle)
        adopt = cycle[cycle.index("(~ c-adopt"):]
        adopt = adopt[:adopt.index("\n  (~ ")]
        self.assertIn("logs/ledger.jsonl", adopt, "a long run needs a readable account")

    def test_an_accumulating_subject_is_compacted_every_round(self):
        """Every round adds a `strategy …` line, and the idea generator reads that
        subject before proposing. Unbounded, the generator ends up framed with
        rounds of superseded steps competing with the recall it needs."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        self.assertIn("(std-compacted strategy)", cycle)

    def test_measurements_reach_the_plane_without_a_model(self):
        """A number that decides something must not be retyped by a model. The
        cycle obtains it from disk with `&:` instead of asking for it."""
        cycle = rebis_code_only(ROOT / "modules/money/cycle.rebis")
        self.assertIn("(&: ($ \"state/score/", cycle)
        self.assertNotIn("(n-of", cycle, "n-of asks a model to restate a number")


class SafetyTest(unittest.TestCase):
    def test_nothing_under_state_is_tracked_by_git(self):
        """`money/rewrite` reverts a bad rewrite with `git checkout -- .`, which
        restores every tracked file. A tracked champion would therefore be rolled
        back by the operation meant to protect the run from a bad rewrite — losing
        the high-water mark at the moment the system was defending it.

        `state/strategy.json` and `state/candidate.json` were tracked."""
        listed = subprocess.run(["git", "ls-files", "state/"], cwd=ROOT,
                                capture_output=True, text=True)
        if listed.returncode != 0:
            self.skipTest("not a git checkout")
        self.assertEqual(listed.stdout.strip(), "",
                         "a revert would roll these back with the code")

    def test_no_live_order_path(self):
        result = subprocess.run([sys.executable, "bin/execute.py"], cwd=ROOT,
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("paper", result.stderr)

    def test_a_dirty_tree_is_checkpointed_before_anything_can_revert_over_it(self):
        """`money/rewrite` undoes a bad rewrite with `git checkout -- .`, which on
        a tree with uncommitted work in it destroys that work. It cannot tell a
        change it made from a change a person made, so preflight checkpoints
        all existing work before the autonomous rewrite begins."""
        rewrite = rebis_code_only(ROOT / "modules/money/rewrite.rebis")
        self.assertIn("git checkout -- .", rewrite, "the hazard this guards")
        preflight = rebis_code_only(ROOT / "modules/money/bootstrap.rebis")
        self.assertIn("git status --porcelain", preflight)
        self.assertIn("git add -A", preflight)
        self.assertIn("checkpoint: uncommitted", preflight)
        self.assertIn("work found at preflight", preflight)
        entry = rebis_code_only(ROOT / "main.rebis")
        self.assertIn("(money-preflight)", entry, "preflight must gate the run")
        self.assertIn("(money-may-start ready)", entry)

    def test_healthcheck_quarantines_a_torn_state_file(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state"
            state.mkdir()
            (state / "evolution.json").write_text("not json")
            (state / "phase").write_text("nonsense")
            environment = {**__import__("os").environ, "REBIS_MONEY_STATE": str(state)}
            result = subprocess.run([sys.executable, "bin/healthcheck.py"], cwd=ROOT,
                                    env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((state / "evolution.json").exists())
            self.assertTrue(any(state.glob("evolution.corrupt-*.json")))
            self.assertFalse((state / "phase").exists(), "an unknown phase is a torn write")

    def test_benchmark_reports_a_missing_champion_instead_of_crashing(self):
        """It raised `KeyError: 'test'` against the shipped state file — and the
        cycle reads 0 when the benchmark fails, so the incumbent silently became
        zero and every candidate beat it."""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "bin/benchmark.py"], cwd=directory,
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr, "it must report, not crash")
            self.assertNotIn("KeyError", result.stderr)
        # And the champion file the repository ships must be readable as a spec.
        source = code_only(ROOT / "bin/benchmark.py")
        self.assertNotIn("record['test']", source)


if __name__ == "__main__":
    unittest.main()
