import json
import os
import sqlite3
import subprocess
import sys
import sysconfig
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


FAKE_MCP = Path(__file__).with_name("fake_mcp.py").resolve()
SOURCE_ENTRY = FAKE_MCP.parents[1] / "src/avito_monitor/main.py"
EXPECTED_CANDIDATES = [
    {
        "id": "1",
        "listing_version": 1,
        "detail_version": 1,
        "title": "Объявление 1",
        "price": 10000,
        "is_reserved": False,
        "params": {"Мощность": "500 Вт"},
        "description": "Описание 1",
        "url": "https://example.test/1",
    },
    {
        "id": "5",
        "listing_version": 1,
        "detail_version": 1,
        "title": "Объявление 5",
        "price": None,
        "is_reserved": True,
        "params": {"Мощность": "не указана"},
        "description": "Описание 5",
        "url": "https://example.test/5",
    },
]


def prepare_workspace(workspace: Path) -> None:
    (workspace / "data").mkdir()
    config = {
        "mcp": {"command": sys.executable, "args": [str(FAKE_MCP)]},
        "search": {"queries": ["первый", "второй"], "price_max": 10000},
        "enrichment": {"max_requests_per_run": 6},
        "filters": {"min_power_w": 500},
    }
    # JSON is a subset of YAML.
    (workspace / "config.yaml").write_text(json.dumps(config), encoding="utf-8")


class CLITest(unittest.TestCase):
    def test_module_filters_and_exports_listing_details(self):
        self.assert_cli([sys.executable, "-m", "avito_monitor.main"])

    def test_installed_console_script_runs_monitor(self):
        script = "avito-monitor.exe" if os.name == "nt" else "avito-monitor"
        self.assert_cli([Path(sysconfig.get_path("scripts")) / script])

    def test_source_script_runs_without_installing_package(self):
        # -S skips editable-install .pth files; only dependencies are on PYTHONPATH.
        self.assert_cli(
            [sys.executable, "-S", SOURCE_ENTRY],
            env={**os.environ, "PYTHONPATH": sysconfig.get_path("purelib")},
        )

    def assert_cli(self, command, *, env=None):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            prepare_workspace(workspace)
            result = subprocess.run(
                command,
                cwd=workspace,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                json.dumps(EXPECTED_CANDIDATES, ensure_ascii=False) + "\n",
            )
            self.assertEqual(
                [line for line in result.stderr.splitlines() if line.startswith("Rejected:")],
                [
                    "Rejected: POWER_TOO_LOW",
                    "Rejected: PRICE_TOO_HIGH",
                    "Rejected: POWER_TOO_LOW, PRICE_TOO_HIGH",
                ],
            )
            self.assertIn("Duplicates: 1", result.stderr)
            self.assertEqual(
                (workspace / "enrichment.log").read_text(encoding="utf-8").splitlines(),
                ["1", "2", "3", "4", "5", "6"],
            )
            with closing(sqlite3.connect(workspace / "data/avito.db")) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT listing_id, consecutive_failures FROM enrichment_state "
                        "ORDER BY listing_id"
                    ).fetchall(),
                    [("1", 0), ("2", 0), ("3", 0), ("4", 0), ("5", 0), ("6", 1)],
                )
