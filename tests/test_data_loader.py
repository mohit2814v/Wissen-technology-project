from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from data_loader import ValidationError, load_rules, load_usage_records
from models import (
    DailyGrowthRule,
    DaysToFullRule,
    InodeDivergenceRule,
    UtilizationRule,
)


class TestLoadUsageRecords(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def _write_csv(self, content: str, name: str = "usage.csv") -> Path:
        path = Path(self.temp_dir.name) / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_valid_csv_with_decimals_and_extra_named_column(self) -> None:
        path = self._write_csv(
            "date,host,used_gb,total_gb,inode_pct,region\n"
            "2026-09-02,db-prod-01,790.5,1000.0,64.25,ap-south-1\n"
            "2026-09-01,app-node-02,0,500,0,eu-west-1\n"
        )
        records = load_usage_records(path)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].date, date(2026, 9, 2))
        self.assertEqual(records[0].host, "db-prod-01")
        self.assertEqual(records[0].used_gb, Decimal("790.5"))
        self.assertEqual(records[0].total_gb, Decimal("1000.0"))
        self.assertEqual(records[0].inode_pct, Decimal("64.25"))
        self.assertEqual(records[1].used_gb, Decimal("0"))

    def test_valid_csv_with_utf8_bom_and_permuted_columns(self) -> None:
        path = Path(self.temp_dir.name) / "bom_permuted.csv"
        path.write_bytes(
            b"\xef\xbb\xbfhost,inode_pct,date,total_gb,used_gb\n"
            b"db-prod-01,64.0,2026-09-02,1000,790\n"
        )
        records = load_usage_records(path)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].host, "db-prod-01")
        self.assertEqual(records[0].date, date(2026, 9, 2))
        self.assertEqual(records[0].used_gb, Decimal("790"))

    def test_missing_csv_file_raises_validation_error(self) -> None:
        with self.assertRaises(ValidationError):
            load_usage_records(Path(self.temp_dir.name) / "nonexistent.csv")

    def test_empty_csv_file_raises_validation_error(self) -> None:
        path = self._write_csv("")
        with self.assertRaises(ValidationError):
            load_usage_records(path)

    def test_header_only_csv_raises_validation_error(self) -> None:
        path = self._write_csv("date,host,used_gb,total_gb,inode_pct\n")
        with self.assertRaises(ValidationError):
            load_usage_records(path)

    def test_missing_required_columns_raises_validation_error(self) -> None:
        path = self._write_csv(
            "date,host,used_gb,total_gb\n"
            "2026-09-01,db-01,100,1000\n"
        )
        with self.assertRaises(ValidationError):
            load_usage_records(path)

    def test_ragged_csv_row_raises_validation_error(self) -> None:
        too_many = self._write_csv(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,db-01,100,1000,50,extra\n",
            "many.csv",
        )
        with self.assertRaises(ValidationError):
            load_usage_records(too_many)

        too_few = self._write_csv(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,db-01,100,1000\n",
            "few.csv",
        )
        with self.assertRaises(ValidationError):
            load_usage_records(too_few)

    def test_missing_host_raises_validation_error(self) -> None:
        path = self._write_csv(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,   ,100,1000,50\n"
        )
        with self.assertRaises(ValidationError):
            load_usage_records(path)

    def test_invalid_or_non_iso_date_raises_validation_error(self) -> None:
        for bad_date in ["2026-9-1", "2026/09/01", "2026-02-30", "not-a-date", "20260901"]:
            path = self._write_csv(
                "date,host,used_gb,total_gb,inode_pct\n"
                f"{bad_date},db-01,100,1000,50\n",
                "bad_date.csv",
            )
            with self.subTest(bad_date=bad_date):
                with self.assertRaises(ValidationError):
                    load_usage_records(path)

    def test_invalid_numeric_values_nan_and_infinity_rejected(self) -> None:
        bad_rows = [
            "2026-09-01,db-01,,1000,50",
            "2026-09-01,db-01,abc,1000,50",
            "2026-09-01,db-01,NaN,1000,50",
            "2026-09-01,db-01,Infinity,1000,50",
            "2026-09-01,db-01,1_00,1000,50",
            "2026-09-01,db-01,100,1000,inf",
        ]
        for idx, row in enumerate(bad_rows):
            path = self._write_csv(
                f"date,host,used_gb,total_gb,inode_pct\n{row}\n",
                f"bad_num_{idx}.csv",
            )
            with self.subTest(row=row):
                with self.assertRaises(ValidationError):
                    load_usage_records(path)

    def test_domain_bounds_on_disk_and_inodes_rejected(self) -> None:
        bad_rows = [
            "2026-09-01,db-01,-1,1000,50",      # negative used_gb
            "2026-09-01,db-01,0,0,50",          # zero total_gb
            "2026-09-01,db-01,100,-500,50",     # negative total_gb
            "2026-09-01,db-01,1001,1000,50",    # used_gb > total_gb
            "2026-09-01,db-01,100,1000,-0.1",   # inode_pct < 0
            "2026-09-01,db-01,100,1000,100.1",  # inode_pct > 100
        ]
        for idx, row in enumerate(bad_rows):
            path = self._write_csv(
                f"date,host,used_gb,total_gb,inode_pct\n{row}\n",
                f"bounds_{idx}.csv",
            )
            with self.subTest(row=row):
                with self.assertRaises(ValidationError):
                    load_usage_records(path)

    def test_duplicate_date_host_rejected(self) -> None:
        path = self._write_csv(
            "date,host,used_gb,total_gb,inode_pct\n"
            "2026-09-01,db-01,500,1000,50\n"
            "2026-09-01,db-01,510,1000,51\n"
        )
        with self.assertRaises(ValidationError):
            load_usage_records(path)


class TestLoadRules(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def _write_json(self, content: str, name: str = "rules.json") -> Path:
        path = Path(self.temp_dir.name) / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_valid_rules_all_four_types_and_empty_array(self) -> None:
        empty_path = self._write_json("[]", "empty.json")
        self.assertEqual(load_rules(empty_path), [])

        path = self._write_json(
            '['
            '{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":85,"hysteresis_pct":3},'
            '{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":40.5,"streak_days":2},'
            '{"id":"3","host":"h2","type":"days_to_full","lookback_days":4,"max_days_left":5},'
            '{"id":"4","host":"h2","type":"inode_divergence","min_gap_pct":25}'
            ']'
        )
        rules = load_rules(path)
        self.assertEqual(
            rules,
            [
                UtilizationRule("1", "h1", Decimal("85"), Decimal("3")),
                DailyGrowthRule("2", "h1", Decimal("40.5"), 2),
                DaysToFullRule("3", "h2", 4, Decimal("5")),
                InodeDivergenceRule("4", "h2", Decimal("25")),
            ],
        )

    def test_missing_or_invalid_json_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            load_rules(Path(self.temp_dir.name) / "missing.json")

        bad_syntax = self._write_json("{not valid json")
        with self.assertRaises(ValidationError):
            load_rules(bad_syntax)

    def test_non_array_or_non_object_rule_rejected(self) -> None:
        for payload in ['{"id":"1"}', '["bad"]']:
            path = self._write_json(payload)
            with self.assertRaises(ValidationError):
                load_rules(path)

    def test_unknown_rule_type_and_missing_fields_rejected(self) -> None:
        unknown = self._write_json(
            '[{"id":"1","host":"h1","type":"cpu_pct","threshold_pct":90}]',
            "unknown.json",
        )
        with self.assertRaises(ValidationError):
            load_rules(unknown)

        missing_param = self._write_json(
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":85}]',
            "missing_param.json",
        )
        with self.assertRaises(ValidationError):
            load_rules(missing_param)

    def test_duplicate_rule_ids_rejected(self) -> None:
        path = self._write_json(
            '['
            '{"id":"1","host":"h1","type":"inode_divergence","min_gap_pct":25},'
            '{"id":"1","host":"h2","type":"inode_divergence","min_gap_pct":20}'
            ']'
        )
        with self.assertRaises(ValidationError):
            load_rules(path)

    def test_booleans_and_invalid_numeric_types_rejected(self) -> None:
        bad_payloads = [
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":true,"hysteresis_pct":1}]',
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":"85","hysteresis_pct":1}]',
            '[{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":40,"streak_days":true}]',
            '[{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":40,"streak_days":2.5}]',
            '[{"id":"3","host":"h1","type":"days_to_full","lookback_days":4.0,"max_days_left":5}]',
            '[{"id":"4","host":"h1","type":"inode_divergence","min_gap_pct":false}]',
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":NaN,"hysteresis_pct":0}]',
            '[{"id":"1","host":"h1","type":"days_to_full","lookback_days":2,"max_days_left":Infinity}]',
        ]
        for idx, payload in enumerate(bad_payloads):
            path = self._write_json(payload, f"type_{idx}.json")
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    load_rules(path)

    def test_invalid_rule_parameter_bounds_rejected(self) -> None:
        bad_payloads = [
            # Negative hysteresis
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":85,"hysteresis_pct":-1}]',
            # Hysteresis larger than threshold
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":85,"hysteresis_pct":86}]',
            # Threshold > 100 or < 0
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":105,"hysteresis_pct":3}]',
            '[{"id":"1","host":"h1","type":"utilization_pct","threshold_pct":-5,"hysteresis_pct":0}]',
            # Zero or negative streak_days / min_delta_gb
            '[{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":40,"streak_days":0}]',
            '[{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":40,"streak_days":-2}]',
            '[{"id":"2","host":"h1","type":"daily_growth_gb","min_delta_gb":0,"streak_days":2}]',
            # Zero or negative lookback_days / negative max_days_left
            '[{"id":"3","host":"h1","type":"days_to_full","lookback_days":0,"max_days_left":5}]',
            '[{"id":"3","host":"h1","type":"days_to_full","lookback_days":-1,"max_days_left":5}]',
            '[{"id":"3","host":"h1","type":"days_to_full","lookback_days":4,"max_days_left":-1}]',
            # Negative or >100 min_gap_pct
            '[{"id":"4","host":"h1","type":"inode_divergence","min_gap_pct":-5}]',
            '[{"id":"4","host":"h1","type":"inode_divergence","min_gap_pct":101}]',
        ]
        for idx, payload in enumerate(bad_payloads):
            path = self._write_json(payload, f"bounds_{idx}.json")
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    load_rules(path)


if __name__ == "__main__":
    unittest.main()
