import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import knowledge  # noqa: E402


class KnowledgeTest(unittest.TestCase):
    def payload(self):
        return [
            {"universe": [
                {"name": "BTC", "szDecimals": 5, "maxLeverage": 40},
                {"name": "NEW", "szDecimals": 1, "maxLeverage": 3},
                {"name": "OLD", "isDelisted": True},
            ]},
            [
                {"markPx": "10", "funding": "0.1", "openInterest": "2", "dayNtlVlm": "100"},
                {"markPx": "1", "funding": "0", "openInterest": "1", "dayNtlVlm": "5"},
                {},
            ],
        ]

    def test_sync_keeps_every_active_ticket_and_excludes_delisted(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "knowledge.sqlite3"
            rows = knowledge.sync_payload(self.payload(), db, now=1)
            self.assertEqual([row["symbol"] for row in rows], ["BTC", "NEW"])

    def test_scheduler_moves_to_the_least_tested_ticket(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "knowledge.sqlite3"
            knowledge.sync_payload(self.payload(), db, now=1)
            self.assertEqual(knowledge.next_ticket(db), "BTC")
            receipt = Path(directory) / "receipt.json"
            receipt.write_text(json.dumps({"symbol": "BTC", "strategy": "baseline",
                                           "annualized_return": 0.1}))
            knowledge.record_experiment(receipt, db)
            self.assertEqual(knowledge.next_ticket(db), "NEW")

    def test_dataset_identity_is_durable(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "knowledge.sqlite3"
            data = Path(directory) / "data.json"
            data.write_text(json.dumps({"sha256": "abc", "coin": "BTC",
                                        "interval": "1h", "bars": [{"t": 7}]}))
            knowledge.register_dataset(data, db)
            with knowledge.connect(db) as connection:
                self.assertEqual(connection.execute(
                    "SELECT symbol, last_bar_ms FROM datasets").fetchone(), ("BTC", 7))

    def test_native_web_research_citations_are_durable(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "knowledge.sqlite3"
            receipt = Path(directory) / "research.json"
            receipt.write_text(json.dumps({
                "symbol": "BTC", "query": "current BTC funding",
                "fetched_at": 123,
                "sources": [{"title": "Funding", "url": "https://example.test/funding",
                             "summary": "Hourly funding details."}],
            }))
            knowledge.register_research(receipt, db)
            with knowledge.connect(db) as connection:
                self.assertEqual(connection.execute(
                    "SELECT symbol,url FROM web_research").fetchone(),
                    ("BTC", "https://example.test/funding"))

    def test_promoted_experiment_is_marked_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "knowledge.sqlite3"
            knowledge.record_experiment_data({"symbol": "BTC", "strategy": "trial"}, db)
            knowledge.accept_latest("BTC", db)
            with knowledge.connect(db) as connection:
                self.assertEqual(connection.execute(
                    "SELECT accepted FROM experiments").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
