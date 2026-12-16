"""Command-line entry point for Server Disk Capacity Monitor."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from data_loader import ValidationError, load_rules, load_usage_records
from rule_engine import evaluate_rules


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Evaluate historical server disk and inode capacity alert rules."
    )
    parser.add_argument("csv_file", help="Path to the historical disk usage CSV file.")
    parser.add_argument("rules_file", help="Path to the JSON alert rules file.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run validation, evaluate rules, and print sorted alerts to stdout."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        records = load_usage_records(Path(args.csv_file))
        rules = load_rules(Path(args.rules_file))
    except (ValidationError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    alerts = evaluate_rules(records, rules)
    for alert in alerts:
        print(alert.format_line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
