import json
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from avito_monitor.adapters.storage import get_listing_evaluation, init_db
from avito_monitor.analysis.models import ListingEvaluation

from test_cli import prepare_workspace


RESEARCH = {
    "product_key": "cougar-gle-850w",
    "summary": "Обзор модели",
    "sources": [{"url": "https://example.test/review", "finding": "Тест нагрузки"}],
}
EVALUATION = {
    "listing_id": "1",
    "listing_version": 1,
    "detail_version": 1,
    "product_key": RESEARCH["product_key"],
    "decision": "clarify",
    "reason": "Нужно уточнить комплектность",
}


class AnalysisCLITest(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)

    def run_cli(self, *args, payload=None):
        return subprocess.run(
            [sys.executable, "-m", "avito_monitor.main", *args],
            cwd=self.workspace,
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )

    def test_missing_research_returns_null_without_creating_database(self):
        result = self.run_cli("research", "get", "missing")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "null\n")
        self.assertEqual(result.stderr, "")
        self.assertFalse((self.workspace / "data").exists())

    def populate_listings(self):
        prepare_workspace(self.workspace)
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        # Analysis commands must work without the search/MCP configuration.
        (self.workspace / "config.yaml").unlink()

    def test_saves_and_reuses_research_for_several_listings(self):
        self.populate_listings()
        first = {"research": [RESEARCH], "evaluations": [EVALUATION]}
        second = {"research": [], "evaluations": [{**EVALUATION, "listing_id": "5"}]}
        saved = self.run_cli("analysis", "save", payload=json.dumps(first))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(saved.stderr, "")
        self.assertEqual(json.loads(saved.stdout), {"research_saved": 1, "evaluations_saved": 1})

        saved = self.run_cli("analysis", "save", payload=json.dumps(second))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(saved.stderr, "")
        self.assertEqual(json.loads(saved.stdout), {"research_saved": 0, "evaluations_saved": 1})

        result = self.run_cli("research", "get", RESEARCH["product_key"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            json.loads(result.stdout),
            {**RESEARCH, "strengths": [], "weaknesses": [], "known_issues": []},
        )
        with closing(init_db(self.workspace / "data/avito.db")) as db:
            for listing_id in ("1", "5"):
                self.assertEqual(
                    get_listing_evaluation(db, listing_id, 1, 1),
                    ListingEvaluation.model_validate({**EVALUATION, "listing_id": listing_id}),
                )

    def test_invalid_input_returns_only_diagnostics_and_creates_no_database(self):
        invalid_payloads = [
            "{",
            json.dumps({"research": []}),
            json.dumps({"research": [], "evaluations": [], "unexpected": True}),
            json.dumps({"research": [RESEARCH], "evaluations": [{**EVALUATION, "decision": "buy"}]}),
            json.dumps({"research": [], "evaluations": [{**EVALUATION, "listing_version": True}]}),
            json.dumps({"research": [], "evaluations": [{**EVALUATION, "detail_version": 0}]}),
        ]
        (self.workspace / "data").mkdir()
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                result = self.run_cli("analysis", "save", payload=payload)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("validation error", result.stderr)
                self.assertFalse((self.workspace / "data/avito.db").exists())

    def test_foreign_key_failure_rolls_back_research_and_earlier_evaluation(self):
        self.populate_listings()
        payload = {
            "research": [RESEARCH],
            "evaluations": [EVALUATION, {**EVALUATION, "detail_version": 2}],
        }
        result = self.run_cli("analysis", "save", payload=json.dumps(payload))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("FOREIGN KEY constraint failed", result.stderr)

        result = self.run_cli("research", "get", RESEARCH["product_key"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "null\n")
        with closing(init_db(self.workspace / "data/avito.db")) as db:
            self.assertIsNone(get_listing_evaluation(db, "1", 1, 1))
