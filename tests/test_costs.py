"""Execution costs are part of every backtest result, not optional metadata."""
import importlib.util
import sys
import unittest
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class EngineCostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = load_module("rebis_engine_cost_test", "bin/engine.py")

    def test_portfolio_reports_costs_for_taken_fills_only(self):
        Fill = self.engine.Fill
        taken = Fill("long", 0, 10, 1.0, 0.1, "tp",
                     fee_r=0.10, slippage_r=0.05, funding_r=0.02)
        skipped = Fill("long", 1, 9, 1.0, 0.1, "tp",
                       fee_r=99, slippage_r=99, funding_r=99)
        result = self.engine.simulate([taken, skipped], 1, 1, 1,
                                      margin_cap=False)
        # One percent of the initial $10k is risked: $100.
        self.assertAlmostEqual(result["feesPaid"], 10.0)
        self.assertAlmostEqual(result["slippageCost"], 5.0)
        self.assertAlmostEqual(result["fundingPaid"], 2.0)
        self.assertEqual(result["taken"], 1)
        self.assertEqual(result["skipped"], 1)

    def test_published_cost_model_is_nonzero(self):
        self.assertGreater(self.engine.FEE_PCT, 0)
        self.assertGreater(self.engine.SLIPPAGE_PCT, 0)
        self.assertGreater(self.engine.FUNDING_PCT_PER_HOUR, 0)

    def test_candidate_plan_is_wired_into_inherited_backtest(self):
        measure = load_module("rebis_measure_candidate_test", "bin/measure.py")
        with tempfile.NamedTemporaryFile("w", suffix=".py") as candidate:
            candidate.write("calls = 0\n"
                            "def plan(candles, cfg):\n"
                            "    global calls\n"
                            "    calls += 1\n"
                            "    return None\n")
            candidate.flush()
            custom = measure.load_engine(candidate.name)
            candles = [{"time": i * 3600, "open": 100, "high": 101,
                        "low": 99, "close": 100, "volume": 1}
                       for i in range(130)]
            custom.backtest(candles, self.engine.cfg_with())
            self.assertGreater(custom.calls, 0)

    def test_train_and_test_use_disjoint_walk_forward_windows(self):
        measure = load_module("rebis_measure_window_test", "bin/measure.py")
        seen = []

        class FakeEngine:
            __file__ = "fake"

            @staticmethod
            def backtest(candles, cfg):
                seen.append((candles[0]["time"], candles[-1]["time"]))
                return []

        symbol, interval, bars = "AUDIT", "1h", 3000
        path = measure.CACHE / f"{symbol}-{interval}-{bars}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(__import__("json").dumps([
            {"time": i * 3600, "open": 100, "high": 101, "low": 99,
             "close": 100, "volume": 1} for i in range(bars)
        ]))
        combo = {"symbols": [symbol], "legs": [{"interval": interval,
                                                  "bars": bars}]}
        try:
            measure.score(combo, [symbol], 1, 5, FakeEngine(), "train")
            measure.score(combo, [symbol], 1, 5, FakeEngine(), "test")
        finally:
            path.unlink(missing_ok=True)
        self.assertLess(seen[0][1], seen[1][0])


if __name__ == "__main__":
    unittest.main()
