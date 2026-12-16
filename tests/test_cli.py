from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ALERTS_SCRIPT = PROJECT_ROOT / "alerts.py"


class TestCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def _run_cli(self, csv_path: Path, rules_path: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ALERTS_SCRIPT), str(csv_path), str(rules_path)],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_sample_dataset_produces_exact_expected_output(self) -> None:
        result = self._run_cli(
            PROJECT_ROOT / "disk_usage.csv",
            PROJECT_ROOT / "rules.json",
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "2026-09-03 1 db-prod-01 utilization_pct >= 85%",
                "2026-09-05 2 app-node-02 daily_growth_gb >= 40GB (2d)",
                "2026-09-06 3 db-prod-01 days_to_full <= 5d (4d)",
                "2026-09-08 4 app-node-02 inode_divergence >= 25%",
            ],
        )

    def test_no_alerts_produces_completely_empty_stdout(self) -> None:
        csv_path = Path(self.temp_dir.name) / "quiet.csv"
        csv_path.write_text(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,db-01,100,1000,10\n",
            encoding="utf-8",
        )
        rules_path = Path(self.temp_dir.name) / "rules.json"
        rules_path.write_text(
            '[{"id":"1","host":"db-01","type":"utilization_pct","threshold_pct":85,"hysteresis_pct":3}]',
            encoding="utf-8",
        )
        result = self._run_cli(csv_path, rules_path)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_missing_file_returns_nonzero_and_stderr(self) -> None:
        rules_path = Path(self.temp_dir.name) / "rules.json"
        rules_path.write_text("[]", encoding="utf-8")
        result = self._run_cli(
            Path(self.temp_dir.name) / "does_not_exist.csv",
            rules_path,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("not found", result.stderr.lower())

    def test_invalid_rules_returns_nonzero_and_stderr_without_traceback(self) -> None:
        csv_path = Path(self.temp_dir.name) / "usage.csv"
        csv_path.write_text(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,db-01,900,1000,10\n",
            encoding="utf-8",
        )
        rules_path = Path(self.temp_dir.name) / "bad_rules.json"
        rules_path.write_text(
            '[{"id":"1","host":"db-01","type":"unknown_type"}]',
            encoding="utf-8",
        )
        result = self._run_cli(csv_path, rules_path)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(result.stderr.strip())

    def test_adversarial_unseen_multihost_shuffled_dataset(self) -> None:
        csv_path = Path(self.temp_dir.name) / "unseen.csv"
        # Deliberately out of chronological order and interleaved across 3 hosts
        csv_path.write_text(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-10-09,cache-03,195,200,40\n"
            "2026-10-05,web-01,180,200,20\n"
            "2026-10-06,ml-gpu-01,500,1000,65.5\n"
            "2026-10-01,web-01,161,200,20\n"
            "2026-10-08,cache-03,190,200,40\n"
            "2026-10-02,ml-gpu-01,500,1000,65.4\n"
            "2026-10-03,cache-03,175,200,40\n"
            "2026-10-04,web-01,155.9,200,20\n"
            "2026-10-01,cache-03,150,200,40\n"
            "2026-10-05,ml-gpu-01,500,1000,65.0\n"
            "2026-10-06,cache-03,160,200,40\n"
            "2026-10-02,web-01,156,200,20\n"
            "2026-10-10,cache-03,200,500,40\n"
            "2026-10-01,ml-gpu-01,500,1000,70.0\n"
            "2026-10-07,cache-03,175,200,40\n"
            "2026-10-03,web-01,180,200,20\n"
            "2026-10-04,ml-gpu-01,500,1000,66.0\n"
            "2026-10-02,cache-03,162.5,200,40\n"
            "2026-10-05,cache-03,190,200,40\n",
            encoding="utf-8",
        )
        rules_path = Path(self.temp_dir.name) / "unseen_rules.json"
        rules_path.write_text(
            "[\n"
            '  {"id":"10","host":"web-01","type":"utilization_pct","threshold_pct":80.5,"hysteresis_pct":2.5},\n'
            '  {"id":"2","host":"web-01","type":"utilization_pct","threshold_pct":90,"hysteresis_pct":5},\n'
            '  {"id":"a-growth","host":"cache-03","type":"daily_growth_gb","min_delta_gb":12.5,"streak_days":2},\n'
            '  {"id":"b-forecast","host":"cache-03","type":"days_to_full","lookback_days":3,"max_days_left":4},\n'
            '  {"id":"c-inode","host":"ml-gpu-01","type":"inode_divergence","min_gap_pct":15.5},\n'
            '  {"id":"z-absent","host":"ghost-host","type":"utilization_pct","threshold_pct":50,"hysteresis_pct":5}\n'
            "]\n",
            encoding="utf-8",
        )
        result = self._run_cli(csv_path, rules_path)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "2026-10-01 10 web-01 utilization_pct >= 80.5%",
                "2026-10-03 2 web-01 utilization_pct >= 90%",
                "2026-10-03 a-growth cache-03 daily_growth_gb >= 12.5GB (2d)",
                "2026-10-05 10 web-01 utilization_pct >= 80.5%",
                "2026-10-05 2 web-01 utilization_pct >= 90%",
                "2026-10-06 c-inode ml-gpu-01 inode_divergence >= 15.5%",
                "2026-10-08 a-growth cache-03 daily_growth_gb >= 12.5GB (2d)",
                "2026-10-09 b-forecast cache-03 days_to_full <= 4d (3d)",
            ],
        )


if __name__ == "__main__":
    unittest.main()
